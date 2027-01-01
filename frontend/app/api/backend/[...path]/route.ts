import { NextRequest, NextResponse } from "next/server";
import { callApi, problem, sameOrigin, SESSION_COOKIE } from "@/lib/server";

type Context = { params: Promise<{ path: string[] }> };
export const maxDuration = 45;
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

async function proxy(request: NextRequest, context: Context, method: "GET" | "POST") {
  const { path } = await context.params;
  const route = path.join("/");
  const readAllowed = route === "ops/overview" || route === "studio/snapshot" || route === "agent-investigations" ||
    (path.length === 3 && path[0] === "ops" && path[1] === "shipments" && uuid.test(path[2])) ||
    (path.length === 2 && path[0] === "agent-investigations" && uuid.test(path[1]));
  const writeAllowed = route === "simulation/control" || route === "studio/chat" || route === "studio/chat-stream" ||
    (path.length === 3 && path[0] === "agent-investigations" && uuid.test(path[1]) &&
      ["approve", "reject"].includes(path[2]));
  if (method === "GET" ? !readAllowed : !writeAllowed) return problem(404, "Unknown operation.");
  if (method === "POST" && !sameOrigin(request)) return problem(403, "Invalid request origin.");
  const token = request.cookies.get(SESSION_COOKIE)?.value;
  if (!token) return problem(401, "Sign in to continue.");
  const query = new URLSearchParams();
  if (route === "agent-investigations" && method === "GET") {
    const status = request.nextUrl.searchParams.get("status");
    if (status && /^[a-z_]{1,40}$/.test(status)) query.set("status", status);
    query.set("limit", "100");
  }
  try {
    let body: string | undefined;
    if (method === "POST") {
      const text = await request.text();
      if (text.length > 4096) return problem(413, "Request too large.");
      if (text) {
        try { JSON.parse(text); } catch { return problem(400, "Invalid JSON."); }
        body = text;
      }
    }
    const suffix = query.size ? "?" + query.toString() : "";
    const upstream = await callApi("/admin/" + route + suffix, {
      method, body, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    }, route.startsWith("studio/chat") ? 30000 : 12000);
    if (route === "studio/chat-stream" && upstream.ok) {
      return new NextResponse(upstream.body, { headers: {
        "Content-Type": "application/x-ndjson",
        "Cache-Control": "no-store, no-transform",
        "X-Accel-Buffering": "no",
      } });
    }
    const data = await upstream.json().catch(() => null);
    if (data === null) return problem(502, "Invalid API response.");
    const response = NextResponse.json(data, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
    if (upstream.status === 401) response.cookies.delete(SESSION_COOKIE);
    return response;
  } catch {
    return problem(503, "ShipSense API is unavailable.");
  }
}

export function GET(request: NextRequest, context: Context) { return proxy(request, context, "GET"); }
export function POST(request: NextRequest, context: Context) { return proxy(request, context, "POST"); }
