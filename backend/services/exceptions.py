from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session

from db.models import (
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    ShipmentException,
)
from services.events import EventType, add_outbox


def add_open_exception(
    session: Session,
    shipment_id: UUID,
    exception_type: ExceptionType,
    details: dict,
    severity: ExceptionSeverity = ExceptionSeverity.MEDIUM,
) -> UUID | None:
    """Create an open exception once and emit its associated lifecycle event."""
    result = session.execute(
        insert(ShipmentException)
        .values(shipment_id=shipment_id, type=exception_type, severity=severity,
                status=ExceptionStatus.OPEN, details=details)
        .on_conflict_do_nothing(
            index_elements=[ShipmentException.shipment_id, ShipmentException.type],
            index_where=ShipmentException.status == ExceptionStatus.OPEN,
        )
        .returning(ShipmentException.id)
    )
    exception_id = result.scalar_one_or_none()
    if exception_id is None:
        return None
    if exception_type in {ExceptionType.STALLED, ExceptionType.AGENT_UNREACHABLE}:
        event = (EventType.SHIPMENT_STALLED if exception_type == ExceptionType.STALLED
                 else EventType.AGENT_UNREACHABLE)
        add_outbox(session, shipment_id, event,
                   {"exception_id": str(exception_id), "exception_type": exception_type.value,
                    "details": details})
    return exception_id
