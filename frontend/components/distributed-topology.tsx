import { ArrowRight, Boxes, Database, GitBranch, Network, Radio, Server, ShieldCheck } from "lucide-react";
import type { StudioSnapshot } from "@/lib/studio-types";

export function DistributedTopology({ data }: { data: StudioSnapshot }) {
  const p = data.pipeline;
  const seen = (name: string) => data.workers.find(w => w.name === name)?.online === true;
  const delivered = data.counts.delivered || 0;
  return <section className="studio-panel topology-panel">
    <div className="studio-panel-head"><div><div className="studio-kicker">Distributed ecosystem</div><h2>From request to delivery</h2></div>
      <span className="studio-chip"><Network size={13} /> Live counters</span></div>
    <div className="topology-flow">
      <div className="system-node"><Server size={22} /><strong>FastAPI</strong><span>{Object.values(data.counts).reduce((a,b) => a+b,0)} shipments</span><small>Authenticated requests</small></div>
      <ArrowRight className="system-arrow" size={18} />
      <div className="system-node"><Database size={22} /><strong>PostgreSQL</strong><span>{p.pending} pending events</span><small>Transactional outbox</small></div>
      <ArrowRight className={"system-arrow " + (seen("outbox-relay") ? "flowing" : "")} size={18} />
      <div className="system-node"><Radio size={22} /><strong>Kafka</strong><span>{p.published} published</span><small>shipment-events</small></div>
      <ArrowRight className={"system-arrow " + (seen("dispatcher") ? "flowing" : "")} size={18} />
      <div className="system-node"><GitBranch size={22} /><strong>Consumers</strong><span>{Object.values(p.consumers).reduce((a,b) => a+b,0)} processed</span><small>Deduplicated by group</small></div>
      <ArrowRight className={"system-arrow " + (data.simulation.running ? "flowing" : "")} size={18} />
      <div className="system-node"><Boxes size={22} /><strong>Delivery</strong><span>{delivered} delivered</span><small>Synthetic fleet</small></div>
    </div>
    <div className="topology-details">
      <div><span className={"connection-dot " + (data.redis_online ? "connected" : "")} /><strong>Redis GEO</strong><span>{data.agents.filter(a => a.in_redis_geo).length} indexed agents</span></div>
      <div><ShieldCheck size={15} /><strong>Exception agent</strong><span>{p.consumers["exception-agent"] || 0} events processed</span></div>
      <div><Radio size={15} /><strong>Notifications</strong><span>{Object.entries(p.notifications).map(([status,n]) => n + " " + status).join(" · ") || "Awaiting events"}</span></div>
    </div>
    <p className="studio-muted">Counters cover simulated shipments. Arrows show the service path, and process activity comes from worker heartbeats.</p>
  </section>;
}
