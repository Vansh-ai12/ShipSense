import logging
import os
import signal
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import aliased
from sqlmodel import Session, col, select

from db.engine import engine
from db.models import OutboxEvent
from services.kafka import publish_event
from services.metrics import OUTBOX_EVENTS, OUTBOX_OLDEST_AGE
from services.observability import configure_logging, event_id_var, request_id_var, shipment_id_var

configure_logging()

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = int(os.getenv("OUTBOX_MAX_ATTEMPTS", "10"))
MAX_CONSECUTIVE_FAILS = 3
stop = False


def _term(*_):
    global stop
    stop = True


def now() -> datetime:
    return datetime.now(UTC)


def relay_once(batch: int = 50) -> int:
    with Session(engine) as session:
        oldest = session.exec(select(OutboxEvent).where(
            col(OutboxEvent.published_at).is_(None)
        ).order_by(OutboxEvent.created_at).limit(1)).first()
        if oldest:
            oldest_age = (now() - oldest.created_at).total_seconds()
            OUTBOX_OLDEST_AGE.set(oldest_age)
            logger.info("Outbox oldest unpublished age_seconds=%.1f", oldest_age)
        else:
            OUTBOX_OLDEST_AGE.set(0)
        prior = aliased(OutboxEvent)
        rows = session.exec(
            select(OutboxEvent)
            .where(col(OutboxEvent.published_at).is_(None),
                   col(OutboxEvent.dead_at).is_(None),
                   OutboxEvent.next_attempt_at <= now())
            .where(~exists(select(prior.id).where(
                prior.key == OutboxEvent.key,
                or_(prior.created_at < OutboxEvent.created_at,
                    and_(prior.created_at == OutboxEvent.created_at,
                         prior.id < OutboxEvent.id)),
                col(prior.published_at).is_(None),
            )))
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(batch)
            .with_for_update(skip_locked=True)
        ).all()

        failed_keys: set[str] = set()
        consecutive_fails = 0

        for row in rows:
            if row.key in failed_keys:          
                continue
            if consecutive_fails >= MAX_CONSECUTIVE_FAILS:  
                break
            request_token = request_id_var.set(str(row.id))
            event_token = event_id_var.set(str(row.id))
            shipment_token = shipment_id_var.set(row.key)
            try:
                publish_event(row.topic, key=row.key, value=row.payload, timeout=5)
                row.published_at = now()
                OUTBOX_EVENTS.labels(outcome="published").inc()
                consecutive_fails = 0
            except Exception as exc:
                row.attempts += 1
                row.last_error = type(exc).__name__
                OUTBOX_EVENTS.labels(outcome="failed").inc()
                if row.attempts >= MAX_ATTEMPTS:
                    row.dead_at = now()
                    OUTBOX_EVENTS.labels(outcome="dead").inc()
                    logger.error("Outbox event %s marked dead after %s attempts",
                                 row.id, row.attempts)
                else:
                    row.next_attempt_at = now() + timedelta(seconds=min(2 ** row.attempts, 300))
                failed_keys.add(row.key)
                consecutive_fails += 1
                level = logging.ERROR if row.attempts >= MAX_ATTEMPTS else logging.WARNING
                logger.log(level, "Publish failed for event %s (attempt %s; error=%s)",
                           row.id, row.attempts, type(exc).__name__)
            session.add(row)
            request_id_var.reset(request_token)
            event_id_var.reset(event_token)
            shipment_id_var.reset(shipment_token)

        session.commit()
        return len(rows)


def loop():
    signal.signal(signal.SIGTERM, _term)                 # fix 5
    while not stop:
        try:
            if relay_once() == 0:
                time.sleep(1)
        except Exception as exc:
            logger.error("relay_once crashed (%s), retrying", type(exc).__name__)
            time.sleep(5)


if __name__ == "__main__":
    from services.worker_heartbeat import worker_heartbeat

    with worker_heartbeat("outbox-relay"):
        loop()
