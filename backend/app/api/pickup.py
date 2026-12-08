import logging
import os
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlmodel import Session, select

from db.engine import get_session
from db.models import (
    AgentAvailability,
    AgentStatus,
    AssignmentStatus,
    DeliveryAgent,
    DeliveryStatus,
    ExceptionType,
    Shipment,
    ShipmentAssignment,
    Track,
    utc_now,
)
from db.schema import FailureIn
from services.auth import get_current_agent
from services.events import EventType, add_outbox
from services.exceptions import add_open_exception
from services.metrics import OFFERS
from services.redis_client import redis_client
from services.state_machine import can_transition

router = APIRouter()
logger = logging.getLogger(__name__)


def _holder(session: Session, shipment_id: UUID, agent_id: UUID) -> AgentAvailability:
    availability = session.exec(select(AgentAvailability).where(
        AgentAvailability.agent_id == agent_id,
        AgentAvailability.current_shipment_id == shipment_id,
    )).first()
    if not availability:
        raise HTTPException(403, "Shipment is not assigned to this agent")
    return availability


def _move(session: Session, shipment_id: UUID, agent_id: UUID,
          from_status: DeliveryStatus, to_status: DeliveryStatus,
          event: EventType, note: str | None = None) -> AgentAvailability:
    if not can_transition(from_status, to_status):
        raise RuntimeError(f"Transition {from_status.value} -> {to_status.value} is not allowed")
    availability = _holder(session, shipment_id, agent_id)
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == from_status,
    ).values(status=to_status, updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, f"Shipment is not in state {from_status.value}")
    session.add(Track(shipment_id=shipment_id, status=to_status, agent_id=agent_id, note=note))
    add_outbox(session, shipment_id, event, {"agent_id": str(agent_id)})
    return availability


def _respond_to_offer(session: Session, shipment_id: UUID, agent_id: UUID,
                      status: AssignmentStatus) -> bool:
    return session.execute(update(ShipmentAssignment).where(
        ShipmentAssignment.shipment_id == shipment_id,
        ShipmentAssignment.agent_id == agent_id,
        ShipmentAssignment.status == AssignmentStatus.OFFERED,
        ShipmentAssignment.expires_at > utc_now(),
    ).values(status=status, responded_at=utc_now())).rowcount == 1


@router.post("/shipments/{shipment_id}/accept")
def accept_offer(shipment_id: UUID, agent: DeliveryAgent = Depends(get_current_agent),
                 session: Session = Depends(get_session)):
    if not _respond_to_offer(session, shipment_id, agent.id, AssignmentStatus.ACCEPTED):
        session.rollback()
        raise HTTPException(409, "Offer is no longer open or has expired")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.PICKUP_PENDING,
    ).values(status=DeliveryStatus.AGENT_ASSIGNED, updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, "Shipment is not awaiting an agent")
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.AGENT_ASSIGNED,
                      agent_id=agent.id, note="agent accepted offer"))
    add_outbox(session, shipment_id, EventType.AGENT_ASSIGNED, {"agent_id": str(agent.id)})
    OFFERS.labels(outcome="accepted").inc()
    session.commit()
    return {"status": "agent_assigned"}


@router.post("/shipments/{shipment_id}/decline")
def decline_offer(shipment_id: UUID, agent: DeliveryAgent = Depends(get_current_agent),
                  session: Session = Depends(get_session)):
    if not _respond_to_offer(session, shipment_id, agent.id, AssignmentStatus.DECLINED):
        session.rollback()
        raise HTTPException(409, "Offer is no longer open or has expired")
    availability = session.exec(select(AgentAvailability).where(
        AgentAvailability.agent_id == agent.id,
        AgentAvailability.current_shipment_id == shipment_id,
        AgentAvailability.status == AgentStatus.ASSIGNED,
    )).first()
    if availability:
        availability.status = AgentStatus.AVAILABLE
        availability.current_shipment_id = None
        availability.updated_at = utc_now()
    shipment = session.get(Shipment, shipment_id)
    if shipment:
        session.add(Track(shipment_id=shipment_id, status=shipment.status,
                          agent_id=agent.id, note="agent declined offer"))
    add_outbox(session, shipment_id, EventType.OFFER_DECLINED,
               {"reason_code": "AGENT_DECLINED", "agent_id": str(agent.id)})
    OFFERS.labels(outcome="declined").inc()
    session.commit()
    if availability and availability.latitude is not None and availability.longitude is not None:
        try:
            redis_client.geoadd("agents:available", (availability.longitude,
                                                       availability.latitude, str(agent.id)))
        except Exception as exc:
            logger.warning("Could not refresh available-agent cache (%s)", type(exc).__name__)
    return {"status": "declined"}


@router.post("/shipments/{shipment_id}/pickup")
def confirm_pickup(shipment_id: UUID, agent: DeliveryAgent = Depends(get_current_agent),
                   session: Session = Depends(get_session)):
    availability = _move(session, shipment_id, agent.id, DeliveryStatus.AGENT_ASSIGNED,
                          DeliveryStatus.PICKED_UP, EventType.PARCEL_PICKED_UP, "picked up")
    availability.status = AgentStatus.ON_DELIVERY
    availability.updated_at = utc_now()
    session.commit()
    return {"status": "picked_up"}


@router.post("/shipments/{shipment_id}/pickup-failed")
def pickup_failed(shipment_id: UUID, data: FailureIn,
                  agent: DeliveryAgent = Depends(get_current_agent),
                  session: Session = Depends(get_session)):
    availability = _holder(session, shipment_id, agent.id)
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    if shipment.status != DeliveryStatus.AGENT_ASSIGNED:
        raise HTTPException(409, "Pickup can only fail before the parcel is picked up")
    failures = shipment.pickup_attempts + 1
    max_failures = int(os.getenv("MAX_PICKUP_FAILURES", "3"))
    next_status = DeliveryStatus.PICKUP_PENDING if failures < max_failures else DeliveryStatus.ON_HOLD
    if not can_transition(shipment.status, next_status):
        raise HTTPException(409, "Pickup failure transition is not allowed")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.AGENT_ASSIGNED,
    ).values(status=next_status, pickup_attempts=failures,
             hold_reason=None if failures < max_failures else "PICKUP_FAILURE_LIMIT",
             updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, "Shipment was already updated")
    assignment = session.exec(select(ShipmentAssignment).where(
        ShipmentAssignment.shipment_id == shipment_id,
        ShipmentAssignment.agent_id == agent.id,
        ShipmentAssignment.status == AssignmentStatus.ACCEPTED,
    )).first()
    if assignment:
        assignment.status = AssignmentStatus.RELEASED
        assignment.responded_at = utc_now()
    availability.status = AgentStatus.AVAILABLE
    availability.current_shipment_id = None
    availability.updated_at = utc_now()
    session.add(Track(shipment_id=shipment_id, status=next_status, agent_id=agent.id,
                      note=f"pickup failed: {data.reason.value}"))
    add_outbox(session, shipment_id, EventType.PICKUP_FAILED,
               {"agent_id": str(agent.id), "reason": data.reason.value,
                "pickup_attempts": failures})
    if next_status == DeliveryStatus.ON_HOLD:
        add_outbox(session, shipment_id, EventType.SHIPMENT_ON_HOLD,
                   {"reason": "PICKUP_FAILURE_LIMIT", "pickup_attempts": failures})
        add_open_exception(session, shipment_id, ExceptionType.PICKUP_FAILURE,
                           {"reason": data.reason.value, "pickup_attempts": failures})
    else:
        if availability.latitude is not None and availability.longitude is not None:
            try:
                redis_client.geoadd("agents:available", (availability.longitude,
                                                           availability.latitude, str(agent.id)))
            except Exception as exc:
                # Postgres remains authoritative; the next agent ping restores the cache entry.
                logger.warning("Could not refresh available-agent cache (%s)", type(exc).__name__)
    session.commit()
    return {"status": next_status.value, "pickup_attempts": failures}


@router.post("/shipments/{shipment_id}/in-transit")
def start_transit(shipment_id: UUID, agent: DeliveryAgent = Depends(get_current_agent),
                  session: Session = Depends(get_session)):
    _move(session, shipment_id, agent.id, DeliveryStatus.PICKED_UP,
          DeliveryStatus.IN_TRANSIT, EventType.IN_TRANSIT)
    session.commit()
    return {"status": "in_transit"}
