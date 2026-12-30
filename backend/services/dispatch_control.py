from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import Session, select

from db.models import (
    DeliveryStatus,
    ExceptionStatus,
    Shipment,
    ShipmentException,
    Track,
    utc_now,
)
from services.events import EventType, add_outbox
from services.state_machine import can_transition


def queue_held_dispatch(session: Session, shipment_id: UUID, admin_id: UUID,
                        exception_id: UUID | None = None) -> None:
    """Stage a guarded retry in the caller's transaction."""
    if not can_transition(DeliveryStatus.ON_HOLD, DeliveryStatus.PICKUP_PENDING):
        raise HTTPException(409, "Dispatch retry transition is not allowed")
    changed = session.execute(update(Shipment).where(
        Shipment.id == shipment_id, Shipment.status == DeliveryStatus.ON_HOLD,
    ).values(status=DeliveryStatus.PICKUP_PENDING, dispatch_attempts=0,
             next_dispatch_at=None, hold_reason=None, updated_at=utc_now())).rowcount
    if changed != 1:
        raise HTTPException(409, "Only held shipments can be retried")
    session.add(Track(shipment_id=shipment_id, status=DeliveryStatus.PICKUP_PENDING,
                      note=f"dispatch retry requested by admin {admin_id}"))
    add_outbox(session, shipment_id, EventType.DISPATCH_RETRY, {"requested_by": str(admin_id)})
    query = select(ShipmentException).where(
        ShipmentException.shipment_id == shipment_id,
        ShipmentException.status == ExceptionStatus.OPEN,
    )
    if exception_id is not None:
        query = query.where(ShipmentException.id == exception_id)
    for exception in session.exec(query).all():
        exception.status = ExceptionStatus.RESOLVED
