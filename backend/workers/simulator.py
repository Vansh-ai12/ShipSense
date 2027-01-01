"""Development delivery agents that use the public HTTP API."""
import logging
import os
import time
from dataclasses import dataclass
from uuid import UUID

import httpx
from sqlmodel import Session, select

from db.engine import engine
from db.models import Client, DeliveryAgent
from services.auth import hash_password, verify_password
from services.generator import hash_api_key
from services.redis_client import redis_client as redis
from services.simulation import (
    CONTROL_KEY,
    HEARTBEAT_KEY,
    PROCESSING_KEY,
    QUEUE_KEY,
    SIM_CLIENT_NAME,
    otp_key,
    simulation_client_key,
    simulation_enabled,
    simulation_secret,
)

logger = logging.getLogger(__name__)
COUNT = min(max(int(os.getenv("SIMULATION_AGENT_COUNT", "8")), 1), 50)
TICK = max(float(os.getenv("SIMULATION_TICK_SECONDS", "3")), 1)
BASE_LAT, BASE_LNG = 37.7749, -122.4194


@dataclass
class SimAgent:
    index: int
    phone: str
    password: str
    lat: float
    lng: float
    token: str = ""
    silent_until: float = 0
    silent_for: str = ""
    marked_offline: bool = False
    otp_wait_since: float = 0


def seed() -> list[SimAgent]:
    agents = []
    with Session(engine) as session:
        client = session.exec(select(Client).where(Client.client_name == SIM_CLIENT_NAME)).first()
        key_hash = hash_api_key(simulation_client_key())
        if client and client.api_key_hash != key_hash:
            raise RuntimeError("Simulation client identity does not match")
        if not client:
            session.add(Client(client_name=SIM_CLIENT_NAME, api_key_hash=key_hash,
                               api_key_prefix="ss_sim"))
        for i in range(COUNT):
            phone = f"+1999000{i:04d}"
            name = f"Sim Agent {i + 1:02d}"
            password = simulation_secret(f"agent:{i}")
            row = session.exec(select(DeliveryAgent).where(DeliveryAgent.phone == phone)).first()
            if row and (row.name != name or not verify_password(password, row.password_hash)):
                raise RuntimeError("Simulation agent identity does not match")
            if not row:
                session.add(DeliveryAgent(name=name, phone=phone, password_hash=hash_password(password)))
            agents.append(SimAgent(i, phone, password,
                                   BASE_LAT + ((i % 4) - 1.5) * .009,
                                   BASE_LNG + ((i // 4) - .5) * .012))
        session.commit()
    return agents


def request(client: httpx.Client, agent: SimAgent, method: str, path: str, **kwargs):
    for _ in range(2):
        if not agent.token:
            response = client.post("/agents/login", json={"phone": agent.phone, "password": agent.password})
            response.raise_for_status()
            agent.token = response.json()["access_token"]
        response = client.request(method, path, headers={"Authorization": f"Bearer {agent.token}"}, **kwargs)
        if response.status_code != 401:
            response.raise_for_status()
            return response.json()
        agent.token = ""
    response.raise_for_status()


def move(agent: SimAgent, target: dict) -> bool:
    lat, lng = target["lat"], target["lng"]
    distance = ((lat - agent.lat) ** 2 + (lng - agent.lng) ** 2) ** .5
    step = float(os.getenv("SIMULATION_STEP_DEGREES", "0.004"))
    if distance <= step:
        agent.lat, agent.lng = lat, lng
        return True
    agent.lat += (lat - agent.lat) * step / distance
    agent.lng += (lng - agent.lng) * step / distance
    return False


def tick_agent(client: httpx.Client, agent: SimAgent, scenario: str) -> None:
    if time.time() < agent.silent_until:
        return
    work = request(client, agent, "GET", "/agents/me/work")["work"]
    if not work or work["status"] != "out_for_delivery":
        agent.otp_wait_since = 0
    if work and not work["simulation"]:
        # Never act on a non-simulation shipment.
        return
    if scenario == "no_agents" and not work:
        if not agent.marked_offline:
            request(client, agent, "POST", "/agents/offline")
            agent.marked_offline = True
        return
    if (scenario == "offline" and work and work["status"] == "agent_assigned"
            and agent.silent_for != work["shipment_id"]):
        agent.silent_for = work["shipment_id"]
        agent.silent_until = time.time() + int(os.getenv("AGENT_OFFLINE_SECONDS", "300")) + 10
        return
    agent.marked_offline = False
    if work and work["status"] in {"agent_assigned", "picked_up"}:
        move(agent, work["pickup"])
    elif work and work["status"] in {"in_transit", "out_for_delivery", "delivery_failed"}:
        move(agent, work["delivery"])
    elif work and work["status"] == "return_initiated":
        move(agent, work["pickup"])
    elif not work:
        # Small location changes keep the available GEO set live.
        agent.lat += .00015 if int(time.time() / TICK + agent.index) % 2 else -.00015
    request(client, agent, "POST", "/agents/ping", json={"lat": agent.lat, "lng": agent.lng})
    if not work:
        return
    sid = work["shipment_id"]
    number = UUID(sid).int
    path = f"/shipments/{sid}"
    if work["assignment_status"] == "offered":
        action = "decline" if scenario == "mixed" and number % 4 == 0 and agent.index % 3 == 0 else "accept"
        request(client, agent, "POST", f"{path}/{action}")
    elif work["status"] == "agent_assigned":
        if scenario == "mixed" and number % 5 == 0 and work["pickup_attempts"] == 0 and agent.index % 2 == 0:
            request(client, agent, "POST", f"{path}/pickup-failed", json={"reason": "vehicle_issue"})
        elif move(agent, work["pickup"]):
            request(client, agent, "POST", f"{path}/pickup")
    elif work["status"] == "picked_up":
        request(client, agent, "POST", f"{path}/in-transit")
    elif work["status"] == "in_transit":
        if move(agent, work["delivery"]):
            request(client, agent, "POST", f"{path}/out-for-delivery")
    elif work["status"] == "delivery_failed":
        request(client, agent, "POST", f"{path}/out-for-delivery")
    elif work["status"] == "out_for_delivery":
        if scenario == "mixed" and number % 3 == 0 and work["delivery_attempts"] == 0:
            request(client, agent, "POST", f"{path}/delivery-failed", json={"reason": "customer_unavailable"})
        else:
            code = redis.get(otp_key(sid))
            if code:
                agent.otp_wait_since = 0
                try:
                    request(client, agent, "POST", f"{path}/deliver", json={"code": code})
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code not in {403, 423}:
                        raise
                    redis.delete(otp_key(sid))
                    request(client, agent, "POST", f"{path}/delivery-failed",
                            json={"reason": "other"})
                else:
                    redis.delete(otp_key(sid))
            else:
                # Allow the asynchronous notification worker to publish a fresh code.
                if not agent.otp_wait_since:
                    agent.otp_wait_since = time.monotonic()
                elif time.monotonic() - agent.otp_wait_since >= 30:
                    request(client, agent, "POST", f"{path}/delivery-failed",
                            json={"reason": "other"})
                    agent.otp_wait_since = 0
    elif work["status"] == "return_initiated" and move(agent, work["pickup"]):
        request(client, agent, "POST", f"{path}/return")


def process_batch(client: httpx.Client) -> None:
    # One simulator process owns this queue. A crash leaves the batch in processing.
    raw = redis.lindex(PROCESSING_KEY, 0) or redis.lmove(QUEUE_KEY, PROCESSING_KEY, "LEFT", "RIGHT")
    if not raw:
        return
    import json
    batch = json.loads(raw)
    batch_id = batch["id"]
    redis.hset(CONTROL_KEY, mapping={"last_batch": batch_id, "batch_status": "running"})
    progress_key = f"shipsense:simulation:progress:{batch_id}"
    start = int(redis.get(progress_key) or 0)
    for i in range(start, batch["count"]):
        offset = (i % 7) * .002
        payload = {
            "external_order_id": f"sim-{batch_id}-{i}",
            "pickup_address": {"address": "Simulation pickup, San Francisco",
                               "lat": BASE_LAT + offset, "lng": BASE_LNG},
            "delivery_address": {"address": "Simulation delivery, San Francisco",
                                 "lat": BASE_LAT + .015, "lng": BASE_LNG + offset},
            "order_price": 25, "order_quantity": 1, "recipient_phone": "+19990000000",
        }
        response = client.post("/ships/register_event", json=payload,
                               headers={"X-API-Key": simulation_client_key()})
        response.raise_for_status()
        redis.set(progress_key, i + 1, ex=86400)
    redis.lrem(PROCESSING_KEY, 1, raw)
    redis.delete(progress_key)
    redis.hset(CONTROL_KEY, mapping={"last_batch": batch_id, "batch_status": "completed"})


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    agents = None
    with httpx.Client(base_url=os.getenv("SIMULATION_API_URL", "http://localhost:8000"),
                      timeout=10) as client:
        while True:
            try:
                if not simulation_enabled():
                    time.sleep(TICK)
                    continue
                if agents is None:
                    agents = seed()
                control = redis.hgetall(CONTROL_KEY)
                running = control.get("running") == "true"
                scenario = control.get("scenario", "normal")
                redis.set(HEARTBEAT_KEY, "running" if running else "paused", ex=max(15, int(TICK * 4)))
                if running:
                    for agent in agents:
                        try:
                            tick_agent(client, agent, scenario)
                        except Exception as exc:
                            logger.warning("Sim agent %s delayed (%s)", agent.index + 1, type(exc).__name__)
                    try:
                        process_batch(client)
                    except Exception as exc:
                        logger.warning("Simulation batch delayed (%s)", type(exc).__name__)
            except Exception as exc:
                logger.error("Simulator delayed (%s)", type(exc).__name__)
            time.sleep(TICK)


if __name__ == "__main__":
    from services.worker_heartbeat import worker_heartbeat

    with worker_heartbeat("simulator"):
        main()
