# LangGraph shipment exception agent

The exception agent investigates shipment failures and records a recommendation.
The dispatcher still owns agent assignment. The exception agent can request a
dispatch retry only after an administrator approves it.

## Runtime flow

1. The dispatcher or a sweeper writes a shipment event to the outbox.
2. The relay publishes it to `shipment-events`.
3. `workers.exception_agent` consumes selected events in the `exception-agent`
   consumer group. It inserts an investigation and commits it with the Kafka
   deduplication marker.
4. Celery Beat schedules `process_investigations` every 10 seconds. A Celery
   worker locks each due investigation and invokes the LangGraph workflow.
5. `load_shipment` reads the current shipment, open exception, recent tracks,
   active assignment and nearby available agents.
6. `choose_action` applies the policy. Conditional edges send retry and escalation
   decisions to `explain_decision`, or finish immediately for wait and no action.
7. A held shipment with a no-agent exception and a nearby agent becomes
   `awaiting_approval`. With no nearby agent, the worker checks again after the
   configured delay, then escalates after the check limit.
8. An admin approves or rejects the recommendation. Approval rechecks the
   shipment, exception, assignment and nearby availability. The shared dispatch
   operation writes the status change, track and `DispatchRetry` outbox event.
9. The relay publishes `DispatchRetry` and the dispatcher searches for an agent.

The graph completes each investigation pass. Approval and the next check are
stored in PostgreSQL using `agent_investigations`. A restart can resume pending
work from that table without a LangGraph checkpoint. Each event has one
investigation, and row locks prevent concurrent workers from processing it
simultaneously. Duplicate events for the same shipment can produce separate
recommendations. Approval rechecks the live state.

## Policy

The first version recommends a retry only for an `ON_HOLD` shipment with an
open `NO_AGENT_IN_RANGE` exception, no active assignment and a recently seen,
active, available agent inside the first dispatch radius. This is a database
availability check. The dispatcher ultimately checks Redis and claims an agent.
Availability can change between approval and dispatch.

Pickup and delivery failures already being handled by the normal workflow
produce no action. Other open exceptions are escalated for operator review.
Final shipments and resolved exceptions produce no action. The model is optional
and can summarize facts and the policy result. It cannot choose or execute an
action. Model failures retain the rule-based explanation.

## Run

From the repository root, configure `.env` and run

```powershell
docker compose up -d --build
```

Compose applies migration `0003_agent_investigations` at API startup and starts
the exception consumer, Celery worker and Beat. To run separately, configure
the same environment and run these commands from `backend`

```powershell
python -m pip install -r requirements.txt
alembic -c alembic.ini upgrade head
python -m workers.exception_agent
```

Also run the existing API, relay, dispatcher, Celery worker and Beat in separate
processes as described in the README. For a local graph demonstration, use a
real shipment ID and an open exception in the database through the normal
shipment flow.

## Admin API

All routes require an admin bearer token.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/admin/agent-investigations?status=awaiting_approval` | List recommendations |
| GET | `/admin/agent-investigations/{id}` | Read evidence and decision |
| POST | `/admin/agent-investigations/{id}/approve` | Recheck and queue the retry |
| POST | `/admin/agent-investigations/{id}/reject` | Record rejection |

Approval returns 409 when the shipment conditions have changed. Review the
current shipment before taking another action. Investigations that exhaust
technical retries are marked `failed` with the error class recorded.

## Configuration

The defaults in `.env.example` keep the optional model disabled.
`EXCEPTION_AGENT_MAX_CHECKS` limits availability rechecks.
`EXCEPTION_AGENT_RECHECK_SECONDS` controls their delay.
`EXCEPTION_AGENT_MAX_ATTEMPTS` limits technical retries.
To enable the optional OpenAI summary, set
`EXCEPTION_AGENT_LLM_ENABLED=true`, `EXCEPTION_AGENT_MODEL` and
`OPENAI_API_KEY` in the secret environment. The summary sends the recorded
status, exception type, attempt count and recent statuses to the model provider.
Keep credentials and OTPs out of graph state.
