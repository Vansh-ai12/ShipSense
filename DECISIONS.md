# Implementation decisions

- PostgreSQL is the source of truth for shipment state and assignment expiry. Redis is only a searchable cache; database compare-and-set updates decide winners.
- Keep the existing shipment event topic and event names. New failure and exception events use the existing `shipment-events` topic.
- Keep `/healthz` for compatibility and add `/health` and `/ready` as requested.
- Use Alembic migrations for schema creation and stop creating tables in the API lifespan. The baseline migration represents the original SQLModel metadata; subsequent migrations contain explicit schema deltas.
- Notification provider endpoints and SMS credentials remain environment-driven. The console provider is development-only and production must not log OTP values.
- Celery uses Redis as broker/result backend. Beat schedules database sweepers; task handlers are safe to re-run.
- Alembic history is forward-only. Downgrades that would discard newly collected exception, notification, retry, or outbox data raise an error; roll back application code against the additive schema instead.
- Mypy suppresses dynamic SQLModel/SQLAlchemy expression typing diagnostics (such as ORM columns appearing as Python values) and untyped third-party Kafka/Celery stubs; it still checks the remaining first-party annotations. Ruff ignores B008 for FastAPI dependency defaults and BLE001 in transaction/retry boundaries where broad catches are intentional.
- Admin force-release only closes active assignments and frees the agent; the shipment remains ON_HOLD for an explicit retry-dispatch action. This avoids silently resuming a shipment that an operator intentionally held.
