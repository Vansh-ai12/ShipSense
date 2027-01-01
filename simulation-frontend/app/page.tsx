import { SimulationStudio } from "@/components/simulation-studio";
import "./studio.css";

export default function Home() {
  const adminUrl = process.env.ADMIN_CONSOLE_URL ||
    (process.env.NODE_ENV === "development" ? "http://localhost:3000" : "/admin-link");
  return <SimulationStudio adminUrl={adminUrl} />;
}
