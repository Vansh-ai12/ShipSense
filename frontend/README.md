# ShipSense Admin Console

Deploy this directory as the admin Vercel project. The simulation is a separate Next.js app in `simulation-frontend`.

Set `SHIPSENSE_API_URL` to the public HTTPS backend base URL and `SIMULATION_STUDIO_URL` to the deployed simulation frontend URL. Both are server environment variables. Redeploy after changing them.

For local development, copy `.env.example` to `.env.local`, run `npm ci`, then `npm run dev`. Open http://localhost:3000 and sign in with the backend admin email and password.

The console displays shipment state, tracking history and background AI investigations. Approve or reject eligible recommendations in AI investigations. The backend rechecks conditions before approving a dispatch retry.

Read [the full deployment and demonstration guide](../docs/simulation-demo.md).
