import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import func
from sqlmodel import Session, select

from db.engine import get_session
from db.models import (
    AgentAvailability,
    AgentInvestigation,
    DeliveryAgent,
    OutboxEvent,
    Role,
    Shipment,
    ShipmentAssignment,
    Track,
)
from services.auth import require_roles
from services.redis_client import redis_client as redis
from services.simulation import CONTROL_KEY, HEARTBEAT_KEY, QUEUE_KEY, simulation_enabled

router = APIRouter(dependencies=[Depends(require_roles(Role.ADMIN))])
Scenario = Literal["normal", "mixed", "no_agents", "offline"]


class SimulationControl(BaseModel):
    action: Literal["start", "pause", "batch"]
    scenario: Scenario = "mixed"
    count: int = Field(default=10, ge=0, le=50)


def simulation_status() -> dict:
    if not simulation_enabled():
        return {"enabled": False, "online": False}
    try:
        control = redis.hgetall(CONTROL_KEY)
        heartbeat = redis.get(HEARTBEAT_KEY)
        return {"enabled": True, "online": heartbeat is not None,
                "running": control.get("running") == "true",
                "scenario": control.get("scenario", "normal"),
                "last_batch": control.get("last_batch"),
                "batch_status": control.get("batch_status")}
    except RedisError:
        return {"enabled": True, "online": False, "redis_unavailable": True}


@router.post("/simulation/control")
def control_simulation(data: SimulationControl):
    if not simulation_enabled():
        raise HTTPException(403, "Simulation is disabled")
    if data.action == "batch" and data.count == 0:
        raise HTTPException(422, "A batch must contain at least one shipment")
    if data.action == "batch":
        try:
            if redis.hget(CONTROL_KEY, "running") != "true":
                raise HTTPException(409, "Start the simulator before generating a batch")
        except RedisError as exc:
            raise HTTPException(503, "Simulation control unavailable") from exc
    batch_id = str(uuid4()) if data.action != "pause" and data.count else None
    try:
        pipe = redis.pipeline(transaction=True)
        if data.action == "pause":
            pipe.hset(CONTROL_KEY, "running", "false")
        elif data.action == "start":
            pipe.hset(CONTROL_KEY, mapping={"running": "true", "scenario": data.scenario})
        if batch_id:
            pipe.rpush(QUEUE_KEY, json.dumps({"id": batch_id, "count": data.count}))
            pipe.hset(CONTROL_KEY, mapping={"last_batch": batch_id, "batch_status": "queued"})
        pipe.execute()
    except RedisError as exc:
        raise HTTPException(503, "Simulation control unavailable") from exc
    return {"status": "queued" if batch_id else "updated", "batch_id": batch_id}


@router.get("/ops/overview")
def overview(session: Session = Depends(get_session)):
    counts = dict(session.exec(select(Shipment.status, func.count(Shipment.id))
                               .group_by(Shipment.status)).all())
    shipments = session.exec(select(Shipment).order_by(Shipment.created_at.desc()).limit(100)).all()
    agents = session.exec(select(DeliveryAgent, AgentAvailability)
                          .outerjoin(AgentAvailability, AgentAvailability.agent_id == DeliveryAgent.id)
                          .limit(200)).all()
    cache = {}
    redis_ok = True
    try:
        pipe = redis.pipeline(transaction=False)
        pipe.ping()
        for agent, _ in agents:
            pipe.zscore("agents:available", str(agent.id))
        values = pipe.execute()
        cache = {str(agent.id): values[i + 1] is not None for i, (agent, _) in enumerate(agents)}
    except RedisError:
        redis_ok = False
    events = session.exec(select(OutboxEvent).order_by(OutboxEvent.created_at.desc()).limit(40)).all()
    pending = session.exec(select(func.count(OutboxEvent.id)).where(
        OutboxEvent.published_at.is_(None))).one()
    reviews = session.exec(select(func.count(AgentInvestigation.id)).where(
        AgentInvestigation.status == "awaiting_approval")).one()
    return {
        "counts": {status.value: count for status, count in counts.items()},
        "outbox_pending": pending, "reviews_pending": reviews, "redis_online": redis_ok,
        "simulation": simulation_status(),
        "shipments": [{
            "id": str(s.id), "status": s.status.value, "pickup": [s.pickup_lat, s.pickup_lng],
            "delivery": [s.delivery_lat, s.delivery_lng], "hold_reason": s.hold_reason,
            "updated_at": s.updated_at,
        } for s in shipments],
        "agents": [{
            "id": str(a.id), "name": a.name, "status": v.status.value if v else "OFFLINE",
            "lat": v.latitude if v else None, "lng": v.longitude if v else None,
            "shipment_id": str(v.current_shipment_id) if v and v.current_shipment_id else None,
            "last_seen_at": v.last_seen_at if v else None,
            "in_redis_geo": cache.get(str(a.id)) if redis_ok else None,
        } for a, v in agents],
        "events": [{"id": str(e.id), "shipment_id": e.key,
                    "type": e.payload.get("event_type", "Unknown"),
                    "created_at": e.created_at,
                    "published": e.published_at is not None,
                    "dead": e.dead_at is not None} for e in events],
    }


@router.get("/ops/shipments/{shipment_id}")
def shipment_detail(shipment_id: UUID, session: Session = Depends(get_session)):
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    tracks = session.exec(select(Track).where(Track.shipment_id == shipment_id)
                          .order_by(Track.created_at.desc()).limit(100)).all()
    assignments = session.exec(select(ShipmentAssignment).where(
        ShipmentAssignment.shipment_id == shipment_id).order_by(ShipmentAssignment.offered_at.desc())).all()
    return {"id": str(shipment.id), "status": shipment.status.value,
            "pickup_address": shipment.pickup_address, "delivery_address": shipment.delivery_address,
            "hold_reason": shipment.hold_reason, "dispatch_attempts": shipment.dispatch_attempts,
            "pickup_attempts": shipment.pickup_attempts, "delivery_attempts": shipment.delivery_attempts,
            "tracks": [{"status": t.status.value, "note": t.note, "at": t.created_at} for t in tracks],
            "assignments": [{"agent_id": str(a.agent_id), "status": a.status.value,
                             "offered_at": a.offered_at} for a in assignments]}
