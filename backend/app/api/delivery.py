from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlmodel import Session, select

from db.engine import get_session
from db.models import (AgentAvailability, AgentStatus, DeliveryStatus,
                       Shipment, Track, utc_now)
from services.events import EventType, add_outbox
from services.generator import hash_code, new_code, verify_code

router = APIRouter()


def _holder(session: Session, shipment_id: UUID, agent_id: UUID) -> AgentAvailability:
    """The agent must be the one currently holding this shipment."""
    holds = session.exec(select(AgentAvailability).where(
        AgentAvailability.agent_id == agent_id,
        AgentAvailability.current_shipment_id == shipment_id)).first()
    if not holds:
        raise HTTPException(403, "Shipment is not assigned to this agent")
    return holds


def _move(session: Session, shipment_id: UUID, agent_id: UUID,
          from_status: DeliveryStatus, to_status: DeliveryStatus,
          event: EventType, extra: dict | None = None, note: str | None = None):
    holds = _holder(session, shipment_id, agent_id)
    res = session.execute(
        update(Shipment)
        .where(Shipment.id == shipment_id, Shipment.status == from_status)
        .values(status=to_status, updated_at=utc_now())
    )
    if res.rowcount != 1:
        session.rollback()
        raise HTTPException(409, f"Shipment is not in state {from_status.value}")
    session.add(Track(shipment_id=shipment_id, status=to_status, agent_id=agent_id, note=note))
    add_outbox(session, shipment_id, event, {"agent_id": str(agent_id), **(extra or {})})
    return holds


# DEV ONLY: agent_id comes from the URL. Swap to the agent token once agent login exists.
@router.post("/shipments/{shipment_id}/pickup")
def confirm_pickup(shipment_id: UUID, agent_id: UUID, session: Session = Depends(get_session)):
    holds = _move(session, shipment_id, agent_id, DeliveryStatus.AGENT_ASSIGNED,
                  DeliveryStatus.PICKED_UP, EventType.PARCEL_PICKED_UP, note="picked up")
    holds.status = AgentStatus.ON_DELIVERY
    holds.updated_at = utc_now()
    session.commit()
    return {"status": "picked_up"}


@router.post("/shipments/{shipment_id}/in-transit")
def start_transit(shipment_id: UUID, agent_id: UUID, session: Session = Depends(get_session)):
    _move(session, shipment_id, agent_id, DeliveryStatus.PICKED_UP,
          DeliveryStatus.IN_TRANSIT, EventType.IN_TRANSIT)
    session.commit()
    return {"status": "in_transit"}


@router.post("/shipments/{shipment_id}/out-for-delivery")
def out_for_delivery(shipment_id: UUID, agent_id: UUID, session: Session = Depends(get_session)):
    code = new_code()
    _move(session, shipment_id, agent_id, DeliveryStatus.IN_TRANSIT,
          DeliveryStatus.OUT_FOR_DELIVERY, EventType.OUT_FOR_DELIVERY)
    session.execute(
        update(Shipment).where(Shipment.id == shipment_id)
        .values(delivery_code_hash=hash_code(code, str(shipment_id)), code_attempts=3)
    )
    session.commit()
    # DEV ONLY: stands in for the SMS to the recipient. Never return the code to the agent.
    print(f"[DEV] delivery code for shipment {shipment_id}: {code}", flush=True)
    return {"status": "out_for_delivery"}


@router.post("/shipments/{shipment_id}/deliver")
def deliver(shipment_id: UUID, agent_id: UUID, code: str,
            session: Session = Depends(get_session)):
    _holder(session, shipment_id, agent_id)          # strangers can't burn attempts
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(404, "Shipment not found")
    if shipment.status != DeliveryStatus.OUT_FOR_DELIVERY:
        raise HTTPException(409, "Shipment is not out for delivery")

    burned = session.execute(                        # burn an attempt BEFORE checking
        update(Shipment)
        .where(Shipment.id == shipment_id, Shipment.code_attempts > 0)
        .values(code_attempts=Shipment.code_attempts - 1)
    ).rowcount
    session.commit()                                 # the burn persists even if the code is wrong
    if burned != 1:
        raise HTTPException(423, "Too many wrong codes, contact support")

    session.refresh(shipment)
    if not shipment.delivery_code_hash or not verify_code(code, str(shipment_id), shipment.delivery_code_hash):
        raise HTTPException(403, "Wrong code")

    holds = _move(session, shipment_id, agent_id, DeliveryStatus.OUT_FOR_DELIVERY,
                  DeliveryStatus.DELIVERED, EventType.DELIVERED, note="delivered with code")
    holds.status = AgentStatus.AVAILABLE
    holds.current_shipment_id = None
    holds.updated_at = utc_now()
    session.commit()
    return {"status": "delivered"}


@router.post("/shipments/{shipment_id}/delivery-failed")
def delivery_failed(shipment_id: UUID, agent_id: UUID, reason: str,
                    session: Session = Depends(get_session)):
    _move(session, shipment_id, agent_id, DeliveryStatus.OUT_FOR_DELIVERY,
          DeliveryStatus.DELIVERY_FAILED, EventType.DELIVERY_FAILED,
          extra={"reason": reason}, note=reason)
    session.execute(update(Shipment).where(Shipment.id == shipment_id)
                    .values(delivery_attempts=Shipment.delivery_attempts + 1))
    session.commit()
    return {"status": "delivery_failed"}