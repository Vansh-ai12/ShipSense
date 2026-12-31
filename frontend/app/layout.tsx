import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ShipSense | Command Center",
  description: "ShipSense fleet operations, simulation and AI review command center.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
