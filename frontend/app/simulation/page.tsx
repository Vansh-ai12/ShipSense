import type { Metadata } from "next";
import { SimulationStudio } from "@/components/simulation-studio";
import "./studio.css";

export const metadata: Metadata = { title: "Simulation Studio | ShipSense" };
export default function SimulationPage() { return <SimulationStudio />; }
