import os
from datetime import timedelta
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
from db.schema import DeliveryCode, FailureIn
from services.auth import get_current_agent
from services.events import EventType, add_outbox
from services.exceptions import add_open_exception
from services.generator import hash_code, new_code, verify_code
from services.metrics import OTP_FAILURES
from services.rate_limit import rate_limit
from services.state_machine import can_transition

router = APIRouter()


def _change(session: Session, shipment_id: UUID, agent_id: UUID,
            expected: DeliveryStatus, target: DeliveryStatus, event: EventType,
            data: dict | None = None, note: str | None = None) -> AgentAvailability:
    if not can_transition(expected, target):
        raise RuntimeError(f"Transition {expected.value} -> {target.value} is not allowed")
    availability = session.exec(select(AgentAvailability).where(
        AgentAvailability.agent_id == agent_id,
        AgentAvailability.current_shipment_id == shipment_id,
    )).first()
    if not availability:
        raise HTTPException(403, "Shipment is not assigned to this agent")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == expected,
    ).values(status=target, updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, f"Shipment is not in state {expected.value}")
    session.add(Track(shipment_id=shipment_id, status=target, agent_id=agent_id, note=note))
    add_outbox(session, shipment_id, event, {"agent_id": str(agent_id), **(data or {})})
    return availability


@router.post("/shipments/{shipment_id}/out-for-delivery")
def out_for_delivery(shipment_id: UUID, agent: DeliveryAgent = Depends(get_current_agent),
                     _rate_limit: None = Depends(rate_limit("RATE_LIMIT_OTP")),
                     session: Session = Depends(get_session)):
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    source = shipment.status
    if source not in {DeliveryStatus.IN_TRANSIT, DeliveryStatus.DELIVERY_FAILED}:
        raise HTTPException(409, "Shipment is not ready for delivery")
    if not shipment.recipient_phone:
        raise HTTPException(409, "Recipient phone is required to start a delivery attempt")
    code = new_code()
    availability = session.exec(select(AgentAvailability).where(
        AgentAvailability.agent_id == agent.id,
        AgentAvailability.current_shipment_id == shipment_id,
    )).first()
    if not availability:
        raise HTTPException(403, "Shipment is not assigned to this agent")
    if not can_transition(source, DeliveryStatus.OUT_FOR_DELIVERY):
        raise HTTPException(409, "Delivery retry is not allowed")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == source,
    ).values(status=DeliveryStatus.OUT_FOR_DELIVERY,
             delivery_code_hash=hash_code(code, str(shipment_id)),
             code_attempts=int(os.getenv("OTP_MAX_ATTEMPTS", "3")),
             delivery_code_expires_at=utc_now() + timedelta(seconds=int(os.getenv("OTP_EXPIRY_SECONDS", "600"))),
             updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, "Shipment was already updated")
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.OUT_FOR_DELIVERY,
                      agent_id=agent.id, note="delivery attempt started"))
    event_id = add_outbox(session, shipment_id, EventType.OUT_FOR_DELIVERY,
                          {"agent_id": str(agent.id)})
    # The outbox event is consumed by the notifier; OTP delivery is queued through its SMS provider.
    from services.notifications import encrypt_otp, record_notification
    record_notification(session, event_id, "sms", {
        "shipment_id": str(shipment_id), "recipient_phone": shipment.recipient_phone,
        "encrypted_code": encrypt_otp(code),
    })
    session.commit()
    return {"status": "out_for_delivery"}


@router.post("/shipments/{shipment_id}/deliver")
def deliver(shipment_id: UUID, data: DeliveryCode,
            _rate_limit: None = Depends(rate_limit("RATE_LIMIT_OTP")),
            agent: DeliveryAgent = Depends(get_current_agent),
            session: Session = Depends(get_session)):
    availability = session.exec(select(AgentAvailability).where(
        AgentAvailability.agent_id == agent.id,
        AgentAvailability.current_shipment_id == shipment_id,
    )).first()
    if not availability:
        raise HTTPException(403, "Shipment is not assigned to this agent")
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    if shipment.status != DeliveryStatus.OUT_FOR_DELIVERY:
        raise HTTPException(409, "Shipment is not out for delivery")
    if shipment.delivery_code_expires_at is None or shipment.delivery_code_expires_at <= utc_now():
        raise HTTPException(423, "Delivery code expired; request a fresh delivery attempt")
    if shipment.code_attempts <= 0:
        raise HTTPException(423, "Too many wrong codes, contact support")
    valid = bool(shipment.delivery_code_hash) and verify_code(
        data.code, str(shipment_id), shipment.delivery_code_hash)
    remaining = shipment.code_attempts - 1 if not valid else shipment.code_attempts
    attempt_updated = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.OUT_FOR_DELIVERY,
        Shipment.code_attempts == shipment.code_attempts,
    ).values(code_attempts=remaining)).rowcount
    if attempt_updated != 1:
        session.rollback()
        raise HTTPException(409, "OTP attempt was already processed")
    if not valid:
        session.commit()
        OTP_FAILURES.inc()
        raise HTTPException(403, "Wrong code")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.OUT_FOR_DELIVERY,
    ).values(status=DeliveryStatus.DELIVERED, delivery_code_hash=None,
             delivery_code_expires_at=None, updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, "Shipment was already updated")
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.DELIVERED,
                      agent_id=agent.id, note="delivered with code"))
    add_outbox(session, shipment_id, EventType.DELIVERED, {"agent_id": str(agent.id)})
    availability.status = AgentStatus.AVAILABLE
    availability.current_shipment_id = None
    availability.updated_at = utc_now()
    assignment = session.exec(select(ShipmentAssignment).where(
        ShipmentAssignment.shipment_id == shipment_id,
        ShipmentAssignment.agent_id == agent.id,
        ShipmentAssignment.status == AssignmentStatus.ACCEPTED,
    )).first()
    if assignment:
        assignment.status = AssignmentStatus.COMPLETED
    session.commit()
    if availability.latitude is not None and availability.longitude is not None:
        from services.redis_client import redis_client
        redis_client.geoadd("agents:available", (availability.longitude, availability.latitude,
                                                   str(agent.id)))
    return {"status": "delivered"}


@router.post("/shipments/{shipment_id}/delivery-failed")
def delivery_failed(shipment_id: UUID, data: FailureIn,
                    agent: DeliveryAgent = Depends(get_current_agent),
                    session: Session = Depends(get_session)):
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    attempts = shipment.delivery_attempts + 1
    max_attempts = int(os.getenv("MAX_DELIVERY_ATTEMPTS", "3"))
    target = DeliveryStatus.DELIVERY_FAILED
    if attempts >= max_attempts:
        target = DeliveryStatus.RETURN_INITIATED
    availability = _change(session, shipment_id, agent.id, DeliveryStatus.OUT_FOR_DELIVERY,
                            target, EventType.DELIVERY_FAILED,
                            {"reason": data.reason.value, "delivery_attempts": attempts},
                            data.reason.value)
    session.execute(update(Shipment).where(Shipment.id == shipment_id).values(
        delivery_attempts=attempts, delivery_code_hash=None, delivery_code_expires_at=None,
        updated_at=utc_now()))
    add_open_exception(session, shipment_id, ExceptionType.DELIVERY_FAILURE,
                       {"reason": data.reason.value, "delivery_attempts": attempts})
    if target == DeliveryStatus.RETURN_INITIATED:
        add_outbox(session, shipment_id, EventType.RETURN_INITIATED,
                   {"agent_id": str(agent.id), "reason": data.reason.value})
        session.add(Track(shipment_id=shipment_id, status=target, agent_id=agent.id,
                          note="delivery retry limit reached; return initiated"))
        availability.status = AgentStatus.ON_DELIVERY
    session.commit()
    return {"status": target.value, "delivery_attempts": attempts}


@router.post("/shipments/{shipment_id}/return")
def confirm_return(shipment_id: UUID, agent: DeliveryAgent = Depends(get_current_agent),
                   session: Session = Depends(get_session)):
    availability = _change(session, shipment_id, agent.id, DeliveryStatus.RETURN_INITIATED,
                            DeliveryStatus.RETURNED, EventType.SHIPMENT_RETURNED,
                            note="returned to pickup point")
    availability.status = AgentStatus.AVAILABLE
    availability.current_shipment_id = None
    availability.updated_at = utc_now()
    session.commit()
    if availability.latitude is not None and availability.longitude is not None:
        from services.redis_client import redis_client
        redis_client.geoadd("agents:available", (availability.longitude, availability.latitude,
                                                   str(agent.id)))
    return {"status": "returned"}
