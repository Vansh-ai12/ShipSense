"use client";

import { useState } from "react";
import type { StudioAgent, StudioSnapshot } from "@/lib/studio-types";
import { pretty, shortId, time } from "@/lib/types";

type XY = [number, number];
const project = (lat: number, lng: number): XY => [(lng + 122.447) / .075 * 900, (37.807 - lat) / .058 * 480];
const shoreline: [number, number][] = [
  [37.812,-122.46],[37.807,-122.44],[37.805,-122.425],[37.807,-122.414],
  [37.804,-122.405],[37.799,-122.397],[37.792,-122.390],[37.785,-122.384],
  [37.777,-122.381],[37.766,-122.382],[37.753,-122.387],[37.74,-122.392],
  [37.73,-122.39],[37.73,-122.49],[37.77,-122.50],[37.812,-122.46],
];
const land = shoreline.map(([lat,lng]) => project(lat,lng).join(",")).join(" ");
const labels: [string, number, number][] = [
  ["NORTH BEACH",37.799,-122.414],["FINANCIAL DISTRICT",37.791,-122.399],
  ["SOMA",37.777,-122.405],["MISSION DISTRICT",37.762,-122.422],["SAN FRANCISCO BAY",37.792,-122.378],
  ["HAYES VALLEY",37.777,-122.437],["MARKET ST",37.781,-122.415],
];

export function CityMap({ data, trails }: { data: StudioSnapshot; trails: Record<string, XY[]> }) {
  const [selected, setSelected] = useState<string | null>(null);
  const agent = data.agents.find(a => a.id === selected);
  function pick(a: StudioAgent) { setSelected(a.id === selected ? null : a.id); }
  return <section className="studio-panel city-panel">
    <div className="studio-panel-head"><div><div className="studio-kicker">01 / Spatial network</div><h2>Live city simulation</h2></div>
      <span className="studio-chip"><i className={"pulse-dot " + (!data.simulation.running ? "dim" : "")} />{data.simulation.running ? "Tracking live" : "Paused"}</span></div>
    <div className="city-canvas"><svg viewBox="0 0 900 480" role="img" aria-label="Schematic San Francisco simulation map with live agent positions">
      <defs>
        <pattern id="waterGrid" width="25" height="25" patternUnits="userSpaceOnUse"><path d="M25 0H0V25" fill="none" stroke="#1c4054" strokeWidth="1" /></pattern>
        <clipPath id="landClip"><polygon points={land} /></clipPath>
        <radialGradient id="mapHalo"><stop stopColor="#43e6ff" stopOpacity=".22" /><stop offset="1" stopColor="#43e6ff" stopOpacity="0" /></radialGradient>
        <filter id="markerGlow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="4" /></filter>
      </defs>
      <rect width="900" height="480" fill="#081b2a" /><rect width="900" height="480" fill="url(#waterGrid)" />
      <polygon points={land} fill="#102a32" stroke="#356274" strokeWidth="2" />
      <g clipPath="url(#landClip)">
        <g transform="rotate(-18 450 240)" stroke="#2c5260" strokeWidth="1.2" opacity=".85">
          {Array.from({length: 70}, (_,i) => <path key={"v"+i} d={"M"+(i*19-200)+" -300V800"} />)}
          {Array.from({length: 55}, (_,i) => <path key={"h"+i} d={"M-300 "+(i*19-260)+"H1200"} />)}
        </g>
        <g fill="none" stroke="#456e78" strokeWidth="3" opacity=".8">
          <path d="M-20 434 242 331 410 219 645 91 760 5" /><path d="M80 -20 182 110 316 227 443 352 540 510" />
          <path d="M-20 290 195 221 394 147 630 49" /><path d="M310 -20 372 91 475 213 601 352 705 501" />
        </g>
        <path d="M135 440 362 291 522 186 707 65" stroke="#65a4af" strokeWidth="4" fill="none" opacity=".65" />
      </g>
      <g fontFamily="monospace" fontSize="10" letterSpacing="1.2" fill="#7195a2" opacity=".85">
        {labels.map(([label,lat,lng]) => {const [x,y] = project(lat,lng); return <text key={label} x={x} y={y} textAnchor="middle">{label}</text>;})}
      </g>
      {data.shipments.slice(0, 25).map(s => {
        const [x,y] = project(...s.pickup), [dx,dy] = project(...s.delivery);
        return <g key={s.id} opacity=".7"><path d={"M"+x+" "+y+"L"+dx+" "+dy} stroke="#819dff" strokeDasharray="5 6" fill="none" />
          <rect x={dx-4} y={dy-4} width="8" height="8" rx="2" fill="#a5aaff" /><circle cx={x} cy={y} r="4" fill="#83b4ff" /></g>;
      })}
      {data.agents.map(a => {
        if (a.lat == null || a.lng == null) return null;
        const [x,y] = project(a.lat,a.lng);
        const color = a.location_source === "planned" ? "#819bad" : a.status === "AVAILABLE" ? "#4df5ca" : a.status === "OFFLINE" ? "#819bad" : "#ffbd73";
        const trail = trails[a.id] || [];
        return <g key={a.id}>
          {trail.length > 1 && <polyline points={trail.map(p => p.join(",")).join(" ")} stroke={color} strokeWidth="2" fill="none" opacity=".65" />}
          <g className="city-marker" style={{transform:"translate("+x+"px,"+y+"px)"}} role="button" tabIndex={0}
            aria-label={a.name + " " + a.location_source} onClick={() => pick(a)} onKeyDown={e => {if(e.key === "Enter" || e.key === " ") {e.preventDefault(); pick(a);}}}>
            <circle r="21" fill="url(#mapHalo)" /><circle r="10" fill={color} opacity=".28" filter="url(#markerGlow)" />
            <circle r={selected === a.id ? 12 : 9} fill="#0c2934" stroke={color} strokeWidth="2" strokeDasharray={a.location_source === "planned" ? "3 3" : undefined} />
            <path d="m0-5 4 8-4-2-4 2Z" fill={color} />
            <title>{a.name} · {a.location_source === "planned" ? "Planned position" : pretty(a.status)}</title>
          </g>
        </g>;
      })}
      <g fill="#86b9cb" fontFamily="monospace" fontSize="10" letterSpacing="1.5"><text x="16" y="22">SF / GEO GRID</text><text x="837" y="22">N ↑</text></g>
    </svg></div>
    <div className="map-legend"><span><i className="legend-dot available" />Available</span><span><i className="legend-dot busy" />Assigned</span>
      <span><i className="legend-dot route" />Shipment</span><span><i className="legend-dot planned" />Planned / offline</span></div>
    {agent && <div className="map-selection"><strong>{agent.name}</strong><span>{pretty(agent.status)} · {agent.location_source === "planned" ? "Planned position" : "Last ping " + time(agent.last_seen_at)}</span>
      <span className="mono">{agent.lat?.toFixed(4)}, {agent.lng?.toFixed(4)} · {shortId(agent.shipment_id)}</span></div>}
    <div className="agent-roster" aria-label="Simulated delivery agents">{data.agents.map(a =>
      <button key={a.id} onClick={() => pick(a)} aria-pressed={selected === a.id} className={selected === a.id ? "selected" : ""}>
        <span className={"roster-light " + (a.status === "AVAILABLE" ? "available" : a.status === "OFFLINE" ? "offline" : "busy")} />
        <strong>{a.name.replace("Sim Agent ", "Agent ")}</strong><small>{a.location_source === "planned" ? "Planned" : pretty(a.status)}</small>
      </button>)}</div>
  </section>;
}
export { project };
