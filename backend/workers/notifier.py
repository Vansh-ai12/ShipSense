import logging

from sqlmodel import Session

from services.events import EventEnvelope, EventType
from services.notifications import record_notification
from workers.base import run_consumer

logger = logging.getLogger(__name__)


def notify_client(env: EventEnvelope, session: Session) -> None:
    record_notification(session, env.event_id, "client_webhook", {
        "event_id": str(env.event_id), "event_type": env.event_type.value,
        "shipment_id": str(env.shipment_id), "occurred_at": env.occurred_at.isoformat(),
        "data": env.data,
    })


HANDLERS = {event_type: notify_client for event_type in EventType}


def main():
    run_consumer("notifier", "shipment-events", HANDLERS)


if __name__ == "__main__":
    from services.worker_heartbeat import worker_heartbeat

    logging.basicConfig(level=logging.INFO)
    with worker_heartbeat("notifier"):
        main()
