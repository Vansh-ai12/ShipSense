"use client";

import { Activity, Bot, Boxes, ChevronRight, CircleHelp, Command, FlaskConical, LayoutDashboard, LogOut, Menu, RefreshCw, ShieldCheck, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { BrandMark } from "@/components/reactor";
import { InvestigationsPage, OverviewPage, ShipmentsPage } from "@/components/pages";
import type { Investigation, Overview, ShipmentDetail } from "@/lib/types";
import { time } from "@/lib/types";
import { ApiError, message, request } from "@/lib/client";
import { SignIn } from "@/components/sign-in";

type Page = "overview" | "shipments" | "simulation" | "investigations";
const nav: { id: Page; label: string; icon: typeof Activity; code: string }[] = [
  { id: "overview", label: "Command center", icon: LayoutDashboard, code: "01" },
  { id: "shipments", label: "Shipments", icon: Boxes, code: "02" },
  { id: "simulation", label: "Fleet simulator", icon: FlaskConical, code: "03" },
  { id: "investigations", label: "AI investigations", icon: Bot, code: "04" },
];
function currentPage(): Page {
  const value = window.location.hash.slice(1);
  return nav.some(n => n.id === value) ? value as Page : "overview";
}
export function CommandCenter({ simulationUrl = "/simulation" }: { simulationUrl?: string }) {
  const router = useRouter();
  const [auth, setAuth] = useState<"checking" | "signed-in" | "signed-out">("checking");
  const [page, setPage] = useState<Page>("overview");
  const [data, setData] = useState<Overview | null>(null);
  const [jobs, setJobs] = useState<Investigation[]>([]);
  const [detail, setDetail] = useState<ShipmentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [connected, setConnected] = useState(false);
  const [updated, setUpdated] = useState<Date | null>(null);
  const [menu, setMenu] = useState(false);
  const inFlight = useRef(false);
  const detailRequest = useRef(0);
  const alive = useRef(true);

  const reset = useCallback(() => {
    setAuth("signed-out"); setData(null); setJobs([]); setDetail(null); setConnected(false);
    setUpdated(null); setNotice(""); setPage("overview"); setMenu(false); detailRequest.current++;
    window.history.replaceState(null, "", window.location.pathname);
  }, []);

  useEffect(() => {
    alive.current = true;
    request<Overview>("/api/backend/ops/overview").then(result => {
      if (alive.current) { setData(result); setConnected(true); setUpdated(new Date()); setAuth("signed-in"); }
    }).catch(err => {
      if (alive.current) { setAuth("signed-out"); if (!(err instanceof ApiError && err.status === 401)) setNotice(message(err)); }
    });
    return () => { alive.current = false; };
  }, []);

  useEffect(() => {
    const handle = () => { const next = currentPage(); if (next === "simulation") { router.push(simulationUrl); return; } setPage(next); setMenu(false); };
    handle(); window.addEventListener("hashchange", handle);
    return () => window.removeEventListener("hashchange", handle);
  }, [router, simulationUrl]);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const result = await request<Overview>("/api/backend/ops/overview");
      setData(result); setConnected(true); setUpdated(new Date());
      if (page === "investigations") setJobs(await request<Investigation[]>("/api/backend/agent-investigations"));
    } catch (err) {
      setConnected(false);
      if (err instanceof ApiError && err.status === 401) reset();
      else setNotice(message(err));
    } finally { inFlight.current = false; }
  }, [page, reset]);

  useEffect(() => {
    if (auth !== "signed-in") return;
    const first = window.setTimeout(() => void refresh(), 0);
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { window.clearTimeout(first); window.clearInterval(timer); };
  }, [auth, refresh]);

  function go(next: string) {
    if (!nav.some(n => n.id === next)) return;
    if (next === "simulation") { router.push(simulationUrl); return; }
    setPage(next as Page); setMenu(false); setNotice("");
    if (window.location.hash !== "#" + next) window.history.pushState(null, "", "#" + next);
  }
  async function login(email: string, password: string) {
    await request("/api/session", { method: "POST", body: JSON.stringify({ email, password }) });
    const result = await request<Overview>("/api/backend/ops/overview");
    setData(result); setConnected(true); setUpdated(new Date()); setNotice(""); setAuth("signed-in");
  }
  async function logout() {
    try { await request("/api/session", { method: "DELETE" }); reset(); }
    catch (err) { setNotice(message(err)); }
  }
  async function openShipment(id: string) {
    go("shipments"); setDetail(null); setDetailLoading(true);
    const sequence = ++detailRequest.current;
    try {
      const result = await request<ShipmentDetail>("/api/backend/ops/shipments/" + id);
      if (sequence === detailRequest.current) setDetail(result);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) reset();
      else setNotice(message(err));
    } finally { if (sequence === detailRequest.current) setDetailLoading(false); }
  }
  async function review(id: string, action: "approve" | "reject") {
    if (!window.confirm(action === "approve" ? "Recheck conditions and queue this dispatch retry?" : "Reject this recommendation?")) return;
    setBusy(true); setNotice("");
    try {
      await request("/api/backend/agent-investigations/" + id + "/" + action, { method: "POST" });
      setNotice("Review saved."); await refresh();
    } catch (err) { if (err instanceof ApiError && err.status === 401) reset(); else setNotice(message(err)); }
    finally { setBusy(false); }
  }

  if (auth === "checking") return <div className="boot-screen"><BrandMark /> Connecting to command center…</div>;
  if (auth === "signed-out") return <><SignIn onLogin={login} />{notice && <div className="login-notice" role="alert">{notice}</div>}</>;
  const title = nav.find(n => n.id === page)?.label;
  return <div className="app-shell">
    <aside className={"sidebar " + (menu ? "sidebar-open" : "")}>
      <div className="side-brand"><BrandMark /><div><strong>ShipSense</strong><small>OPERATIONS</small></div>
        <button className="mobile-close icon-button" aria-label="Close navigation" onClick={() => setMenu(false)}><X size={19} /></button></div>
      <div className="side-label">Workspace</div>
      <nav aria-label="Operations navigation">{nav.map(n => <a key={n.id} href={n.id === "simulation" ? simulationUrl : "#" + n.id} className={page === n.id ? "nav-active" : ""} aria-current={page === n.id ? "page" : undefined} onClick={e => { if (n.id !== "simulation") { e.preventDefault(); go(n.id); } }}>
        <n.icon size={19} /><span>{n.label}</span>{n.id === "investigations" && !!data?.reviews_pending ? <b className="nav-count">{data.reviews_pending}</b> : <small>{n.code}</small>}
      </a>)}</nav>
      <div className="side-bottom"><div className="side-label">System status</div>
        <div className="system-card"><div><i className={"dot " + (connected && data?.redis_online ? "online" : "offline")} /><strong>{connected ? "API connected" : "Link interrupted"}</strong></div>
          <span>{data?.redis_online ? "Redis GEO online" : "Redis GEO unavailable"}</span></div>
        <div className="side-foot"><Command size={14} /> Command interface</div>
      </div>
    </aside>
    {menu && <button className="menu-overlay" aria-label="Close navigation" onClick={() => setMenu(false)} />}
    <div className="workspace">
      <header className="topbar"><div className="breadcrumb"><button className="menu-toggle icon-button" aria-label="Open navigation" onClick={() => setMenu(true)}><Menu size={19} /></button>
        <span>Operations</span><ChevronRight size={15} /><strong>{title}</strong></div>
        <div className="top-actions"><span className={"live-indicator " + (!connected ? "is-offline" : "")}><i className="dot" />{connected ? "Live link" : "Link offline"}</span>
          <button className="icon-button refresh-button" aria-label="Refresh operations" onClick={() => void refresh()}><RefreshCw size={16} /></button>
          <button className="logout-button" aria-label="Sign out of admin console" title="Sign out" onClick={() => void logout()}><ShieldCheck size={16} /><span>Admin</span><LogOut size={15} /></button></div></header>
      <main className="content">
        {notice && <div className="notice" role="status"><CircleHelp size={17} /><span>{notice}</span><button aria-label="Dismiss message" onClick={() => setNotice("")}><X size={16} /></button></div>}
        {data && page === "overview" && <OverviewPage data={data} go={go} openShipment={id => void openShipment(id)} />}
        {data && page === "shipments" && <ShipmentsPage data={data} open={id => void openShipment(id)} detail={detail} loading={detailLoading} close={() => { setDetail(null); detailRequest.current++; setDetailLoading(false); }} />}
        {data && page === "investigations" && <InvestigationsPage jobs={jobs} review={(id, a) => void review(id, a)} busy={busy} />}
        <footer className="content-footer"><span>SHIPSENSE / COMMAND CENTER</span><span>{updated ? "Last sync " + time(updated.toISOString()) : "Awaiting sync"}</span></footer>
      </main>
    </div>
  </div>;
}
