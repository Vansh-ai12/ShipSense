# ShipSense Simulation Frontend

Deploy this directory as a second Vercel project, separate from the admin console in `frontend`. The studio opens at the root URL of this project.

Set `SHIPSENSE_API_URL` to the same public HTTPS backend used by the admin console. Set `ADMIN_CONSOLE_URL` to the deployed admin frontend URL. Redeploy after changing them.

For local development, copy `.env.example` to `.env.local`, run `npm ci`, then `npm run dev`. Open http://localhost:3001 and sign in with your backend admin credentials. Sessions are separate between the two domains.

The studio provides mission controls, synthetic agent positions and trails, Redis GEO telemetry, worker heartbeats, event counters, background investigation summaries and the LangGraph chat coordinator. Chat is read-only. Review recommendations in the admin console.

Local analysis is available without a model key. Model-assisted routing and replies require `STUDIO_CHAT_LLM_ENABLED=true` and `OPENAI_API_KEY` on the backend. The simulation requires an isolated development or test backend with simulation enabled.

Read [the deployment and demonstration guide](../docs/simulation-demo.md).
