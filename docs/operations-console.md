# Operations console and delivery simulation

## Local quick start

From the repository root, with Docker Desktop running

```powershell
python scripts/dev_setup.py
docker compose up -d --build
docker compose exec api python scripts.py
```

Open [the operations console](http://localhost:8000/dashboard). Sign in with
the `ADMIN_EMAIL` and `ADMIN_PASSWORD` in the local ignored `.env`. The setup
script creates random secrets and refuses to overwrite an existing file. If
`.env` already exists, configure it using `.env.example` and supply a unique
`SIMULATION_SECRET` of at least 24 characters.

The API runs Alembic migrations on startup. For an existing database created
before Alembic, follow the backup and baseline instructions in the README.

## Using the console

1. Open **Simulation**, select a scenario and shipment count, then choose
   **Start & generate**.
2. **Overview** shows agent coordinates, shipment locations, Redis GEO
   membership, status counts and recent outbox events. The map is a coordinate
   plot. Dashed lines show endpoints or the current target, not road routes.
3. **Shipments** opens a shipment's track history and attempt counts.
4. **AI investigations** shows exception recommendations. An admin can approve
   or reject an eligible dispatch retry. Approval rechecks the live shipment.
5. Use **Pause** to stop the simulator's pings and actions. Existing backend
   timers continue, so agents can become offline while paused.

Scenarios

- **Normal delivery** accepts offers, moves agents toward pickup and delivery,
  and submits the simulated SMS code.
- **Mixed failures** adds deterministic offer declines, pickup failures and
  delivery retries for a subset of shipments.
- **No available agents** takes idle simulated agents offline. Dispatch retries
  can put shipments on hold. Start the normal scenario with zero new shipments
  through the control API, or start it from the console with a small batch,
  to make agents available again. The exception agent can then recommend a retry.
- **Agent goes offline** pauses each assigned agent once for longer than
  `AGENT_OFFLINE_SECONDS`. The existing sweeper handles the interruption.

## How the pieces connect

The simulator seeds a dedicated client and synthetic agent accounts using
derived credentials. It calls the same login, ping, accept, pickup, transit,
delivery and return routes that a real agent uses. Pings update PostgreSQL and
the `agents:available` Redis GEO set. Busy agents are removed from that set.
The dispatcher claims agents, the outbox relay publishes Kafka events, and
Celery handles scheduled recovery and notifications.

For simulation shipments only, the notification worker places the OTP in a
short-lived internal Redis key for the simulator to submit. The key is never
exposed by the dashboard or API. Real shipment OTPs never use this path.
The simulator refuses to act on shipments belonging to other clients.

The exception agent consumes selected Kafka events, records investigations
and runs the LangGraph workflow through Celery. Its recommendations and
approval endpoints require an admin JWT. The optional model is disabled by
default and only summarizes the policy decision. See [the agent guide](exception-agent.md).

## Controls and configuration

The admin API provides `GET /admin/ops/overview`,
`GET /admin/ops/shipments/{id}` and
`POST /admin/simulation/control`. The control body accepts `action` values
`start`, `pause` or `batch`, a `scenario` and a `count` from 0 to 50.
Starting with count 0 changes the scenario without generating a batch. A batch
requires the simulator to be running.

`SIMULATION_AGENT_COUNT`, `SIMULATION_TICK_SECONDS` and
`SIMULATION_STEP_DEGREES` control the fleet and movement. The simulator is
enabled only when `APP_ENV` is development or test, `SIMULATION_ENABLED=true`
and a non-placeholder `SIMULATION_SECRET` is set. Keep Redis and PostgreSQL
private. The simulator is intended for an isolated development deployment.
Disable it and configure a real SMS provider in production.

The console reads up to 100 recent shipments and 200 agents per refresh.
It polls every five seconds. The map and counts reflect the latest database
snapshot, with Redis membership checked separately.

## Verify the stack

With the backend dependencies installed and Docker running, execute

```powershell
backend/venv/Scripts/python.exe scripts/verify_stack.py
```

The script creates a uniquely named disposable Compose project, exercises
normal delivery and an approved exception recovery, runs pytest against a
separate test database and Redis database 15, and removes that project.
Use `--tests-only` to run the integration suite without the delivery demo.
CI runs the full verification before deployment.
