"use client";

import { useState } from "react";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { BrandMark, Reactor } from "@/components/reactor";
import { message } from "@/lib/client";

export function SignIn({ onLogin }: { onLogin: (email: string, password: string) => Promise<void> }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return <main className="login-screen">
    <div className="login-brand"><BrandMark /><span>ShipSense</span><small>SIMULATION LAB</small></div>
    <div className="login-layout">
      <section className="login-art"><div className="eyebrow"><span className="tiny-line" />Dispatch intelligence</div>
        <h1>Explore the<br />delivery ecosystem<span className="title-period">.</span></h1>
        <p>Secure access to fleet telemetry, simulation controls and AI-assisted operations.</p>
        <Reactor /><span className="login-art-label">SHIP / SENSE &nbsp; · &nbsp; CORE 01</span>
      </section>
      <section className="login-card"><div className="login-lock"><ShieldCheck size={24} /></div>
        <div className="eyebrow">Restricted access</div><h2>Simulation sign in</h2>
        <p>Authenticate to enter the operations console.</p>
        <form onSubmit={async e => {
          e.preventDefault(); setBusy(true); setError("");
          try { await onLogin(email, password); setPassword(""); } catch (err) { setError(message(err)); } finally { setBusy(false); }
        }}>
          <label>Email address<input type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} placeholder="admin@example.com" /></label>
          <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} placeholder="Enter your password" /></label>
          {error && <div className="notice error" role="alert">{error}</div>}
          <button className="primary-button login-submit" disabled={busy}>{busy ? "Authenticating…" : "Enter simulation studio"} <ArrowRight size={17} /></button>
        </form>
        <div className="login-foot"><ShieldCheck size={14} /> Admin role required</div>
      </section>
    </div>
  </main>;
}
