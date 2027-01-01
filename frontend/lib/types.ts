export type Point = [number, number];
export type Shipment = { id: string; status: string; pickup: Point; delivery: Point; hold_reason: string | null; updated_at: string };
export type Agent = { id: string; name: string; status: string; lat: number | null; lng: number | null; shipment_id: string | null; last_seen_at: string | null; in_redis_geo: boolean | null };
export type FleetEvent = { id: string; shipment_id: string; type: string; created_at: string; published: boolean; dead: boolean };
export type Simulation = { enabled: boolean; online: boolean; running?: boolean; scenario?: string; last_batch?: string; batch_status?: string };
export type Overview = { counts: Record<string, number>; outbox_pending: number; reviews_pending: number; redis_online: boolean; simulation: Simulation; shipments: Shipment[]; agents: Agent[]; events: FleetEvent[] };
export type Investigation = { id: string; shipment_id: string; status: string; action: string | null; reason: string | null; evidence: { facts?: string[]; workflow_steps?: { node: string; summary: string }[] } | null; created_at: string; attempts: number; event_type: string };
export type ShipmentDetail = { id: string; status: string; pickup_address: string; delivery_address: string; hold_reason: string | null; dispatch_attempts: number; pickup_attempts: number; delivery_attempts: number; tracks: { status: string; note: string | null; at: string }[]; assignments: { agent_id: string; status: string; offered_at: string }[] };
export type Scenario = "normal" | "mixed" | "no_agents" | "offline";
export const pretty = (s: string | null | undefined) => (s || "Unknown").replaceAll("_", " ").toLowerCase().replace(/\b\w/g, c => c.toUpperCase());
export const shortId = (s: string | null | undefined) => s ? s.slice(0, 8).toUpperCase() : "—";
export function time(s: string | null | undefined) {
  if (!s) return "—";
  const date = new Date(s);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
