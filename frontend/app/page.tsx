import { CommandCenter } from "@/components/command-center";

export default function Home() {
  return <CommandCenter simulationUrl={process.env.SIMULATION_STUDIO_URL || "/simulation"} />;
}
