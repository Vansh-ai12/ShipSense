"use client";

import { Activity, ArrowDownRight, ArrowRight, Bot, Boxes, Check, CircleAlert, Crosshair, FlaskConical, Layers3, LocateFixed, Pause, Play, Radio, RotateCw, ShieldCheck, SlidersHorizontal, Sparkles, Timer, Truck, X } from "lucide-react";
import { useState } from "react";
import { FleetRadar } from "@/components/fleet-radar";
import { Reactor } from "@/components/reactor";
import type { Investigation, Overview, Scenario, Shipment, ShipmentDetail } from "@/lib/types";
import { pretty, shortId, time } from "@/lib/types";

export function Status({ value }: { value: string }) {
  const v = value.toLowerCase();
  const tone = ["available", "delivered", "executed", "published", "running"].includes(v) ? "mint" :
    ["failed", "offline", "rejected", "cancelled", "dead"].includes(v) ? "red" :
    ["awaiting_approval", "on_hold", "delivery_failed", "assigned", "on_delivery", "return_initiated"].includes(v) ? "amber" : "blue";
  return <span className={"chip " + tone}><i className="dot" />{pretty(value)}</span>;
}

export function OverviewPage({ data, go, openShipment }: { data: Overview; go: (page: string) => void; openShipment: (id: string) => void }) {
  const total = Object.values(data.counts).reduce((a, b) => a + b, 0);
  const complete = ["delivered", "returned", "cancelled"];
  const active = Object.entries(data.counts).filter(([k]) => !complete.includes(k.toLowerCase())).reduce((a, [, v]) => a + v, 0);
  const available = data.agents.filter(a => a.status === "AVAILABLE").length;
  const metrics = [
    { label: "Active shipments", value: active, sub: total + " total recorded", icon: Boxes, color: "cyan" },
    { label: "Available agents", value: available, sub: data.agents.filter(a => a.in_redis_geo).length + " indexed in GEO", icon: LocateFixed, color: "mint" },
    { label: "Pending events", value: data.outbox_pending, sub: "Outbox awaiting publish", icon: Radio, color: "violet" },
    { label: "AI review queue", value: data.reviews_pending, sub: "Admin approval required", icon: ShieldCheck, color: "amber" },
  ];
  return <>
    <section className="mission-hero">
      <div className="hero-grid" />
      <div className="hero-copy"><div className="eyebrow hero-label"><span className="signal-bars"><i /><i /><i /></span> SHIPSENSE / OPERATIONS DIVISION</div>
        <h1>Fleet command center<span className="title-period">.</span></h1>
        <p>Live shipment intelligence, agent positions and dispatch activity in one operational view.</p>
        <button className="hero-link" onClick={() => go("simulation")}><FlaskConical size={16} /> Open simulation <ArrowRight size={16} /></button>
      </div>
      <div className="hero-art"><span className="art-coordinate">SYS / 01</span><Reactor /><span className="art-caption">DISPATCH CORE · ONLINE</span></div>
    </section>
    <section className="metrics" aria-label="Fleet metrics">{metrics.map(m => <article key={m.label} className={"metric " + m.color}>
      <div className="metric-top"><span className="metric-icon"><m.icon size={19} /></span><ArrowDownRight size={15} className="metric-corner" /></div>
      <div className="metric-value">{m.value.toLocaleString()}</div><div className="metric-label">{m.label}</div><div className="metric-sub">{m.sub}</div>
    </article>)}</section>
    <div className="overview-grid"><FleetRadar data={data} />
      <section className="panel event-panel"><div className="panel-heading"><div><div className="eyebrow">Event stream</div><h2>Recent activity</h2></div><Activity size={20} className="accent-icon" /></div>
        <div className="event-list">{data.events.length ? data.events.slice(0, 7).map(e => <div className="event-row" key={e.id}>
          <div className={"event-marker " + (e.dead ? "red" : e.published ? "mint" : "amber")}><Activity size={15} /></div>
          <div className="event-body"><strong>{pretty(e.type)}</strong><span>{shortId(e.shipment_id)} · {e.dead ? "Dead letter" : e.published ? "Published" : "Pending"}</span></div>
          <time>{time(e.created_at)}</time>
        </div>) : <Empty icon={<Radio size={22} />} text="No events recorded yet." />}</div>
      </section>
    </div>
    <section className="panel shipment-preview"><div className="panel-heading"><div><div className="eyebrow">Dispatch ledger</div><h2>Latest shipments</h2></div>
      <button className="subtle-button" onClick={() => go("shipments")}>View all <ArrowRight size={15} /></button></div>
      <ShipmentTable shipments={data.shipments.slice(0, 5)} open={openShipment} />
    </section>
  </>;
}

function Empty({ icon, text }: { icon: React.ReactNode; text: string }) {
  return <div className="empty-state">{icon}<span>{text}</span></div>;
}

function ShipmentTable({ shipments, open }: { shipments: Shipment[]; open: (id: string) => void }) {
  return shipments.length ? <div className="table-wrap"><table><thead><tr><th>Shipment ID</th><th>Status</th><th>Last updated</th><th><span className="sr-only">Action</span></th></tr></thead>
    <tbody>{shipments.map(s => <tr key={s.id}><td className="mono">{shortId(s.id)}</td><td><Status value={s.status} /></td><td className="muted">{time(s.updated_at)}</td>
      <td><button className="text-button" onClick={() => open(s.id)}>Inspect <ArrowRight size={14} /></button></td></tr>)}</tbody></table></div> :
    <Empty icon={<Boxes size={24} />} text="No shipments have been recorded." />;
}

export function ShipmentsPage({ data, open, detail, close, loading }: { data: Overview; open: (id: string) => void; detail: ShipmentDetail | null; close: () => void; loading: boolean }) {
  const [filter, setFilter] = useState("");
  const rows = data.shipments.filter(s => (s.id + " " + s.status).toLowerCase().includes(filter.toLowerCase()));
  return <><PageIntro eyebrow="Dispatch ledger" title="Shipments" text="Inspect shipment state, assignment history and tracking updates." />
    {detail && <section className="panel detail-panel"><div className="panel-heading"><div><div className="eyebrow">Shipment dossier</div><h2>{shortId(detail.id)}</h2></div>
      <button className="icon-button" aria-label="Close shipment details" onClick={close}><X size={18} /></button></div>
      <Status value={detail.status} /><div className="detail-route"><div><span>Pickup</span><strong>{detail.pickup_address}</strong></div><ArrowRight size={18} /><div><span>Delivery</span><strong>{detail.delivery_address}</strong></div></div>
      {detail.hold_reason && <p className="notice amber"><CircleAlert size={16} /> {pretty(detail.hold_reason)}</p>}
      <div className="detail-stats"><span>Dispatch <b>{detail.dispatch_attempts}</b></span><span>Pickup failures <b>{detail.pickup_attempts}</b></span><span>Delivery failures <b>{detail.delivery_attempts}</b></span></div>
      <h3>Tracking history</h3><div className="timeline">{detail.tracks.map((t, i) => <div key={i}><i /><span><b>{pretty(t.status)}</b>{t.note && " · " + t.note}</span><time>{time(t.at)}</time></div>)}</div>
      <h3>Assignments</h3>{detail.assignments.length ? detail.assignments.map((a, i) => <p className="muted" key={i}>{shortId(a.agent_id)} · {pretty(a.status)} · {time(a.offered_at)}</p>) : <p className="muted">No assignments recorded.</p>}
    </section>}
    {loading && <p className="muted">Loading shipment…</p>}
    <section className="panel"><div className="panel-heading"><div><div className="eyebrow">Recent records</div><h2>Shipment inventory</h2></div>
      <input className="filter-input" placeholder="Filter ID or status" value={filter} onChange={e => setFilter(e.target.value)} aria-label="Filter shipments" /></div>
      <ShipmentTable shipments={rows} open={open} /></section></>;
}

export function PageIntro({ eyebrow, title, text }: { eyebrow: string; title: string; text: string }) {
  return <div className="page-intro"><div className="eyebrow"><span className="tiny-line" />{eyebrow}</div><h1>{title}<span className="title-period">.</span></h1><p>{text}</p></div>;
}

const scenarios: { id: Scenario; title: string; text: string; icon: typeof Activity }[] = [
  { id: "normal", title: "Standard run", text: "Exercise the normal delivery lifecycle.", icon: Truck },
  { id: "mixed", title: "Mixed conditions", text: "Generate a mix of success and failure cases.", icon: Layers3 },
  { id: "no_agents", title: "No nearby agents", text: "Test dispatch holds and AI investigation.", icon: Crosshair },
  { id: "offline", title: "Offline fleet", text: "Exercise unavailable agent behavior.", icon: Radio },
];

export function SimulationPage({ data, send, busy }: { data: Overview; send: (action: "start" | "pause" | "batch", scenario: Scenario, count: number) => void; busy: boolean }) {
  const sim = data.simulation;
  const [scenario, setScenario] = useState<Scenario>("mixed");
  const [count, setCount] = useState(10);
  const ready = sim.enabled && sim.online;
  return <><section className="simulation-hero">
    <div className="simulation-copy"><div className="eyebrow"><span className="tiny-line" />Simulation laboratory / 03</div>
      <h1>Fleet simulator<span className="title-period">.</span></h1>
      <p>Run controlled shipment scenarios against the connected development fleet.</p></div>
    <div className="simulation-art" aria-hidden="true"><svg viewBox="0 0 340 150" preserveAspectRatio="xMidYMid meet">
      <defs><pattern id="simGrid" width="20" height="20" patternUnits="userSpaceOnUse"><path d="M20 0H0V20" fill="none" stroke="#376175" strokeWidth=".8" /></pattern>
        <linearGradient id="simWave" x1="0" x2="0" y1="0" y2="1"><stop stopColor="#4fe1ff" stopOpacity=".35" /><stop offset="1" stopColor="#4fe1ff" stopOpacity="0" /></linearGradient></defs>
      <rect width="340" height="150" fill="url(#simGrid)" />
      <path d="M0 100H42l12-12 13 5 19-43 18 62 20-35 17 15 18-42 18 60 19-27 19 13 17-38 18 41 21-13 17 8h42v56H0Z" fill="url(#simWave)" />
      <path d="M0 100H42l12-12 13 5 19-43 18 62 20-35 17 15 18-42 18 60 19-27 19 13 17-38 18 41 21-13 17 8h42" fill="none" stroke="#66e4ff" strokeWidth="2" />
      <g fill="#a1f1ff"><circle cx="86" cy="50" r="3" /><circle cx="155" cy="50" r="3" /><circle cx="227" cy="58" r="3" /></g>
      <text x="12" y="19" fill="#79a9bb" fontSize="9" fontFamily="monospace" letterSpacing="1">SIM / SIGNAL</text>
    </svg></div>
  </section>
    <div className="sim-banner"><div className="metric-icon"><FlaskConical size={22} /></div><div><strong>Simulation engine</strong>
      <p>{!sim.enabled ? "Disabled on this backend. Use an isolated development environment." : !sim.online ? "Simulator worker is offline." : sim.running ? "Agent pings are running." : "Worker is ready. Start a simulation to generate activity."}</p></div>
      <span className={"chip " + (ready && sim.running ? "mint" : "amber")}><i className="dot" />{!sim.enabled ? "Disabled" : !sim.online ? "Offline" : sim.running ? "Running" : "Paused"}</span></div>
    <section className="panel"><div className="panel-heading"><div><div className="eyebrow">Scenario configuration</div><h2>Choose a mission</h2></div><SlidersHorizontal className="accent-icon" size={20} /></div>
      <div className="scenario-grid">{scenarios.map(s => <button key={s.id} className={"scenario " + (scenario === s.id ? "selected" : "")} onClick={() => setScenario(s.id)} aria-pressed={scenario === s.id}>
        <s.icon size={21} /><strong>{s.title}</strong><span>{s.text}</span>{scenario === s.id && <Check className="selected-check" size={15} />}</button>)}</div>
      <div className="control-row"><label>Shipments per batch<input type="number" min="1" max="50" value={count} onChange={e => setCount(Number(e.target.value))} /></label>
        <div className="action-group"><button className="primary-button" disabled={!ready || busy} onClick={() => send("start", scenario, 0)}><Play size={16} /> {sim.running ? "Apply scenario" : "Start"}</button>
          <button className="subtle-button" disabled={!ready || !sim.running || sim.scenario !== scenario || busy || !Number.isInteger(count) || count < 1 || count > 50} onClick={() => send("batch", scenario, count)}><RotateCw size={16} /> Generate batch</button>
          <button className="subtle-button" disabled={!ready || !sim.running || busy} onClick={() => send("pause", scenario, 0)}><Pause size={16} /> Pause</button></div></div>
      <div className="batch-info"><Timer size={16} />{sim.running ? "Active scenario " + pretty(sim.scenario) + " · " : ""}{sim.last_batch ? "Latest batch " + shortId(sim.last_batch) + " · " + pretty(sim.batch_status) : "No batch has been queued yet."}</div>
    </section>
    <FleetRadar data={data} />
    <section className="panel"><div className="panel-heading"><div><div className="eyebrow">Agent telemetry</div><h2>Fleet locations</h2></div>
      <span className={"chip " + (data.redis_online ? "mint" : "amber")}><i className="dot" />{data.redis_online ? "Redis connected" : "Redis offline"}</span></div>
      {data.agents.length ? <div className="table-wrap"><table><thead><tr><th>Agent</th><th>Status</th><th>Coordinates</th><th>Redis GEO</th><th>Last ping</th></tr></thead>
        <tbody>{data.agents.map(a => <tr key={a.id}><td>{a.name}</td><td><Status value={a.status} /></td>
          <td className="mono muted">{a.lat != null && a.lng != null ? a.lat.toFixed(4) + ", " + a.lng.toFixed(4) : "—"}</td>
          <td className="muted">{a.in_redis_geo == null ? "Unavailable" : a.in_redis_geo ? "Indexed" : "Not indexed"}</td>
          <td className="muted">{time(a.last_seen_at)}</td></tr>)}</tbody></table></div> :
        <Empty icon={<LocateFixed size={24} />} text="No agent locations have been reported." />}
    </section>
  </>;
}

export function InvestigationsPage({ jobs, review, busy }: { jobs: Investigation[]; review: (id: string, action: "approve" | "reject") => void; busy: boolean }) {
  const [pendingOnly, setPendingOnly] = useState(false);
  const visible = pendingOnly ? jobs.filter(j => j.status === "awaiting_approval") : jobs;
  return <><PageIntro eyebrow="Admin intelligence" title="AI investigations" text="Review LangGraph recommendations and authorize dispatch actions." />
    <section className="panel"><div className="panel-heading"><div><div className="eyebrow">Human approval</div><h2>Investigation queue</h2></div>
      <button className="subtle-button" onClick={() => setPendingOnly(!pendingOnly)}>{pendingOnly ? "Show all" : "Pending only"}</button></div>
      <div className="review-list">{visible.length ? visible.map(j => <article className="review-card" key={j.id}>
        <div className="review-head"><span className="review-icon"><Bot size={21} /></span><div><div className="eyebrow">Shipment {shortId(j.shipment_id)}</div><h3>{pretty(j.action || j.event_type)}</h3></div><Status value={j.status} /></div>
        <p>{j.reason || "Analysis in progress."}</p>{j.evidence?.facts?.length ? <ul>{j.evidence.facts.map((f, i) => <li key={i}>{f}</li>)}</ul> : null}
        <div className="review-foot"><span className="muted">{time(j.created_at)} · {j.attempts} attempts</span>
          {j.status === "awaiting_approval" && <div className="action-group"><button className="primary-button" disabled={busy} onClick={() => review(j.id, "approve")}><Check size={15} /> Approve retry</button>
            <button className="subtle-button" disabled={busy} onClick={() => review(j.id, "reject")}><X size={15} /> Reject</button></div>}</div>
      </article>) : <Empty icon={<Sparkles size={24} />} text="No investigations in this view." />}</div>
    </section></>;
}
