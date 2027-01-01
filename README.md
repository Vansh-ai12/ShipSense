# ShipSense

## Next.js command center

The [admin frontend](frontend/README.md) contains shipment operations and AI
reviews. The [simulation frontend](simulation-frontend/README.md) is a separate
Next.js application for the synthetic fleet, live telemetry and chat coordinator.
They run locally on ports 3000 and 3001.

For Vercel, import this GitHub repository and set the **Root Directory** to
`frontend`. Configure `SHIPSENSE_API_URL` with the public HTTPS URL of the
FastAPI backend. See the [deployment guide](docs/simulation-demo.md)
for setup. Deploy a second Vercel project with Root Directory set to
`simulation-frontend`. The [demonstration guide](docs/simulation-demo.md)
explains both deployments and the simulation-to-admin approval workflow.

## Operations console

For a local demo, run

```powershell
python scripts/dev_setup.py
docker compose up -d --build
docker compose exec api python scripts.py
```

Open [the admin console](http://localhost:8000/dashboard) and sign in using
the credentials in your local `.env`. The [operations guide](docs/operations-console.md)
explains simulation scenarios, Redis location tracking and admin reviews.

Event-driven shipment dispatch API built with FastAPI, SQLModel, PostgreSQL, Redis, Kafka, and Celery.

## Architecture

```mermaid
flowchart LR
    Client[Client API] --> API[FastAPI]
    Agent[Delivery agent] --> API
    API --> PG[(PostgreSQL)]
    API --> Outbox[Transactional outbox]
    Outbox --> Relay[Outbox relay]
    Relay --> Kafka[(Kafka shipment-events)]
    Kafka --> Dispatcher[Dispatcher]
    Kafka --> Notifier[Notifier]
    Dispatcher --> Redis[(Redis GEO)]
    Dispatcher --> PG
    Notifier --> Notifications[(Notifications)]
    Notifications --> Celery[Celery worker]
    Celery --> Webhook[Client webhook]
    Celery --> SMS[SMS provider]
    Beat[Celery beat] --> Sweepers[Expiry and recovery sweepers]
    Sweepers --> PG
    Sweepers --> Redis
```

## Run locally

1. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` plus unique random `JWT_SECRET` and `CODE_SECRET` values. Add production webhook and SMS credentials through your secret store.
2. Start the complete stack: `docker compose up -d --build`.
3. API docs are at [http://localhost:8000/docs](http://localhost:8000/docs). Liveness is `/health`; dependency readiness is `/ready`; Prometheus metrics are at `/metrics`.
4. Seed an admin with `ADMIN_EMAIL` and `ADMIN_PASSWORD` set in the environment, then run `docker compose exec api python scripts.py`. An agent can be seeded with `AGENT_NAME`, `AGENT_PHONE`, and `AGENT_PASSWORD` too.
5. Seed a client with a provided secret key by setting `CLIENT_NAME` and `CLIENT_API_KEY`, then run `docker compose exec api python create_client.py`. The script stores only its SHA-256 hash and never prints the key.

For a new database, Compose runs `alembic upgrade head` before starting the API. For an existing database created by the previous application, back it up, verify it matches the original schema, then run `docker compose exec api alembic stamp 0001_baseline` followed by `docker compose exec api alembic upgrade head`. The baseline downgrade is intentionally disabled to prevent accidental data loss.

## Start processes individually

Run these from the `backend` directory after configuring the same environment variables and applying migrations with `alembic -c alembic.ini upgrade head`.

- API: `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- Outbox relay: `python -m workers.outbox_relay`
- Dispatcher: `python -m workers.dispatcher`
- Notifier: `python -m workers.notifier`
- Celery worker: `python -m workers.celery_worker`
- Celery beat: `python -m workers.celery_beat`

## API routes

| Purpose | Method and path |
| --- | --- |
| Admin login | `POST /auth/login` |
| Agent login | `POST /agents/login` |
| Agent ping | `POST /agents/ping` |
| Register shipment (client API key) | `POST /ships/register_event` |
| Admin lists and reads | `GET /ships/clients`, `GET /ships/orders`, `GET /ships/shipments`, `GET /ships/orders/{id}`, `GET /ships/shipments/{id}` |
| Offer response | `POST /shipments/{id}/accept`, `POST /shipments/{id}/decline` |
| Pickup and transit | `POST /shipments/{id}/pickup`, `POST /shipments/{id}/pickup-failed`, `POST /shipments/{id}/in-transit` |
| Delivery and return | `POST /shipments/{id}/out-for-delivery`, `POST /shipments/{id}/deliver`, `POST /shipments/{id}/delivery-failed`, `POST /shipments/{id}/return` |
| Client or admin cancellation | `POST /shipments/{id}/cancel` |
| Admin dispatch controls | `POST /admin/shipments/{id}/retry-dispatch`, `POST /admin/shipments/{id}/force-release` |
| Admin OTP and outbox controls | `POST /admin/shipments/{id}/otp/regenerate`, `GET /admin/outbox/dead`, `POST /admin/outbox/{event_id}/requeue` |
| Health and metrics | `GET /health`, `GET /healthz`, `GET /ready`, `GET /metrics` |

Agent identity comes from a JWT. Delivery OTP is accepted in a JSON body and never returned by an API.

## Tests

Start PostgreSQL 16 and Redis 7, create a dedicated `shipsense_test` database, then from `backend` run:

```powershell
python -m pip install -r requirements.txt
alembic -c alembic.ini upgrade head
pytest --cov=. --cov-report=term-missing --cov-report=xml:coverage.xml
ruff check .
mypy .
```

CI starts PostgreSQL and Redis service containers, runs the migration, lint, type check, and pytest with a coverage artifact. Kafka publishing is replaced by a fake publisher in tests; the relay catches up from the durable outbox after broker recovery.

## Failure behavior

| Component | Failure | Behavior | Test |
| --- | --- | --- | --- |
| Registration | Client retries the same external order ID | Unique constraint and transaction return one shipment | `test_parallel_duplicate_registrations_are_idempotent` |
| Redis ping | Redis is unavailable | Ping returns 503 | `test_agent_ping_returns_503_when_redis_is_down` |
| Dispatcher | No agent is in range | Attempts are backed off, radius widens, then shipment enters ON_HOLD with an exception | `test_no_agent_retries_then_holds` |
| Offer | Agent does not respond | Sweeper expires offer, frees agent, and emits OfferExpired | `test_offer_expiry_reoffers_and_late_accept_conflicts` |
| OTP | Wrong code or expired code | Attempts decrement; lockout returns 423; code is hashed and expires | `test_otp_hash_verify_and_lockout` |
| Kafka | Broker is unavailable | Registration remains committed in Postgres; relay retries and later publishes | `test_relay_survives_kafka_down_and_catches_up` |
| Consumer | Duplicate or invalid event | ProcessedEvent dedupes; invalid envelope is sent directly to DLQ | `test_consumer_dedupe_and_invalid_envelope_dlq` |
| Delivery | Repeated delivery failure | New OTPs are issued for retry; threshold starts return flow | `test_delivery_failure_retry_then_return` |
| Authorization | Client or another agent attempts protected work | Admin routes require admin JWT; shipment ownership is checked against agent JWT | `test_client_cannot_call_admin_and_agent_cannot_act_for_other_agent` |

## LangGraph exception agent

The exception agent consumes lifecycle events, investigates current shipment
conditions and records recommendations for an admin. Approved dispatch retries
use the existing guarded dispatch operation. See the
[exception agent guide](docs/exception-agent.md) for the graph, configuration,
approval routes and run commands.

