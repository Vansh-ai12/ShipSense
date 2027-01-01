import logging
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session

from db.models import AgentInvestigation, ExceptionType
from services.events import EventEnvelope, EventType
from workers.base import run_consumer

logger = logging.getLogger(__name__)


def queue_investigation(event: EventEnvelope, session: Session) -> None:
    exception_type = event.data.get("exception_type")
    if not exception_type:
        if event.event_type == EventType.SHIPMENT_ON_HOLD:
            exception_type = event.data.get("reason")
            if exception_type == "PICKUP_FAILURE_LIMIT":
                exception_type = ExceptionType.PICKUP_FAILURE.value
        elif event.event_type == EventType.PICKUP_FAILED:
            exception_type = ExceptionType.PICKUP_FAILURE.value
        elif event.event_type == EventType.DELIVERY_FAILED:
            exception_type = ExceptionType.DELIVERY_FAILURE.value
    if exception_type not in {item.value for item in ExceptionType}:
        exception_type = None
    exception_id = event.data.get("exception_id")
    if exception_id:
        try:
            exception_id = str(UUID(str(exception_id)))
        except ValueError:
            exception_id = None
    session.execute(insert(AgentInvestigation).values(
        event_id=event.event_id, shipment_id=event.shipment_id,
        event_type=event.event_type.value, exception_id=exception_id,
        evidence={"requested_exception_type": exception_type},
    ).on_conflict_do_nothing(index_elements=[AgentInvestigation.event_id]))


HANDLERS = {
    event_type: queue_investigation for event_type in (
        EventType.SHIPMENT_ON_HOLD, EventType.SHIPMENT_STALLED,
        EventType.AGENT_UNREACHABLE, EventType.PICKUP_FAILED, EventType.DELIVERY_FAILED,
    )
}


def main() -> None:
    run_consumer("exception-agent", "shipment-events", HANDLERS)


if __name__ == "__main__":
    from services.worker_heartbeat import worker_heartbeat

    logging.basicConfig(level=logging.INFO)
    with worker_heartbeat("exception-agent"):
        main()
