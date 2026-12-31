"use client";

import { useMemo, useState } from "react";
import type { Agent, Overview, Point } from "@/lib/types";
import { pretty, time } from "@/lib/types";

function valid(p: Point) { return Number.isFinite(p[0]) && Number.isFinite(p[1]); }

export function FleetRadar({ data }: { data: Overview }) {
  const [selected, setSelected] = useState<string | null>(null);
  const agents = data.agents.filter(a => a.lat != null && a.lng != null && valid([a.lat, a.lng]));
  const model = useMemo(() => {
    const points: Point[] = [];
    data.agents.forEach(a => { if (a.lat != null && a.lng != null && valid([a.lat, a.lng])) points.push([a.lat, a.lng]); });
    data.shipments.slice(0, 50).forEach(s => { if (valid(s.pickup)) points.push(s.pickup); if (valid(s.delivery)) points.push(s.delivery); });
    if (!points.length) return null;
    const ys = points.map(p => p[0]), xs = points.map(p => p[1]);
    const lat = (Math.min(...ys) + Math.max(...ys)) / 2;
    const lng = (Math.min(...xs) + Math.max(...xs)) / 2;
    const cos = Math.max(.1, Math.cos(lat * Math.PI / 180));
    const scale = Math.min(530 / Math.max(.015, (Math.max(...xs) - Math.min(...xs)) * cos),
      245 / Math.max(.015, Math.max(...ys) - Math.min(...ys)));
    return { lat, lng, project: (p: Point): Point => [340 + (p[1] - lng) * cos * scale, 180 - (p[0] - lat) * scale] };
  }, [data]);
  const active = agents.find(a => a.id === selected);
  function choose(a: Agent) { setSelected(a.id === selected ? null : a.id); }
  return <section className="panel radar-panel">
    <div className="panel-heading"><div><div className="eyebrow">Spatial telemetry</div><h2>Fleet radar</h2></div>
      <span className="chip cyan"><i className="dot" />{data.redis_online ? "Redis GEO" : "GEO offline"}</span></div>
    <div className="radar-screen">
      <svg viewBox="0 0 680 360" className="radar-svg" role="img" aria-label="Fleet location coordinate radar">
        <defs>
          <pattern id="radarGrid" width="34" height="30" patternUnits="userSpaceOnUse"><path d="M34 0H0V30" fill="none" stroke="#1c4051" strokeWidth="1" /></pattern>
          <radialGradient id="radarLight"><stop stopColor="#0e7190" stopOpacity=".35" /><stop offset="1" stopColor="#071723" stopOpacity="0" /></radialGradient>
          <linearGradient id="sweep"><stop stopColor="#34e4ff" stopOpacity=".22" /><stop offset="1" stopColor="#34e4ff" stopOpacity="0" /></linearGradient>
        </defs>
        <rect width="680" height="360" fill="#071622" /><rect width="680" height="360" fill="url(#radarGrid)" />
        <ellipse cx="340" cy="180" rx="300" ry="175" fill="url(#radarLight)" />
        <g fill="none" stroke="#27718a" opacity=".55">
          {[48, 92, 138, 175].map(r => <circle key={r} cx="340" cy="180" r={r} strokeDasharray={r === 138 ? "3 5" : undefined} />)}
          <path d="M0 180H680M340 0V360M213 53l254 254M213 307 467 53" strokeDasharray="3 5" />
        </g>
        <g className="radar-sweep"><path d="M340 180 340 5 A175 175 0 0 1 493 95Z" fill="url(#sweep)" /><path d="M340 180V5" stroke="#35d7ff" opacity=".55" /></g>
        <g fill="#6b9aaa" fontSize="9" fontFamily="monospace" letterSpacing="1">
          <text x="15" y="22">NORTH / GEO</text><text x="565" y="22">SCAN 01</text>
          {model && <><text x="15" y="345">{model.lat.toFixed(4)} LAT</text><text x="540" y="345">{model.lng.toFixed(4)} LNG</text></>}
        </g>
        {model && data.shipments.slice(0, 50).map(s => {
          if (!valid(s.pickup) || !valid(s.delivery)) return null;
          const [x, y] = model.project(s.pickup), [dx, dy] = model.project(s.delivery);
          return <g key={s.id}><path d={"M" + x + " " + y + "L" + dx + " " + dy} stroke="#6197de" strokeOpacity=".4" strokeDasharray="4 5" />
            <rect x={dx - 3} y={dy - 3} width="6" height="6" rx="1" fill="#77aaff" /><circle cx={x} cy={y} r="3" fill="#77aaff" /></g>;
        })}
        {model && agents.map(a => {
          const [x, y] = model.project([a.lat!, a.lng!]);
          const color = a.status === "AVAILABLE" ? "#43e5be" : a.status === "OFFLINE" ? "#718393" : "#ffb761";
          return <g key={a.id} className="radar-point" tabIndex={0} role="button" aria-label={a.name + ", " + pretty(a.status)}
            onClick={() => choose(a)} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(a); } }}>
            <circle cx={x} cy={y} r="13" fill={color} opacity=".14" />
            <circle cx={x} cy={y} r={selected === a.id ? 8 : 5} fill={color} stroke="#d6ffff" strokeWidth="1.5" />
            <title>{a.name} · {pretty(a.status)}</title>
          </g>;
        })}
        {!model && <text x="340" y="215" textAnchor="middle" fill="#9bb8c7" fontSize="13">Awaiting location telemetry</text>}
      </svg>
    </div>
    <div className="radar-footer">
      {active ? <span><strong>{active.name}</strong> · {pretty(active.status)} · {time(active.last_seen_at)}</span> :
        <><span><i className="legend-dot available" />Available</span><span><i className="legend-dot busy" />On task</span><span><i className="legend-dot route" />Shipment</span></>}
      {active && <button className="text-button" onClick={() => setSelected(null)}>Clear</button>}
    </div>
  </section>;
}
