"use client";

import { Activity, ArrowLeft, ArrowRight, Bot, Boxes, CircleAlert, Cpu, FlaskConical, GitBranch, Layers3, LocateFixed, MessageSquare, Pause, Play, Radio, Send, ShieldCheck, Sparkles, Truck, Workflow } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ApiError, message, request } from "@/lib/client";
import { SignIn } from "@/components/sign-in";
import { BrandMark } from "@/components/reactor";
import { CityMap, project } from "@/components/city-map";
import { DistributedTopology } from "@/components/distributed-topology";
import type { ChatMessage, ChatReply, StudioSnapshot, Trace } from "@/lib/studio-types";
import type { Scenario } from "@/lib/types";
import { pretty, shortId, time } from "@/lib/types";

const missions: { id: Scenario; label: string; icon: typeof Truck }[] = [
  { id: "normal", label: "Standard delivery", icon: Truck },
  { id: "mixed", label: "Mixed failures", icon: Layers3 },
  { id: "no_agents", label: "No nearby agents", icon: LocateFixed },
  { id: "offline", label: "Offline agent", icon: Radio },
];
const nodes: { id: Trace["agent"]; label: string; icon: typeof Bot; description: string }[] = [
  { id: "coordinator", label: "Coordinator", icon: Bot, description: "Routes the question" },
  { id: "fleet", label: "Fleet analyst", icon: LocateFixed, description: "Reads GEO telemetry" },
  { id: "shipments", label: "Shipment analyst", icon: Boxes, description: "Checks lifecycle state" },
  { id: "exceptions", label: "Risk analyst", icon: ShieldCheck, description: "Reviews exceptions" },
  { id: "reply", label: "Response", icon: MessageSquare, description: "Combines findings" },
];
const workerNames: Record<string, string> = {
  "outbox-relay": "Outbox relay", dispatcher: "Dispatcher", notifier: "Notifier",
  "exception-agent": "Exception agent", simulator: "Simulator", "celery-worker": "Celery worker", "celery-beat": "Celery beat",
};
const prompts = ["Where are the agents?", "Why are shipments on hold?", "Summarize this simulation"];

function WorkflowView({ trace, thinking }: { trace: Trace[]; thinking: boolean }) {
  return <section className="studio-panel workflow-panel">
    <div className="studio-panel-head"><div><div className="studio-kicker">03 / LangGraph execution</div><h2>Agent workflow</h2></div>
      <span className="studio-chip"><GitBranch size={13} /> {thinking ? "Executing" : trace.length ? "Last run" : "Awaiting chat"}</span></div>
    <div className="workflow-track">{nodes.map((n, i) => {
      const step = trace.find(t => t.agent === n.id);
      return <div className="workflow-node-wrap" key={n.id}>
        <div className={"workflow-node " + (step ? "node-visited" : "") + (thinking && trace.length === 0 && i === 0 ? "node-thinking" : "")}>
          <span className="node-icon"><n.icon size={18} /></span><strong>{n.label}</strong><small>{n.description}</small>
        </div>{i < nodes.length - 1 && <ArrowRight className="node-arrow" size={15} />}</div>;
    })}</div>
    <p className="studio-muted">The coordinator selects the specialists needed for each question. Highlighted nodes ran in the latest response.</p>
  </section>;
}

function ChatPanel({ messages, send, thinking, mode, clear, progress }: { messages: ChatMessage[]; send: (text: string) => void; thinking: boolean; mode: "local" | "llm"; clear: () => void; progress: Trace[] }) {
  const [input, setInput] = useState("");
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => { if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight; }, [messages, thinking]);
  function submit(text: string) {
    const value = text.trim();
    if (!value || thinking) return;
    send(value); setInput("");
  }
  return <section className="studio-panel chat-panel">
    <div className="chat-heading"><div className="chat-orb"><Bot size={23} /></div><div><div className="studio-kicker">Admin intelligence</div><h2>Mission assistant</h2></div>
      <button className="chat-clear" disabled={thinking || !messages.length} onClick={clear}>Clear</button></div>
    <div className="chat-scroll" ref={scroll} aria-live="polite">
      <div className="chat-welcome"><Sparkles size={17} /><strong>Coordinator online</strong><p>Ask about the simulated fleet. I’ll route your question to the relevant specialists and combine their findings.</p></div>
      {!messages.length && <div className="prompt-list">{prompts.map(p => <button key={p} onClick={() => submit(p)}>{p}<ArrowRight size={14} /></button>)}</div>}
      {messages.map(m => <div className={"chat-message " + m.role} key={m.id}>
        <span className="message-role">{m.role === "user" ? "You" : "Coordinator"}</span><p>{m.text}</p>
        {m.trace && <details className="trace-details"><summary>View agent handoff · {m.trace.length} steps</summary>
          <ol>{m.trace.map((t,i) => <li key={i}><b>{nodes.find(n => n.id === t.agent)?.label}</b><span>{t.summary}</span></li>)}</ol>
          <small>{m.mode === "llm" ? "Model-assisted response" : "Local policy response"}</small></details>}
      </div>)}
      {thinking && <div className="thinking"><span /><span /><span />{progress.length ? pretty(progress[progress.length - 1].agent) + " report received" : "Coordinator routing request"}</div>}
    </div>
    <form className="chat-form" onSubmit={e => {e.preventDefault(); submit(input);}}>
      <input value={input} onChange={e => setInput(e.target.value)} maxLength={1000} placeholder="Ask about the simulation…" aria-label="Ask the mission assistant" />
      <button disabled={thinking || !input.trim()} aria-label="Send question"><Send size={17} /></button>
    </form><div className="chat-disclaimer"><ShieldCheck size={12} /> {mode === "llm" ? "Model assistance enabled" : "Local analysis"} · Admin only</div>
  </section>;
}

export function SimulationStudio({ adminUrl = "/" }: { adminUrl?: string }) {
  const [auth, setAuth] = useState<"checking" | "in" | "out" | "unavailable">("checking");
  const [data, setData] = useState<StudioSnapshot | null>(null);
  const [trails, setTrails] = useState<Record<string, [number, number][]>>({});
  const trailRef = useRef<Record<string, [number, number][]>>({});
  const [mission, setMission] = useState<Scenario>("mixed");
  const [count, setCount] = useState(8);
  const [busy, setBusy] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [progress, setProgress] = useState<Trace[]>([]);
  const [notice, setNotice] = useState("");
  const [online, setOnline] = useState(false);
  const inFlight = useRef(false);
  const hasSnapshot = useRef(false);
  const chatAbort = useRef<AbortController | null>(null);
  const trace = [...messages].reverse().find(m => m.trace)?.trace || [];

  const load = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const result = await request<StudioSnapshot>("/api/backend/studio/snapshot");
      const next = { ...trailRef.current };
      result.agents.forEach(a => {
        if (a.location_source !== "ping" || a.lat == null || a.lng == null) return;
        const point = project(a.lat, a.lng), prior = next[a.id] || [];
        const last = prior[prior.length - 1];
        if (!last || last[0] !== point[0] || last[1] !== point[1]) next[a.id] = [...prior, point].slice(-16);
      });
      if (!hasSnapshot.current && missions.some(m => m.id === result.simulation.scenario)) {
        setMission(result.simulation.scenario as Scenario);
      }
      trailRef.current = next; setTrails(next); setData(result); hasSnapshot.current = true;
      setOnline(true); setAuth("in");
    } catch (err) {
      setOnline(false);
      if (err instanceof ApiError && err.status === 401) {
        chatAbort.current?.abort(); chatAbort.current = null;
        setThinking(false); setAuth("out"); setData(null); setMessages([]);
        trailRef.current = {}; setTrails({}); hasSnapshot.current = false;
      } else {
        setNotice(message(err));
        if (!hasSnapshot.current || err instanceof ApiError && err.status === 403) setAuth("unavailable");
      }
    } finally { inFlight.current = false; }
  }, []);

  useEffect(() => { const first = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(first); }, [load]);
  useEffect(() => () => { chatAbort.current?.abort(); }, []);
  useEffect(() => {
    if (auth !== "in") return;
    const interval = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(interval);
  }, [auth, load]);

  async function login(email: string, password: string) {
    await request("/api/session", { method: "POST", body: JSON.stringify({ email, password }) });
    const result = await request<StudioSnapshot>("/api/backend/studio/snapshot");
    if (missions.some(m => m.id === result.simulation.scenario)) setMission(result.simulation.scenario as Scenario);
    setData(result); hasSnapshot.current = true; setOnline(true); setAuth("in"); setNotice("");
  }
  async function control(action: "start" | "pause" | "batch") {
    setBusy(true); setNotice("");
    try {
      await request("/api/backend/simulation/control", { method: "POST",
        body: JSON.stringify({ action, scenario: mission, count: action === "batch" || action === "start" && !data?.simulation.running ? count : 0 }) });
      setNotice(action === "pause" ? "Simulation paused." : action === "start" ? "Mission activated. Agent pings will appear as the simulator runs." : "Shipment batch queued.");
      await load();
    } catch (err) { setNotice(message(err)); } finally { setBusy(false); }
  }
  async function send(text: string) {
    if (chatAbort.current) return;
    const previous = [...messages].reverse().find(m => m.role === "user")?.text || "";
    const id = Date.now().toString();
    setMessages(old => [...old, { id, role: "user", text }]); setThinking(true); setProgress([]);
    const controller = new AbortController();
    chatAbort.current = controller;
    try {
      const response = await fetch("/api/backend/studio/chat-stream", { method: "POST",
        headers: { "Content-Type": "application/json" }, signal: controller.signal,
        body: JSON.stringify({ question: text, previous_question: previous }) });
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new ApiError(response.status, error.message || error.detail || "Chat request failed.");
      }
      if (!response.body) throw new Error("The chat stream is unavailable.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "", completed = false;
      const consume = (line: string) => {
        if (!line.trim()) return;
        const event = JSON.parse(line) as { type: string; step?: Trace; message?: string } & Partial<ChatReply>;
        if (event.type === "step" && event.step) setProgress(old => [...old, event.step!]);
        if (event.type === "error") throw new Error(event.message || "The workflow failed.");
        if (event.type === "complete" && typeof event.answer === "string" && event.trace && event.mode) {
          completed = true;
          const result: ChatReply = { answer: event.answer, trace: event.trace, mode: event.mode };
          setMessages(old => [...old, { id: id + "-reply", role: "assistant" as const, text: result.answer, trace: result.trace, mode: result.mode }].slice(-40));
        }
      };
      try {
        while (true) {
          const chunk = await reader.read();
          if (chunk.done) break;
          buffer += decoder.decode(chunk.value, { stream: true });
          const lines = buffer.split("\n"); buffer = lines.pop() || "";
          lines.forEach(consume);
        }
        buffer += decoder.decode(); consume(buffer);
        if (!completed) throw new Error("The connection ended before the reply was complete.");
      } finally { reader.releaseLock(); }
    } catch (err) {
      if (!controller.signal.aborted) setMessages(old => [...old, { id: id + "-error", role: "assistant", text: "Request failed. " + message(err) }]);
    } finally { chatAbort.current = null; if (!controller.signal.aborted) setThinking(false); }
  }
  if (auth === "checking") return <div className="boot-screen"><BrandMark /> Connecting to simulation studio…</div>;
  if (auth === "out") return <><SignIn onLogin={login} />{notice && <div className="login-notice" role="alert">{notice}</div>}</>;
  if (auth === "unavailable") return <div className="studio-unavailable"><BrandMark /><h1>Studio unavailable</h1>
    <p>{notice}</p><p>Check that the connected demo backend has simulation enabled and the latest studio update.</p>
    <div className="control-actions"><button className="studio-primary" onClick={() => void load()}>Try again</button><Link href={adminUrl} className="studio-secondary">Admin console</Link></div></div>;
  if (!data) return null;
  const ready = data.simulation.online && online;
  const validCount = Number.isInteger(count) && count >= 1 && count <= 50;
  const total = Object.values(data.counts).reduce((a,b) => a+b,0);
  return <div className="studio-shell">
    <header className="studio-top"><Link className="studio-brand" href="/"><BrandMark /><span>ShipSense<small>Simulation studio</small></span></Link>
      <div className="studio-top-actions"><span className="studio-chip"><i className={"pulse-dot " + (!online ? "dim" : "")} />{online ? "API linked" : "Link interrupted"}</span>
        <Link href={adminUrl} className="studio-back"><ArrowLeft size={15} /> Admin console</Link></div></header>
    <main className="studio-main">
      <section className="studio-hero"><div className="studio-hero-grid" /><div className="studio-hero-copy">
        <div className="studio-kicker"><span className="tiny-line" /> Distributed operations / Lab 03</div>
        <h1>Simulation observatory<span>.</span></h1><p>Observe a synthetic delivery network, live worker signals and coordinated AI analysis.</p></div>
        <div className="studio-hero-symbol" aria-hidden="true"><div /><Workflow size={39} /></div>
      </section>
      {notice && <div className="notice studio-notice" role="status"><CircleAlert size={16} /><span>{notice}</span><button onClick={() => setNotice("")}>Dismiss</button></div>}
      <section className="mission-controls">
        <div className="control-title"><span className="control-icon"><FlaskConical size={20} /></span><div><strong>Mission controls</strong><small>{!ready ? "Simulator offline" : data.simulation.running ? "Running · " + pretty(data.simulation.scenario) : "Simulation paused"}</small></div></div>
        <label>Scenario<select value={mission} onChange={e => setMission(e.target.value as Scenario)}>{missions.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}</select></label>
        <label>Batch size<input type="number" min="1" max="50" value={count} onChange={e => setCount(Number(e.target.value))} /></label>
        <div className="control-actions"><button className="studio-primary" disabled={!ready || busy || !data.simulation.running && !validCount} onClick={() => void control("start")}><Play size={15} /> {data.simulation.running ? "Apply scenario" : "Launch mission"}</button>
          <button className="studio-secondary" disabled={!ready || !data.simulation.running || data.simulation.scenario !== mission || busy || !Number.isInteger(count) || count < 1 || count > 50} onClick={() => void control("batch")}><Boxes size={15} /> Generate</button>
          <button className="studio-secondary" disabled={!ready || !data.simulation.running || busy} onClick={() => void control("pause")}><Pause size={15} /> Pause</button></div>
      </section>
      <div className="studio-stats">
        <div><LocateFixed size={18} /><strong>{data.agents.length}</strong><span>Synthetic agents</span></div>
        <div><Boxes size={18} /><strong>{total}</strong><span>Simulated shipments</span></div>
        <div><Truck size={18} /><strong>{data.counts.delivered || 0}</strong><span>Deliveries completed</span></div>
        <div><Bot size={18} /><strong>{data.investigations.filter(j => j.status === "awaiting_approval").length}</strong><span>Recent reviews pending</span></div>
      </div>
      <div className="studio-grid"><div className="studio-primary-column">
        <CityMap data={data} trails={trails} />
        <section className="studio-panel worker-panel"><div className="studio-panel-head"><div><div className="studio-kicker">02 / Distributed runtime</div><h2>Background workers</h2></div>
          <span className="studio-chip"><Cpu size={13} /> {data.workers.filter(w => w.online).length}/{data.workers.length} pulsing</span></div>
          <div className="worker-grid">{data.workers.map(w => <div className="worker-card" key={w.name}>
            <i className={"worker-light " + (w.online === true ? "on" : "")} /><div><strong>{workerNames[w.name] || w.name}</strong>
              <small>{w.online === null ? "Redis unavailable" : w.online ? "Heartbeat " + time(w.last_seen_at) : "No heartbeat"}</small></div></div>)}</div>
          <p className="studio-muted">Heartbeats indicate a running process. Events below show observed activity.</p>
        </section>
        <section className="studio-panel"><div className="studio-panel-head"><div><div className="studio-kicker">AI exception agent</div><h2>Background investigations</h2></div>
          <span className="studio-chip"><Bot size={13} /> {data.investigations.length} recent</span></div>
          {data.investigations.length ? <div className="studio-investigations">{data.investigations.slice(0, 5).map(job =>
            <div key={job.id}><span className="event-marker violet"><Bot size={15} /></span><div>
              <strong>{shortId(job.shipment_id)} · {pretty(job.action || job.event_type)}</strong>
              <p>{job.reason || "Investigation pending."}</p>
              {job.evidence?.workflow_steps?.length ? <details className="trace-details"><summary>Background graph execution</summary>
                <ol>{job.evidence.workflow_steps.map((step,i) => <li key={i}><b>{pretty(step.node)}</b><span>{step.summary}</span></li>)}</ol></details> : null}
            </div><small>{pretty(job.status)}</small></div>)}</div> :
            <p className="studio-muted">No simulation exceptions have triggered an investigation yet. Try the mixed or no-nearby-agents scenario.</p>}
          <Link href={adminUrl.replace(/\/$/, "") + "/#investigations"} className="studio-review-link">Open admin review <ArrowRight size={14} /></Link>
        </section>
      </div><ChatPanel messages={messages} send={text => void send(text)} thinking={thinking} mode={data.chat_mode} clear={() => setMessages([])} progress={progress} /></div>
      <WorkflowView trace={thinking ? progress : trace} thinking={thinking} />
      <DistributedTopology data={data} />
      <section className="studio-panel"><div className="studio-panel-head"><div><div className="studio-kicker">04 / Event stream</div><h2>Simulation activity</h2></div><Activity className="accent-icon" size={20} /></div>
        {data.events.length ? <div className="studio-events">{data.events.slice(0, 10).map(e => <div key={e.id}>
          <span className="event-marker mint"><Activity size={14} /></span><strong>{pretty(e.type)}</strong><span className="mono">{shortId(e.shipment_id)}</span>
          <span>{e.dead ? "Dead letter" : e.published ? "Published" : "Pending"}</span><time>{time(e.created_at)}</time></div>)}</div> :
          <p className="studio-muted">Start the simulation and generate a batch to see lifecycle events.</p>}
      </section>
    </main>
  </div>;
}
