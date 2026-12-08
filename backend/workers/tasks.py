import logging
import os
from datetime import timedelta

from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import Session, select

from db.engine import engine
from db.models import (
    AgentAvailability,
    AgentStatus,
    AssignmentStatus,
    DeliveryStatus,
    ExceptionType,
    OutboxEvent,
    Shipment,
    ShipmentAssignment,
    Track,
    utc_now,
)
from services.events import EventType, add_outbox
from services.exceptions import add_open_exception
from services.metrics import OFFERS
from services.redis_client import redis_client
from services.state_machine import can_transition
from workers.celery_app import app

logger = logging.getLogger(__name__)


def sweep_offer_timeouts(session: Session) -> int:
    now = utc_now()
    ids = session.exec(select(ShipmentAssignment.id).where(
        ShipmentAssignment.status == AssignmentStatus.OFFERED,
        ShipmentAssignment.expires_at <= now,
    ).with_for_update(skip_locked=True)).all()
    count = 0
    for assignment_id in ids:
        assignment = session.get(ShipmentAssignment, assignment_id)
        if not assignment:
            continue
        changed = session.execute(update(ShipmentAssignment).where(
            ShipmentAssignment.id == assignment_id,
            ShipmentAssignment.status == AssignmentStatus.OFFERED,
            ShipmentAssignment.expires_at <= now,
        ).values(status=AssignmentStatus.EXPIRED, responded_at=now)).rowcount
        if changed != 1:
            continue
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == assignment.agent_id,
            AgentAvailability.current_shipment_id == assignment.shipment_id,
            AgentAvailability.status == AgentStatus.ASSIGNED,
        )).first()
        if availability:
            availability.status = AgentStatus.AVAILABLE
            availability.current_shipment_id = None
            availability.updated_at = now
            if availability.latitude is not None and availability.longitude is not None:
                try:
                    redis_client.geoadd("agents:available", (availability.longitude,
                                                               availability.latitude,
                                                               str(availability.agent_id)))
                except RedisError:
                    logger.warning("Could not refresh available-agent cache")
        shipment = session.get(Shipment, assignment.shipment_id)
        if shipment:
            session.add(Track(shipment_id=shipment.id, status=shipment.status,
                              agent_id=assignment.agent_id, note="agent offer expired"))
        add_outbox(session, assignment.shipment_id, EventType.OFFER_EXPIRED,
                   {"agent_id": str(assignment.agent_id)})
        OFFERS.labels(outcome="expired").inc()
        count += 1
    return count


def sweep_dispatch_retries(session: Session) -> int:
    now = utc_now()
    shipments = session.exec(select(Shipment).where(
        Shipment.status == DeliveryStatus.PICKUP_PENDING,
        Shipment.next_dispatch_at.is_not(None),
        Shipment.next_dispatch_at <= now,
    ).with_for_update(skip_locked=True)).all()
    for shipment in shipments:
        shipment.next_dispatch_at = None
        add_outbox(session, shipment.id, EventType.DISPATCH_RETRY,
                   {"dispatch_attempt": shipment.dispatch_attempts})
    return len(shipments)


def sweep_pickup_overdue(session: Session) -> int:
    cutoff = utc_now() - timedelta(seconds=int(os.getenv("PICKUP_OVERDUE_SECONDS", "900")))
    assignments = session.exec(select(ShipmentAssignment).where(
        ShipmentAssignment.status == AssignmentStatus.ACCEPTED,
        ShipmentAssignment.responded_at <= cutoff,
    ).with_for_update(skip_locked=True)).all()
    count = 0
    for assignment in assignments:
        shipment = session.get(Shipment, assignment.shipment_id)
        if not shipment:
            continue
        attempts = shipment.pickup_attempts + 1
        max_failures = int(os.getenv("MAX_PICKUP_FAILURES", "3"))
        target = (DeliveryStatus.ON_HOLD if attempts >= max_failures
                  else DeliveryStatus.PICKUP_PENDING)
        if not can_transition(DeliveryStatus.AGENT_ASSIGNED, target):
            continue
        changed = session.execute(update(Shipment).where(
            Shipment.id == assignment.shipment_id,
            Shipment.status == DeliveryStatus.AGENT_ASSIGNED,
        ).values(status=target, pickup_attempts=attempts,
                 hold_reason="PICKUP_FAILURE_LIMIT" if target == DeliveryStatus.ON_HOLD else None,
                 updated_at=utc_now())).rowcount
        if not changed:
            continue
        assignment.status = AssignmentStatus.RELEASED
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == assignment.agent_id,
            AgentAvailability.current_shipment_id == assignment.shipment_id,
        )).first()
        if availability:
            availability.status = AgentStatus.AVAILABLE
            availability.current_shipment_id = None
            availability.updated_at = utc_now()
            if availability.latitude is not None and availability.longitude is not None:
                try:
                    redis_client.geoadd("agents:available", (availability.longitude,
                                                               availability.latitude,
                                                               str(availability.agent_id)))
                except RedisError:
                    logger.warning("Could not refresh available-agent cache")
        session.add(Track(shipment_id=assignment.shipment_id,
                          status=target, agent_id=assignment.agent_id,
                          note="pickup overdue; reassignment requested"))
        add_outbox(session, assignment.shipment_id, EventType.PICKUP_FAILED,
                   {"reason_code": "PICKUP_OVERDUE", "agent_id": str(assignment.agent_id)})
        if target == DeliveryStatus.ON_HOLD:
            add_outbox(session, assignment.shipment_id, EventType.SHIPMENT_ON_HOLD,
                       {"reason": "PICKUP_FAILURE_LIMIT"})
            add_open_exception(session, assignment.shipment_id, ExceptionType.PICKUP_FAILURE,
                               {"reason": "PICKUP_OVERDUE", "pickup_attempts": attempts})
        elif availability:
            add_outbox(session, assignment.shipment_id, EventType.DISPATCH_RETRY,
                       {"reason": "PICKUP_OVERDUE"})
        count += 1
    return count


def _stall_thresholds() -> dict[DeliveryStatus, int]:
    raw = os.getenv("STALL_THRESHOLDS_SECONDS", "order_received:900,booked:900,pickup_scheduled:900,pickup_pending:1800,pickup_failed:1800,agent_assigned:3600,picked_up:7200,in_transit:7200,out_for_delivery:3600,delivery_failed:3600,return_initiated:7200,returning:7200,on_hold:86400")
    thresholds: dict[DeliveryStatus, int] = {}
    for item in raw.split(","):
        status_name, seconds = item.split(":", 1)
        thresholds[DeliveryStatus(status_name.strip())] = int(seconds)
    return thresholds


def sweep_stalled_shipments(session: Session) -> int:
    now = utc_now()
    count = 0
    for status, seconds in _stall_thresholds().items():
        cutoff = now - timedelta(seconds=seconds)
        shipments = session.exec(select(Shipment).where(
            Shipment.status == status, Shipment.updated_at <= cutoff,
        ).with_for_update(skip_locked=True)).all()
        for shipment in shipments:
            exception_id = add_open_exception(session, shipment.id, ExceptionType.STALLED,
                                               {"status": status.value,
                                                "stalled_seconds": seconds})
            if exception_id:
                count += 1
    return count


def sweep_offline_agents(session: Session) -> int:
    cutoff = utc_now() - timedelta(seconds=int(os.getenv("AGENT_OFFLINE_SECONDS", "300")))
    agents = session.exec(select(AgentAvailability).where(
        AgentAvailability.last_seen_at <= cutoff,
        AgentAvailability.current_shipment_id.is_not(None),
        AgentAvailability.status.in_([AgentStatus.ASSIGNED, AgentStatus.ON_DELIVERY]),
    ).with_for_update(skip_locked=True)).all()
    count = 0
    stale_available = session.exec(select(AgentAvailability).where(
        AgentAvailability.last_seen_at <= cutoff,
        AgentAvailability.status == AgentStatus.AVAILABLE,
    ).with_for_update(skip_locked=True)).all()
    for availability in stale_available:
        try:
            redis_client.zrem("agents:available", str(availability.agent_id))
        except RedisError:
            logger.warning("Redis unavailable while removing a stale available agent")
        session.execute(update(AgentAvailability).where(
            AgentAvailability.agent_id == availability.agent_id,
            AgentAvailability.status == AgentStatus.AVAILABLE,
        ).values(status=AgentStatus.OFFLINE, updated_at=utc_now()))
        count += 1
    for availability in agents:
        shipment = session.get(Shipment, availability.current_shipment_id)
        was_pre_pickup = bool(shipment and shipment.status == DeliveryStatus.AGENT_ASSIGNED)
        try:
            redis_client.zrem("agents:available", str(availability.agent_id))
        except RedisError:
            logger.warning("Redis unavailable while removing an offline agent")
        if was_pre_pickup and shipment:
            attempts = shipment.pickup_attempts + 1
            max_failures = int(os.getenv("MAX_PICKUP_FAILURES", "3"))
            target = (DeliveryStatus.ON_HOLD if attempts >= max_failures
                      else DeliveryStatus.PICKUP_PENDING)
            if not can_transition(DeliveryStatus.AGENT_ASSIGNED, target):
                continue
            changed = session.execute(update(Shipment).where(
                Shipment.id == shipment.id,
                Shipment.status == DeliveryStatus.AGENT_ASSIGNED,
            ).values(status=target, pickup_attempts=attempts,
                     hold_reason="PICKUP_FAILURE_LIMIT" if target == DeliveryStatus.ON_HOLD else None,
                     updated_at=utc_now())).rowcount
            if changed:
                assignments = session.exec(select(ShipmentAssignment).where(
                    ShipmentAssignment.shipment_id == shipment.id,
                    ShipmentAssignment.agent_id == availability.agent_id,
                    ShipmentAssignment.status == AssignmentStatus.ACCEPTED,
                )).all()
                for assignment in assignments:
                    assignment.status = AssignmentStatus.RELEASED
                    assignment.responded_at = utc_now()
                session.add(Track(shipment_id=shipment.id, status=target,
                                  agent_id=availability.agent_id, note="agent went offline before pickup"))
                add_outbox(session, shipment.id, EventType.PICKUP_FAILED,
                           {"reason": "AGENT_OFFLINE", "agent_id": str(availability.agent_id),
                            "pickup_attempts": attempts})
                if target == DeliveryStatus.ON_HOLD:
                    add_outbox(session, shipment.id, EventType.SHIPMENT_ON_HOLD,
                               {"reason": "PICKUP_FAILURE_LIMIT"})
                    add_open_exception(session, shipment.id, ExceptionType.PICKUP_FAILURE,
                                       {"reason": "AGENT_OFFLINE", "pickup_attempts": attempts})
                else:
                    add_outbox(session, shipment.id, EventType.DISPATCH_RETRY,
                               {"reason": "AGENT_OFFLINE"})
                count += 1
        elif (shipment and shipment.status not in {DeliveryStatus.DELIVERED,
                                                   DeliveryStatus.RETURNED,
                                                   DeliveryStatus.CANCELLED}
              and add_open_exception(session, shipment.id, ExceptionType.AGENT_UNREACHABLE,
                                     {"agent_id": str(availability.agent_id),
                                      "status": shipment.status.value})):
            count += 1
        session.execute(update(AgentAvailability).where(
            AgentAvailability.agent_id == availability.agent_id,
            AgentAvailability.status == availability.status,
        ).values(status=AgentStatus.OFFLINE, updated_at=utc_now()))
        if was_pre_pickup:
            session.execute(update(AgentAvailability).where(
                AgentAvailability.agent_id == availability.agent_id,
                AgentAvailability.current_shipment_id == availability.current_shipment_id,
            ).values(current_shipment_id=None))
    return count


@app.task(name="workers.tasks.run_sweepers", autoretry_for=(Exception,), retry_backoff=True,
          retry_kwargs={"max_retries": 5})
def run_sweepers() -> dict:
    with Session(engine) as session:
        result = {"offer_timeouts": sweep_offer_timeouts(session),
                  "dispatch_retries": sweep_dispatch_retries(session),
                  "pickup_overdue": sweep_pickup_overdue(session),
                  "stalled_shipments": sweep_stalled_shipments(session),
                  "offline_agents": sweep_offline_agents(session)}
        session.commit()
        return result


@app.task(name="workers.tasks.cleanup_outbox")
def cleanup_outbox() -> int:
    cutoff = utc_now() - timedelta(days=int(os.getenv("OUTBOX_RETENTION_DAYS", "30")))
    with Session(engine) as session:
        result = session.execute(
            OutboxEvent.__table__.delete().where(OutboxEvent.published_at < cutoff)
        )
        session.commit()
        return int(result.rowcount or 0)
