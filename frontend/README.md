# ShipSense Command Center

A Next.js admin console for the ShipSense FastAPI backend. The command center shows live shipment and Redis GEO telemetry, event activity and shipment history. The fleet simulator controls the development simulator, and AI investigation decisions require an admin session.

## Simulation studio

Open `/simulation` from the Fleet simulator navigation. The studio shows the
schematic San Francisco map, synthetic agent pings and trails, worker process
heartbeats, recent lifecycle events and background investigations. Launch a
mission to activate a scenario and queue the initial batch. Generate adds
another batch while the simulation runs. Planned positions are
marked separately until agents report real simulated pings.

The admin-only mission assistant runs a read-only LangGraph workflow. The
coordinator routes questions to fleet, shipment and exception specialists,
then combines their reports. Completed stages stream to the workflow view.
Expand the handoff in a reply to inspect the nodes that ran. Background
investigations also record their graph steps. The default uses local
deterministic routing and reports.
To opt into model-assisted routing and replies, set `STUDIO_CHAT_LLM_ENABLED=true`
and `OPENAI_API_KEY` on the backend. Optional `STUDIO_CHAT_MODEL` selects
the model. Questions and aggregate reports are sent to the model provider
when enabled. Model failures fall back to local reports.

The studio requires the updated backend and worker images. It is disabled
when the backend simulation feature is disabled. See the isolated demo
environment guidance below.

## Run locally

Start the backend stack from the repository root with Docker Compose and seed an admin as described in the root README. Then run the following from this directory.

```powershell
Copy-Item .env.example .env.local
npm ci
npm run dev
```

Open http://localhost:3000. The server reads `SHIPSENSE_API_URL` from `.env.local`, which defaults to http://localhost:8000 in development. Sign in with the backend admin account. The Next.js server exchanges credentials with FastAPI and stores the access token in an HTTP-only, same-site cookie. Browser requests go through a restricted server-side proxy. Tokens are never exposed to client JavaScript.

## Deploy to Vercel

1. Push the repository to GitHub, including `frontend/package-lock.json`.
2. In Vercel, import the ShipSense GitHub repository as a new project. Set **Root Directory** to `frontend`. Choose the Next.js framework preset and Node.js 22. Install and build commands are supplied in `vercel.json`.
3. Add the server-side environment variable `SHIPSENSE_API_URL` with the public HTTPS base URL of the FastAPI service, for example `https://api.example.com`. Do not include `/admin` or `/auth`. Set the appropriate URL for each Production and Preview environment, then deploy.
4. Connect the Git repository in project settings if it is not already connected. Vercel builds pushes to the production branch and creates preview deployments for other branches. The GitHub Actions workflow also runs frontend lint, type checking and a production build. Configure Vercel Deployment Checks with the GitHub frontend check if production promotion must wait for CI.

The frontend is the only directory deployed to Vercel. The API, PostgreSQL, Redis, Kafka and workers still run on the backend host using Docker Compose or equivalent infrastructure. Vercel cannot reach `localhost`, a private Docker hostname, or an unexposed development API. Use HTTPS and keep backend secrets on the backend host. No `NEXT_PUBLIC_` variables or browser CORS configuration are needed for this proxy.

## Simulation and production

The simulator is deliberately disabled by the backend outside development and test environments. For a hosted simulation, provision a separate isolated demo backend with its own database, Redis, Kafka and workers. Set `APP_ENV=development` or `test`, `SIMULATION_ENABLED=true`, and a unique random `SIMULATION_SECRET` of at least 24 characters that does not start with `replace-`. Run the Compose simulator service and seed an admin on that backend. Point a separate Vercel project or Preview environment at its HTTPS URL. Keep the production backend in production mode with simulation disabled.

In the studio, choose a scenario and press Launch mission or Apply scenario.
Generate queues more shipments and Pause stops simulated agent activity.
The active scenario must match the selected scenario before generating a
batch. AI approvals recheck backend conditions before dispatching.

## Checks

```powershell
npm run lint
npm run typecheck
npm run build
```
