import type { Agent, FleetEvent, Investigation, Shipment, Simulation } from "@/lib/types";

export type StudioAgent = Agent & { location_source: "ping" | "planned" };
export type Worker = { name: string; online: boolean | null; last_seen_at: string | null };
export type StudioSnapshot = {
  simulation: Simulation; redis_online: boolean; agents: StudioAgent[]; shipments: Shipment[];
  events: FleetEvent[]; investigations: Investigation[]; workers: Worker[];
  counts: Record<string, number>;
  chat_mode: "local" | "llm";
  pipeline: { outbox_total: number; published: number; pending: number; dead: number;
    consumers: Record<string, number>; notifications: Record<string, number> };
};
export type Trace = { agent: "coordinator" | "fleet" | "shipments" | "exceptions" | "reply"; summary: string };
export type ChatReply = { answer: string; trace: Trace[]; mode: "local" | "llm" };
export type ChatMessage = { id: string; role: "user" | "assistant"; text: string; trace?: Trace[]; mode?: "local" | "llm" };
