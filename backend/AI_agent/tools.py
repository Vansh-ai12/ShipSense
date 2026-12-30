import math
import os
from datetime import timedelta
from uuid import UUID

from sqlmodel import Session, select

from db.models import (
    AgentAvailability,
    AgentStatus,
    AssignmentStatus,
    DeliveryAgent,
    ExceptionStatus,
    ExceptionType,
    Shipment,
    ShipmentAssignment,
    ShipmentException,
    Track,
    utc_now,
)


def _distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + (
        math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 6371 * 2 * math.asin(math.sqrt(min(1, a)))


def has_nearby_agent(session: Session, shipment: Shipment) -> bool:
    # A held dispatch restarts at attempt zero, so check the first search radius.
    radius = float(os.getenv("DISPATCH_RADII_KM", "3,5,10").split(",")[0])
    cutoff = utc_now() - timedelta(seconds=int(os.getenv("AGENT_OFFLINE_SECONDS", "300")))
    rows = session.exec(
        select(AgentAvailability).join(DeliveryAgent, DeliveryAgent.id == AgentAvailability.agent_id)
        .where(AgentAvailability.status == AgentStatus.AVAILABLE,
               AgentAvailability.current_shipment_id.is_(None),
               AgentAvailability.last_seen_at >= cutoff,
               AgentAvailability.latitude.is_not(None),
               AgentAvailability.longitude.is_not(None),
               DeliveryAgent.is_active.is_(True),
               AgentAvailability.latitude >= shipment.pickup_lat - radius / 110,
               AgentAvailability.latitude <= shipment.pickup_lat + radius / 110)
    ).all()
    return any(
        row.latitude is not None and row.longitude is not None
        and _distance_km(shipment.pickup_lat, shipment.pickup_lng,
                         row.latitude, row.longitude) <= radius
        for row in rows
    )


def has_active_assignment(session: Session, shipment_id: UUID) -> bool:
    return session.exec(select(ShipmentAssignment.id).where(
        ShipmentAssignment.shipment_id == shipment_id,
        ShipmentAssignment.status.in_([AssignmentStatus.OFFERED, AssignmentStatus.ACCEPTED]),
    )).first() is not None


def load_context(session: Session, shipment_id: UUID, exception_id: str | None,
                 exception_type: str | None) -> dict:
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        return {"evidence": ["Shipment no longer exists"]}
    query = select(ShipmentException).where(
        ShipmentException.shipment_id == shipment_id,
        ShipmentException.status == ExceptionStatus.OPEN,
    )
    if exception_id:
        query = query.where(ShipmentException.id == UUID(exception_id))
    elif exception_type:
        query = query.where(ShipmentException.type == ExceptionType(exception_type))
    exception = session.exec(query.order_by(ShipmentException.detected_at.desc()).limit(1)).first()
    tracks = session.exec(select(Track).where(Track.shipment_id == shipment_id)
                          .order_by(Track.created_at.desc()).limit(5)).all()
    return {
        "shipment_status": shipment.status.value,
        "hold_reason": shipment.hold_reason or "",
        "dispatch_attempts": shipment.dispatch_attempts,
        "exception_id": str(exception.id) if exception else "",
        "exception_type": exception.type.value if exception else "",
        "nearby_available": has_nearby_agent(session, shipment),
        "active_assignment": has_active_assignment(session, shipment_id),
        "evidence": [
            f"Status: {shipment.status.value}",
            f"Open exception: {exception.type.value if exception else 'none'}",
            f"Dispatch attempts: {shipment.dispatch_attempts}",
            "Recent statuses: " + ", ".join(t.status.value for t in tracks),
        ],
    }
