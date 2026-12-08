import logging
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
    Client,
    DeliveryStatus,
    Order,
    OutboxEvent,
    Role,
    Shipment,
    ShipmentAssignment,
    Track,
    User,
    utc_now,
)
from services.auth import get_client_or_admin, require_roles
from services.events import EventType, add_outbox
from services.redis_client import redis_client
from services.state_machine import PRE_PICKUP_STATUSES, can_transition

shipment_router = APIRouter()
admin_router = APIRouter()
logger = logging.getLogger(__name__)


@shipment_router.post("/shipments/{shipment_id}/cancel")
def cancel_shipment(shipment_id: UUID,
                    principal: tuple[Client | None, User | None] = Depends(get_client_or_admin),
                    session: Session = Depends(get_session)):
    client, admin = principal
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    order = session.get(Order, shipment.order_id)
    if not admin and (not client or not order or order.client_id != client.id):
        raise HTTPException(403, "Shipment does not belong to this client")
    if shipment.status not in PRE_PICKUP_STATUSES:
        raise HTTPException(409, "Shipment was picked up; use the return flow")
    if not can_transition(shipment.status, DeliveryStatus.CANCELLED):
        raise HTTPException(409, "Shipment cannot be cancelled in its current state")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == shipment.status,
    ).values(status=DeliveryStatus.CANCELLED, updated_at=utc_now())).rowcount
    if changed != 1:
        session.rollback()
        raise HTTPException(409, "Shipment was already updated")
    assignments = session.exec(select(ShipmentAssignment).where(
        ShipmentAssignment.shipment_id == shipment_id,
        ShipmentAssignment.status.in_([AssignmentStatus.OFFERED, AssignmentStatus.ACCEPTED]),
    )).all()
    for assignment in assignments:
        assignment.status = AssignmentStatus.RELEASED
        assignment.responded_at = utc_now()
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == assignment.agent_id,
            AgentAvailability.current_shipment_id == shipment_id,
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
                except Exception as exc:
                    logger.warning("Could not refresh available-agent cache (%s)", type(exc).__name__)
    if order:
        order.has_cancelled = True
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.CANCELLED,
                      note="cancelled by admin" if admin else "cancelled by client"))
    add_outbox(session, shipment_id, EventType.SHIPMENT_CANCELLED,
               {"cancelled_by": "admin" if admin else "client"})
    session.commit()
    return {"status": "cancelled"}


@admin_router.post("/shipments/{shipment_id}/retry-dispatch")
def retry_dispatch(shipment_id: UUID,
                   admin: User = Depends(require_roles(Role.ADMIN)),
                   session: Session = Depends(get_session)):
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    if shipment.status != DeliveryStatus.ON_HOLD:
        raise HTTPException(409, "Only held shipments can be retried")
    if not can_transition(DeliveryStatus.ON_HOLD, DeliveryStatus.PICKUP_PENDING):
        raise HTTPException(409, "Dispatch retry transition is not allowed")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.ON_HOLD,
    ).values(status=DeliveryStatus.PICKUP_PENDING, dispatch_attempts=0,
             next_dispatch_at=None, hold_reason=None, updated_at=utc_now())).rowcount
    if not changed:
        session.rollback()
        raise HTTPException(409, "Shipment was already updated")
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.PICKUP_PENDING,
                      note=f"dispatch retry requested by admin {admin.id}"))
    add_outbox(session, shipment_id, EventType.DISPATCH_RETRY,
               {"requested_by": str(admin.id)})
    from db.models import ExceptionStatus, ShipmentException
    for exception in session.exec(select(ShipmentException).where(
        ShipmentException.shipment_id == shipment_id,
        ShipmentException.status == ExceptionStatus.OPEN,
    )).all():
        exception.status = ExceptionStatus.RESOLVED
    session.commit()
    return {"status": "dispatch_retry_queued"}


@admin_router.post("/shipments/{shipment_id}/force-release")
def force_release(shipment_id: UUID,
                  admin: User = Depends(require_roles(Role.ADMIN)),
                  session: Session = Depends(get_session)):
    shipment = session.get(Shipment, shipment_id)
    if not shipment or shipment.status != DeliveryStatus.ON_HOLD:
        raise HTTPException(404 if not shipment else 409, "Shipment is not held")
    assignments = session.exec(select(ShipmentAssignment).where(
        ShipmentAssignment.shipment_id == shipment_id,
        ShipmentAssignment.status.in_([AssignmentStatus.OFFERED, AssignmentStatus.ACCEPTED]),
    )).all()
    if not assignments:
        return {"status": "released"}
    released_agents = []
    for assignment in assignments:
        assignment.status = AssignmentStatus.RELEASED
        assignment.responded_at = utc_now()
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == assignment.agent_id,
            AgentAvailability.current_shipment_id == shipment_id,
        )).first()
        if availability:
            availability.status = AgentStatus.AVAILABLE
            availability.current_shipment_id = None
            availability.updated_at = utc_now()
            released_agents.append(availability)
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.ON_HOLD,
                      note=f"admin force released held shipment {admin.id}"))
    session.commit()
    for availability in released_agents:
        if availability.latitude is not None and availability.longitude is not None:
            try:
                redis_client.geoadd("agents:available", (availability.longitude,
                                                           availability.latitude,
                                                           str(availability.agent_id)))
            except Exception as exc:
                logger.warning("Could not refresh available-agent cache (%s)", type(exc).__name__)
    return {"status": "released"}


@admin_router.post("/shipments/{shipment_id}/otp/regenerate")
def regenerate_otp(shipment_id: UUID,
                   admin: User = Depends(require_roles(Role.ADMIN)),
                   session: Session = Depends(get_session)):
    shipment = session.get(Shipment, shipment_id)
    if not shipment or shipment.status != DeliveryStatus.OUT_FOR_DELIVERY:
        raise HTTPException(409, "Shipment is not currently out for delivery")
    if not shipment.recipient_phone:
        raise HTTPException(409, "Recipient phone is required to send a delivery code")
    if (shipment.delivery_code_hash and shipment.code_attempts > 0
            and shipment.delivery_code_expires_at is not None
            and shipment.delivery_code_expires_at > utc_now()):
        return {"status": "otp_already_valid"}
    from services.generator import hash_code, new_code
    from services.notifications import encrypt_otp, record_notification
    code = new_code()
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.OUT_FOR_DELIVERY,
    ).values(delivery_code_hash=hash_code(code, str(shipment_id)),
             code_attempts=int(os.getenv("OTP_MAX_ATTEMPTS", "3")),
             delivery_code_expires_at=utc_now() + timedelta(seconds=int(os.getenv("OTP_EXPIRY_SECONDS", "600"))),
             updated_at=utc_now())).rowcount
    if not changed:
        session.rollback()
        raise HTTPException(409, "Shipment was already updated")
    event_id = add_outbox(session, shipment_id, EventType.OTP_REGENERATED,
                          {"requested_by": str(admin.id)})
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.OUT_FOR_DELIVERY,
                      note=f"OTP regenerated by admin {admin.id}"))
    record_notification(session, event_id, "sms", {
        "shipment_id": str(shipment_id), "recipient_phone": shipment.recipient_phone,
        "encrypted_code": encrypt_otp(code),
    })
    session.commit()
    return {"status": "otp_regenerated"}


@admin_router.get("/outbox/dead")
def list_dead_outbox(limit: int = 50,
                     admin: User = Depends(require_roles(Role.ADMIN)),
                     session: Session = Depends(get_session)):
    rows = session.exec(select(OutboxEvent).where(OutboxEvent.dead_at.is_not(None))
                        .order_by(OutboxEvent.dead_at).limit(min(max(limit, 1), 200))).all()
    return [{"id": row.id, "topic": row.topic, "key": row.key,
             "attempts": row.attempts, "last_error": row.last_error,
             "dead_at": row.dead_at} for row in rows]


@admin_router.post("/outbox/{event_id}/requeue")
def requeue_dead_outbox(event_id: UUID,
                        admin: User = Depends(require_roles(Role.ADMIN)),
                        session: Session = Depends(get_session)):
    row = session.get(OutboxEvent, event_id)
    if not row or row.dead_at is None:
        raise HTTPException(404, "Dead outbox event not found")
    row.dead_at = None
    row.attempts = 0
    row.last_error = None
    row.next_attempt_at = utc_now()
    session.commit()
    return {"status": "requeued", "id": str(event_id)}
