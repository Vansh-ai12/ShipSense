import { redirect } from "next/navigation";

export default function SimulationLink() {
  if (process.env.SIMULATION_STUDIO_URL) redirect(process.env.SIMULATION_STUDIO_URL);
  return <main style={{padding: 40}}>
    <h1>The simulation has its own frontend.</h1>
    <p>Set SIMULATION_STUDIO_URL on this admin deployment to link the simulation studio.</p>
    <p>For local development, open <a href="http://localhost:3001">localhost:3001</a>.</p>
  </main>;
}
