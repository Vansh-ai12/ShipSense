import logging
import os
import signal
import time

from kafka import KafkaConsumer
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session

from db.engine import engine
from db.models import ProcessedEvent
from services.events import EventEnvelope
from services.kafka import publish_event
from services.metrics import CONSUMER_EVENTS
from services.observability import configure_logging, event_id_var, request_id_var, shipment_id_var

configure_logging()

logger = logging.getLogger(__name__)
BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9094")
MAX_TRIES = int(os.getenv("CONSUMER_MAX_TRIES", "3"))
stop = False


def _term(*_args) -> None:
    global stop
    stop = True


def _dead_letter(topic: str, msg, group_id: str, error: str, attempts: int) -> None:
    publish_event(
        f"{topic}.dlq",
        key=msg.key.decode() if msg.key else "unknown",
        value={
            "original": msg.value.decode(errors="replace"),
            "original_topic": topic,
            "failed_in": group_id,
            "error": error[:500],
            "attempt_count": attempts,
        },
    )
    logger.error("Dead-lettered message in %s", group_id)
    CONSUMER_EVENTS.labels(consumer=group_id, outcome="dlq").inc()


def _process_valid(group_id: str, topic: str, handlers: dict, msg,
                   env: EventEnvelope) -> None:
    handler = handlers.get(env.event_type)
    if handler is None:
        return

    last_error = ""
    for attempt in range(1, MAX_TRIES + 1):
        try:
            with Session(engine) as session:
                result = session.execute(
                    insert(ProcessedEvent)
                    .values(event_id=env.event_id, consumer=group_id)
                    .on_conflict_do_nothing()
                    .returning(ProcessedEvent.event_id)
                )
                if result.scalar_one_or_none() is None:
                    return
                handler(env, session)
                session.commit()
            CONSUMER_EVENTS.labels(consumer=group_id, outcome="processed").inc()
            return
        except Exception as exc:
            last_error = type(exc).__name__
            CONSUMER_EVENTS.labels(consumer=group_id, outcome="failed").inc()
            logger.warning("%s failed on event %s (%s/%s): %s",
                           group_id, env.event_id, attempt, MAX_TRIES, last_error)
            time.sleep(attempt)
    _dead_letter(topic, msg, group_id, last_error, MAX_TRIES)


def _process(group_id: str, topic: str, handlers: dict, msg) -> None:
    try:
        env = EventEnvelope.model_validate_json(msg.value)
    except ValidationError as exc:
        _dead_letter(topic, msg, group_id, f"invalid envelope: {exc}", 0)
        return

    event_token = event_id_var.set(str(env.event_id))
    shipment_token = shipment_id_var.set(str(env.shipment_id))
    request_token = request_id_var.set(str(env.event_id))
    try:
        _process_valid(group_id, topic, handlers, msg, env)
    finally:
        request_id_var.reset(request_token)
        shipment_id_var.reset(shipment_token)
        event_id_var.reset(event_token)


def run_consumer(group_id: str, topic: str, handlers: dict) -> None:
    signal.signal(signal.SIGTERM, _term)
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=BOOTSTRAP,
        group_id=group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        request_timeout_ms=int(os.getenv("KAFKA_REQUEST_TIMEOUT_MS", "5000")),
        bootstrap_timeout_ms=int(os.getenv("KAFKA_CONNECT_TIMEOUT_MS", "5000")),
        consumer_timeout_ms=1000,
    )
    logger.info("%s consuming %s", group_id, topic)
    try:
        while not stop:
            batch = consumer.poll(timeout_ms=1000, max_records=1)
            for records in batch.values():
                for msg in records:
                    _process(group_id, topic, handlers, msg)
                    consumer.commit()
    finally:
        consumer.close()
