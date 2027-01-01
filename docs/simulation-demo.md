# Deploy and demonstrate ShipSense

There are two independent Next.js frontends. They connect to one FastAPI backend.

| Vercel project | Root Directory | Purpose |
| --- | --- | --- |
| ShipSense Admin | `frontend` | Shipment inspection and AI approvals |
| ShipSense Simulation | `simulation-frontend` | Synthetic fleet, scenarios, telemetry and chat |

**Deploy both frontends**

1. Keep the existing admin Vercel project with Root Directory set to `frontend`.
2. Import the same GitHub repository as a second Vercel project. Set its Root Directory to `simulation-frontend`. Use the Next.js preset and Node.js 22 for both projects. Each folder contains its own package manifest, lockfile and Vercel configuration.
3. Set `SHIPSENSE_API_URL` on both projects to the public HTTPS backend base URL. A Cloudflare tunnel URL works for a temporary demonstration. Do not append `/admin` or `/auth`.
4. On the admin project, set `SIMULATION_STUDIO_URL` to the deployed simulation project's root URL.
5. On the simulation project, set `ADMIN_CONSOLE_URL` to the deployed admin project's root URL.
6. Redeploy both projects after setting the URLs. Sign in separately on both domains with the same backend admin credentials. No tokens are passed in cross-domain links.

The backend, PostgreSQL, Redis, Kafka, simulator, Kafka consumers and Celery processes run separately from Vercel. Keep the local computer, Docker and Cloudflare tunnel running during a tunnel-based demo. Restarting a quick tunnel can change its URL, requiring a new `SHIPSENSE_API_URL` and redeployment of both frontends.

For local development, start the backend and seed an admin using the root README. Copy each frontend's `.env.example` to `.env.local`. Run `npm ci` and `npm run dev` in each folder. Admin uses port 3000 and simulation uses port 3001.

**Demonstrate successful delivery**

1. Open the simulation frontend and sign in. Confirm the simulator is online and the worker heartbeat indicators are present.
2. Choose Standard delivery and a batch size such as 4. If paused, press Launch mission. This starts the simulator and queues the initial batch. If already running, press Apply scenario, then Generate.
3. Watch agent markers move toward pickup and delivery points. Click an agent or its roster entry to inspect its coordinates and assignment. Trails show locations observed since the page opened.
4. Watch the event stream and distributed system counters. Available agents appear in Redis GEO. Busy agents are removed from the available set while their reported locations continue updating.
5. Open the admin console. Check Shipments and select Inspect for a shipment to read its status, route, tracking history and assignments. Completed deliveries appear as delivered.

**Demonstrate an exception and admin recovery**

1. In the simulation frontend, choose No nearby agents and press Apply scenario. Set the batch size to 1 and press Generate. If the simulator is paused, Launch mission performs both steps.
2. Wait for the new shipment to enter on hold after dispatch retries are exhausted. Its events and background investigation should appear in the studio.
3. Switch back to Standard delivery and press Apply scenario. Agents resume pings and become available. This does not create another batch while the simulator is already running.
4. Open the admin console's AI investigations view. When the held shipment has an eligible retry recommendation with status Awaiting approval, inspect the reason and evidence, then press Approve retry and confirm.
5. The backend rechecks shipment state, assignment and nearby availability, then queues dispatch. Observe the assignment and delivery progress in both frontends.
6. Reject leaves that recommendation unexecuted. If an investigation already completed as an escalation before agents returned, repeat with a new failure shipment and restore the fleet sooner. If approval reports changed conditions, inspect the current shipment before trying again.

Background investigations are queued by the Kafka exception consumer. Celery Beat schedules due investigations every 10 seconds. Waiting investigations are retried on their own schedule, up to the configured limit. Completed investigations and jobs awaiting approval stop being selected by that task.

**Use the chat coordinator**

Ask questions such as Where are the agents?, Why are shipments on hold?, or Summarize the ecosystem. The question passes through the simulation frontend's server proxy to `/admin/studio/chat-stream`. FastAPI runs the studio LangGraph workflow and streams completed stages and the answer back. Expand View agent handoff to inspect the executed stages. Chat reads simulation facts and cannot change shipments or approve actions.

The background exception graph runs in the Celery worker. Its path is load shipment, choose action and optionally explain decision. The studio graph runs on chat requests in FastAPI. Its path is coordinator, selected fleet/shipment/risk specialists and reply.

Chat uses deterministic local reports by default. To enable model-assisted routing and replies, set `STUDIO_CHAT_LLM_ENABLED=true` and `OPENAI_API_KEY` on the backend, then recreate the application containers. Model errors fall back to local reports. Do not place provider keys in either frontend's public environment variables.

The studio is disabled outside development and test environments. Use a dedicated demo backend with `SIMULATION_ENABLED=true` and a configured simulation secret. Both frontends require admin authentication, including the AI and simulation screens.
