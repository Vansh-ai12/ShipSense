import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ShipSense | Simulation Studio",
  description: "Synthetic delivery fleet, distributed system telemetry and LangGraph mission assistant.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
