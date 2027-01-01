import { NextRequest, NextResponse } from "next/server";

export const SESSION_COOKIE = "shipsense_admin";

export function sameOrigin(request: NextRequest) {
  const origin = request.headers.get("origin");
  if (!origin) return false;
  try {
    // Vercel preserves the public host in the Host header.
    return new URL(origin).host === request.headers.get("host");
  } catch {
    return false;
  }
}

export function apiBase() {
  const raw = process.env.SHIPSENSE_API_URL || (process.env.NODE_ENV === "development" ? "http://localhost:8000" : "");
  try {
    const url = new URL(raw);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash) return null;
    return url.toString().replace(/\/$/, "");
  } catch {
    return null;
  }
}

export function problem(status: number, detail: string) {
  return NextResponse.json({ detail }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function callApi(path: string, init: RequestInit = {}, timeoutMs = 12000) {
  const base = apiBase();
  if (!base) throw new Error("ShipSense API is not configured.");
  return fetch(base + path, { ...init, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(timeoutMs) });
}

export function sessionOptions() {
  return { httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict" as const, path: "/" };
}
