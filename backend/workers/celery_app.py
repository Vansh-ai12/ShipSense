import os

from celery import Celery

from services.observability import configure_logging

configure_logging()

app = Celery(
    "shipsense",
    broker=os.getenv("CELERY_BROKER_URL", os.getenv("REDIS_URL", "redis://localhost:6379/1")),
    backend=os.getenv("CELERY_BROKER_URL", os.getenv("REDIS_URL", "redis://localhost:6379/1")),
    include=["workers.tasks", "workers.agent_tasks", "services.notifications"],
)
app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=5,
    broker_transport_options={"socket_connect_timeout": 5, "socket_timeout": 5},
    beat_schedule={
        "process-exception-investigations": {
            "task": "workers.agent_tasks.process_investigations",
            "schedule": 10.0,
        },
        "shipment-sweeps-every-10-seconds": {
            "task": "workers.tasks.run_sweepers",
            "schedule": 10.0,
        },
        "outbox-cleanup-hourly": {
            "task": "workers.tasks.cleanup_outbox",
            "schedule": 3600.0,
        },
        "drain-notifications-every-10-seconds": {
            "task": "services.notifications.drain_notifications",
            "schedule": 10.0,
        },
    },
)
