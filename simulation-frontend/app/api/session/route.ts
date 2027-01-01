import { NextRequest, NextResponse } from "next/server";
import { callApi, problem, sameOrigin, SESSION_COOKIE, sessionOptions } from "@/lib/server";

export async function POST(request: NextRequest) {
  if (!sameOrigin(request)) return problem(403, "Invalid request origin.");
  let body: { email?: unknown; password?: unknown };
  try { body = await request.json(); } catch { return problem(400, "Invalid sign-in request."); }
  if (typeof body?.email !== "string" || typeof body?.password !== "string" ||
      body.email.length > 254 || body.password.length > 1024) return problem(400, "Invalid credentials.");
  try {
    const upstream = await callApi("/auth/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: body.email, password: body.password }),
    });
    if (!upstream.ok) {
      if (upstream.status === 401 || upstream.status === 403) return problem(upstream.status, "Admin sign-in failed.");
      if (upstream.status === 429) return problem(429, "Too many attempts. Try again later.");
      return problem(502, "Sign-in service unavailable.");
    }
    const data = await upstream.json();
    if (typeof data.access_token !== "string") return problem(502, "Invalid sign-in response.");
    const response = NextResponse.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
    response.cookies.set(SESSION_COOKIE, data.access_token, sessionOptions());
    return response;
  } catch {
    return problem(503, "ShipSense API is unavailable. Check the server configuration.");
  }
}

export async function DELETE(request: NextRequest) {
  if (!sameOrigin(request)) return problem(403, "Invalid request origin.");
  const response = NextResponse.json({ ok: true });
  response.cookies.set(SESSION_COOKIE, "", { ...sessionOptions(), maxAge: 0 });
  return response;
}
