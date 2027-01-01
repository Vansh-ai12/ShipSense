"""Process heartbeats for the operations studio. These do not prove task success."""
import logging
from contextlib import contextmanager
from threading import Event, Thread

from db.models import utc_now
from services.redis_client import redis_client

logger = logging.getLogger(__name__)
WORKERS = ("outbox-relay", "dispatcher", "notifier", "exception-agent",
           "simulator", "celery-worker", "celery-beat")
PREFIX = "shipsense:workers:heartbeat:"


@contextmanager
def worker_heartbeat(name: str):
    if name not in WORKERS:
        raise ValueError("Unknown worker")
    stop = Event()

    def pulse():
        while not stop.is_set():
            try:
                redis_client.set(PREFIX + name, utc_now().isoformat(), ex=25)
            except Exception as exc:
                logger.warning("Worker heartbeat unavailable (%s)", type(exc).__name__)
            stop.wait(5)

    thread = Thread(target=pulse, name="heartbeat-" + name, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=4)


def worker_status() -> list[dict]:
    try:
        values = redis_client.mget([PREFIX + name for name in WORKERS])
        return [{"name": name, "last_seen_at": value, "online": value is not None}
                for name, value in zip(WORKERS, values, strict=True)]
    except Exception:
        return [{"name": name, "last_seen_at": None, "online": None} for name in WORKERS]
