"""Admin-only, development-only simulation studio endpoints."""
import hmac
import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import String, cast, func
from sqlmodel import Session, select

from AI_agent.studio import studio_graph
from app.api.operations import simulation_status
from db.engine import get_session
from db.models import (
    AgentAvailability,
    AgentInvestigation,
    Client,
    DeliveryAgent,
    Notification,
    Order,
    OutboxEvent,
    ProcessedEvent,
    Role,
    Shipment,
)
from services.auth import require_roles
from services.generator import hash_api_key
from services.rate_limit import rate_limit
from services.redis_client import redis_client as redis
from services.simulation import SIM_CLIENT_NAME, simulation_client_key, simulation_enabled
from services.worker_heartbeat import worker_status

router = APIRouter(dependencies=[Depends(require_roles(Role.ADMIN))])
logger = logging.getLogger(__name__)


def require_simulation():
    if not simulation_enabled():
        raise HTTPException(403, "Simulation studio is disabled on this backend")


def studio_snapshot(session: Session) -> dict:
    require_simulation()
    client = session.exec(select(Client).where(Client.client_name == SIM_CLIENT_NAME)).first()
    if client and not hmac.compare_digest(client.api_key_hash, hash_api_key(simulation_client_key())):
        raise HTTPException(409, "Simulation client identity does not match")
    shipments: list[Shipment] = []
    counts: dict[str, int] = {}
    pipeline: dict = {"outbox_total": 0, "published": 0, "pending": 0, "dead": 0,
                      "consumers": {}, "notifications": {}}
    if client:
        shipments = session.exec(select(Shipment).join(Order, Shipment.order_id == Order.id)
            .where(Order.client_id == client.id).order_by(Shipment.updated_at.desc()).limit(100)).all()
        counts = {status.value: total for status, total in session.exec(
            select(Shipment.status, func.count(Shipment.id))
            .join(Order, Shipment.order_id == Order.id).where(Order.client_id == client.id)
            .group_by(Shipment.status)).all()}
        event_ids = select(OutboxEvent.id).join(
            Shipment, OutboxEvent.key == cast(Shipment.id, String)
        ).join(Order, Shipment.order_id == Order.id).where(Order.client_id == client.id)
        event_states = session.exec(select(OutboxEvent.published_at.is_not(None),
            OutboxEvent.dead_at.is_not(None), func.count(OutboxEvent.id))
            .where(OutboxEvent.id.in_(event_ids))
            .group_by(OutboxEvent.published_at.is_not(None), OutboxEvent.dead_at.is_not(None))).all()
        for published, dead, total in event_states:
            pipeline["outbox_total"] += total
            pipeline["published" if published else "dead" if dead else "pending"] += total
        pipeline["consumers"] = dict(session.exec(select(
            ProcessedEvent.consumer, func.count(ProcessedEvent.event_id))
            .where(ProcessedEvent.event_id.in_(event_ids))
            .group_by(ProcessedEvent.consumer)).all())
        pipeline["notifications"] = dict(session.exec(select(
            Notification.status, func.count(Notification.id))
            .where(Notification.event_id.in_(event_ids)).group_by(Notification.status)).all())
    ids = [s.id for s in shipments]
    keys = [str(s.id) for s in shipments]
    events = session.exec(select(OutboxEvent).where(OutboxEvent.key.in_(keys))
        .order_by(OutboxEvent.created_at.desc()).limit(30)).all() if keys else []
    jobs = session.exec(select(AgentInvestigation).where(AgentInvestigation.shipment_id.in_(ids))
        .order_by(AgentInvestigation.created_at.desc()).limit(30)).all() if ids else []

    # Match the simulator's reserved phone/name pairs. Never expose phone numbers or passwords.
    count = min(max(int(os.getenv("SIMULATION_AGENT_COUNT", "8")), 1), 50)
    identities = {f"+1999000{i:04d}": f"Sim Agent {i + 1:02d}" for i in range(count)}
    rows = session.exec(select(DeliveryAgent, AgentAvailability)
        .outerjoin(AgentAvailability, AgentAvailability.agent_id == DeliveryAgent.id)
        .where(DeliveryAgent.phone.in_(list(identities)))).all()
    rows = [(a, v) for a, v in rows if identities.get(a.phone) == a.name]
    redis_online = True
    try:
        pipe = redis.pipeline(transaction=False)
        pipe.ping()
        for agent, _ in rows:
            pipe.zscore("agents:available", str(agent.id))
        scores = pipe.execute()
        indexed = {str(a.id): scores[i + 1] is not None for i, (a, _) in enumerate(rows)}
    except RedisError:
        redis_online = False
        indexed = {}
    return {
        "simulation": simulation_status(), "redis_online": redis_online, "workers": worker_status(),
        "counts": counts, "pipeline": pipeline,
        "chat_mode": "llm" if os.getenv("STUDIO_CHAT_LLM_ENABLED", "false").lower() == "true"
            and os.getenv("OPENAI_API_KEY") else "local",
        "agents": [{"id": str(a.id), "name": a.name, "status": v.status.value if v else "OFFLINE",
            "lat": v.latitude if v and v.latitude is not None else
                37.7749 + ((list(identities).index(a.phone) % 4) - 1.5) * .009,
            "lng": v.longitude if v and v.longitude is not None else
                -122.4194 + ((list(identities).index(a.phone) // 4) - .5) * .012,
            "location_source": "ping" if v and v.latitude is not None and v.longitude is not None
                else "planned",
            "shipment_id": str(v.current_shipment_id) if v and v.current_shipment_id else None,
            "last_seen_at": v.last_seen_at if v else None,
            "in_redis_geo": indexed.get(str(a.id))} for a, v in rows],
        "shipments": [{"id": str(s.id), "status": s.status.value,
            "pickup": [s.pickup_lat, s.pickup_lng], "delivery": [s.delivery_lat, s.delivery_lng],
            "hold_reason": s.hold_reason, "updated_at": s.updated_at} for s in shipments],
        "events": [{"id": str(e.id), "shipment_id": e.key,
            "type": e.payload.get("event_type", "Unknown"), "created_at": e.created_at,
            "published": e.published_at is not None, "dead": e.dead_at is not None} for e in events],
        "investigations": [{"id": str(j.id), "shipment_id": str(j.shipment_id),
            "status": j.status, "action": j.action, "reason": j.reason,
            "evidence": j.evidence, "created_at": j.created_at, "attempts": j.attempts,
            "event_type": j.event_type} for j in jobs],
    }


class StudioQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    previous_question: str = Field(default="", max_length=1000)


@router.get("/snapshot")
def snapshot(session: Session = Depends(get_session)):
    return studio_snapshot(session)


@router.post("/chat", dependencies=[Depends(rate_limit("RATE_LIMIT_STUDIO_CHAT"))])
def chat(data: StudioQuestion, session: Session = Depends(get_session)):
    question = data.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question")
    result = studio_graph.invoke({"question": question, "previous_question": data.previous_question,
                                  "snapshot": studio_snapshot(session)})
    return {"answer": result["answer"], "trace": result["trace"], "mode": result["mode"]}


@router.post("/chat-stream", dependencies=[Depends(rate_limit("RATE_LIMIT_STUDIO_CHAT"))])
def chat_stream(data: StudioQuestion, session: Session = Depends(get_session)):
    question = data.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question")
    state = {"question": question, "previous_question": data.previous_question,
             "snapshot": studio_snapshot(session)}
    # All graph tools operate on this snapshot, so release the read transaction.
    session.rollback()

    def generate():
        try:
            for update in studio_graph.stream(state, stream_mode="updates"):
                for node, result in update.items():
                    if result.get("trace"):
                        yield json.dumps({"type": "step", "step": result["trace"][-1]}) + "\n"
                    if node == "reply":
                        yield json.dumps({"type": "complete", "answer": result["answer"],
                            "trace": result["trace"], "mode": result["mode"]}) + "\n"
        except Exception as exc:
            logger.warning("Studio workflow failed (%s)", type(exc).__name__)
            yield json.dumps({"type": "error", "message": "The workflow could not finish. Try again."}) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
