"use strict";

const $ = id => document.getElementById(id);
let token = "", page = "overview", snapshot = null, selected = "", timer = null;
const titles = {overview:"Live overview", shipments:"Shipments", investigations:"AI investigations", simulation:"Fleet simulation"};
const finals = new Set(["delivered", "returned", "cancelled"]);
const short = id => id ? id.slice(0, 8).toUpperCase() : "—";
const pretty = value => String(value || "").replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
const when = value => value ? new Date(value).toLocaleTimeString([], {hour:"2-digit", minute:"2-digit", second:"2-digit"}) : "—";

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function replace(id, nodes) { $(id).replaceChildren(...nodes); }
function notice(message = "") { $("notice").textContent = message; $("notice").hidden = !message; }
function pill(value) {
  const good = ["available","delivered","completed","executed","sent","published"].includes(value);
  const bad = ["offline","failed","cancelled","rejected"].includes(value);
  const warn = ["on_hold","awaiting_approval","waiting","pending","delivery_failed","assigned","on_delivery"].includes(value);
  return element("span", pretty(value), "status" + (good ? " good" : bad ? " bad" : warn ? " warn" : ""));
}
function empty(message) { return element("div", message, "empty"); }
function button(label, fn, cls = "") {
  const b = element("button", label, cls);
  b.type = "button"; b.addEventListener("click", fn); return b;
}
async function api(path, options = {}) {
  const headers = {"Content-Type":"application/json", ...(options.headers || {})};
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch(path, {...options, headers, cache:"no-store"});
  if (response.status === 401 && token) { signOut(); throw new Error("Session expired. Sign in again."); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.message || data.detail || "Request failed (" + response.status + ")");
  return data;
}
function signOut() {
  token = ""; snapshot = null; selected = "";
  clearInterval(timer); timer = null;
  $("console").hidden = true; $("login").hidden = false;
  $("password").value = ""; $("detail-card").hidden = true;
  replace("investigation-list", []); replace("detail-content", []);
  navigate("overview");
}
$("login-form").addEventListener("submit", async event => {
  event.preventDefault(); $("login-error").textContent = "";
  try {
    const result = await api("/auth/login", {method:"POST", body:JSON.stringify({
      email:$("email").value, password:$("password").value
    })});
    token = result.access_token; $("password").value = "";
    $("login").hidden = true; $("console").hidden = false;
    await refresh(); timer = setInterval(refresh, 5000);
  } catch (error) { $("login-error").textContent = error.message; }
});
$("logout").addEventListener("click", signOut);
function navigate(next) {
  page = next; $("page-title").textContent = titles[next];
  document.querySelectorAll(".page").forEach(p => p.hidden = p.id !== "page-" + next);
  document.querySelectorAll(".nav[data-page]").forEach(b => b.classList.toggle("active", b.dataset.page === next));
  notice(); if (token) refresh();
}
document.querySelectorAll(".nav[data-page]").forEach(b => b.addEventListener("click", () => navigate(b.dataset.page)));

async function refresh() {
  if (!token) return;
  try {
    snapshot = await api("/admin/ops/overview");
    renderOverview(snapshot);
    $("side-status").textContent = snapshot.redis_online ? "Redis connected" : "Redis unavailable";
    $("side-dot").classList.toggle("bad", !snapshot.redis_online);
    $("live-label").textContent = "Updated " + when(new Date().toISOString());
    if (page === "shipments") renderShipments(snapshot.shipments);
    if (page === "investigations") renderInvestigations(await api("/admin/agent-investigations?limit=100"));
    if (page === "simulation") renderSimulation(snapshot.simulation);
  } catch (error) {
    $("side-status").textContent = "Connection interrupted"; $("side-dot").classList.add("bad");
    notice(error.message);
  }
}
function renderOverview(data) {
  const entries = Object.entries(data.counts);
  $("m-total").textContent = entries.reduce((n, [,v]) => n + v, 0);
  $("m-active").textContent = entries.filter(([k]) => !finals.has(k)).reduce((n,[,v]) => n + v, 0);
  const available = data.agents.filter(a => a.status === "AVAILABLE").length;
  const cached = data.agents.filter(a => a.in_redis_geo).length;
  $("m-agents").textContent = available;
  $("m-geo").textContent = data.redis_online ? cached + " in Redis GEO" : "Redis unavailable";
  $("m-reviews").textContent = data.reviews_pending; $("review-badge").textContent = data.reviews_pending;
  $("geo-count").textContent = data.redis_online ? cached + " in GEO" : "GEO offline";
  renderMap(data);
  replace("event-feed", data.events.length ? data.events.map(e => {
    const row = element("div", null, "feed-item");
    row.append(element("i", null, "feed-line " + (e.dead ? "dead" : e.published ? "" : "pending")));
    const text = element("div"); text.append(element("b", e.type), element("small", short(e.shipment_id) + " · " + when(e.created_at)));
    row.append(text); return row;
  }) : [empty("No events yet. Start a simulation to generate shipments.")]);
  replace("agent-rows", data.agents.length ? data.agents.map(a => {
    const tr = element("tr");
    const status = element("td"); status.append(pill(a.status));
    tr.append(element("td", a.name), status,
      element("td", a.lat == null ? "—" : a.lat.toFixed(5) + ", " + a.lng.toFixed(5)),
      element("td", a.in_redis_geo == null ? "Unavailable" : a.in_redis_geo ? "Indexed" : "Not indexed"),
      element("td", when(a.last_seen_at))); return tr;
  }) : [tableEmpty(5, "No agents have reported a location.")]);
}
function tableEmpty(columns, message) {
  const tr = element("tr"), td = element("td", message, "muted"); td.colSpan = columns; tr.append(td); return tr;
}

const ns = "http://www.w3.org/2000/svg";
function svg(tag, attrs, text) {
  const node = document.createElementNS(ns, tag);
  Object.entries(attrs).forEach(([k,v]) => node.setAttribute(k, String(v)));
  if (text != null) node.textContent = text;
  return node;
}
function renderMap(data) {
  const map = $("map"); map.replaceChildren();
  const points = [];
  data.agents.forEach(a => { if (a.lat != null && a.lng != null) points.push([a.lat,a.lng]); });
  data.shipments.slice(0, 50).forEach(s => points.push(s.pickup,s.delivery));
  if (!points.length) points.push([37.7749,-122.4194], [37.7949,-122.3994]);
  const lat = points.map(p => p[0]), lng = points.map(p => p[1]);
  const centerLat = (Math.min(...lat)+Math.max(...lat))/2, centerLng = (Math.min(...lng)+Math.max(...lng))/2;
  const cos = Math.max(.1, Math.cos(centerLat*Math.PI/180));
  const spanY = Math.max(.018, Math.max(...lat)-Math.min(...lat));
  const spanX = Math.max(.018, (Math.max(...lng)-Math.min(...lng))*cos);
  const scale = Math.min(680/spanX, 340/spanY);
  const project = (la,lo) => [400+(lo-centerLng)*cos*scale, 225-(la-centerLat)*scale];
  map.append(svg("rect",{width:800,height:450,fill:"#e5f0ef"}));
  if (centerLat > 37.65 && centerLat < 37.9 && centerLng > -122.6 && centerLng < -122.25 && spanX < .5 && spanY < .5) {
    const coast = [[38,-122.5],[37.84,-122.48],[37.81,-122.46],[37.81,-122.42],[37.8,-122.397],[37.79,-122.389],[37.77,-122.385],[37.74,-122.37],[37.68,-122.36],[37.55,-122.34],[37.5,-123],[38,-123]];
    map.append(svg("polygon",{points:coast.map(p => project(...p).join(",")).join(" "),fill:"#d8e9df"}));
  }
  for (let x=0;x<=800;x+=80) {
    map.append(svg("line",{x1:x,y1:0,x2:x,y2:450,stroke:"#9ebabc","stroke-opacity":".38","stroke-dasharray":"3 5"}));
    if (x>0 && x<800) map.append(svg("text",{x:x+4,y:15,fill:"#658184","font-size":10},(centerLng+(x-400)/(cos*scale)).toFixed(3)));
  }
  for (let y=50;y<450;y+=75) {
    map.append(svg("line",{x1:0,y1:y,x2:800,y2:y,stroke:"#9ebabc","stroke-opacity":".38","stroke-dasharray":"3 5"}));
    map.append(svg("text",{x:5,y:y-4,fill:"#658184","font-size":10},(centerLat-(y-225)/scale).toFixed(3)));
  }
  const shipmentById = new Map(data.shipments.map(s => [s.id,s]));
  data.shipments.slice(0,50).forEach(s => {
    const [x,y] = project(...s.pickup), [dx,dy] = project(...s.delivery);
    map.append(svg("line",{x1:x,y1:y,x2:dx,y2:dy,stroke:"#628bba","stroke-opacity":".28","stroke-dasharray":"4 5"}));
    map.append(svg("rect",{x:dx-4,y:dy-4,width:8,height:8,rx:2,fill:"#477dd1",stroke:"white","stroke-width":1.5}));
    map.append(svg("circle",{cx:x,cy:y,r:4,fill:"#477dd1",stroke:"white","stroke-width":1.5}));
  });
  data.agents.filter(a => a.lat != null && a.lng != null).forEach((a,i) => {
    const [x,y] = project(a.lat,a.lng);
    const color = a.status === "AVAILABLE" ? "#078c77" : a.status === "OFFLINE" ? "#82959c" : "#d58b25";
    const shipment = shipmentById.get(a.shipment_id);
    if (shipment) {
      const target = ["agent_assigned","pickup_pending","picked_up"].includes(shipment.status) ? shipment.pickup : shipment.delivery;
      const [tx,ty] = project(...target);
      map.append(svg("line",{x1:x,y1:y,x2:tx,y2:ty,stroke:color,"stroke-width":2,"stroke-dasharray":"6 4"}));
    }
    const g = svg("g",{}); g.append(svg("circle",{cx:x,cy:y,r:13,fill:color,stroke:"white","stroke-width":3}));
    g.append(svg("text",{x,y:y+4,fill:"white","text-anchor":"middle","font-size":11,"font-weight":700},i+1));
    g.append(svg("title",{},a.name + " · " + a.status)); map.append(g);
  });
}
function renderShipments(shipments) {
  replace("shipment-rows", shipments.length ? shipments.map(s => {
    const tr = element("tr"), status = element("td"), action = element("td");
    status.append(pill(s.status)); action.append(button("View history", () => showDetail(s.id)));
    tr.append(element("td",short(s.id)),status,element("td",when(s.updated_at)),action); return tr;
  }) : [tableEmpty(4,"No shipments yet.")]);
}
async function showDetail(id) {
  selected = id;
  try {
    const data = await api("/admin/ops/shipments/" + id);
    $("detail-card").hidden = false; $("detail-title").textContent = "Shipment " + short(id);
    const nodes = [pill(data.status), element("p",data.pickup_address + " → " + data.delivery_address),
      element("p","Dispatch attempts " + data.dispatch_attempts + " · Pickup failures " + data.pickup_attempts + " · Delivery failures " + data.delivery_attempts)];
    data.tracks.forEach(t => nodes.push(element("p",when(t.at) + " · " + pretty(t.status) + (t.note ? " · " + t.note : ""))));
    replace("detail-content",nodes);
  } catch (error) { notice(error.message); }
}
function renderInvestigations(jobs) {
  replace("investigation-list", jobs.length ? jobs.map(j => {
    const item = element("article",null,"review-item");
    item.append(element("h3",short(j.shipment_id) + " · " + pretty(j.action || "investigation")),pill(j.status),
      element("p",j.reason || "Waiting for analysis"));
    (j.evidence.facts || []).forEach(f => item.append(element("p",f)));
    if (j.status === "awaiting_approval") {
      const actions = element("div",null,"actions");
      actions.append(button("Approve retry",() => review(j.id,"approve"),"primary"),
        button("Reject",() => review(j.id,"reject"))); item.append(actions);
    }
    return item;
  }) : [empty("No investigations yet.")]);
}
async function review(id, action) {
  if (!confirm(action === "approve" ? "Recheck and queue this dispatch retry?" : "Reject this recommendation?")) return;
  try { await api("/admin/agent-investigations/" + id + "/" + action,{method:"POST"}); notice("Review saved."); await refresh(); }
  catch (error) { notice(error.message); }
}
function renderSimulation(sim) {
  $("sim-status").textContent = !sim.enabled ? "Disabled" : !sim.online ? "Worker offline" : sim.running ? "Running" : "Paused";
  $("batch-status").textContent = !sim.enabled ? "Enable simulation in the development environment to use these controls." :
    sim.last_batch ? "Latest batch " + short(sim.last_batch) + " · " + pretty(sim.batch_status) : "No batches generated yet.";
  $("sim-form").querySelectorAll("button").forEach(b => b.disabled = !sim.enabled || !sim.online);
}
async function control(action) {
  const count = Number($("batch-count").value);
  if (action !== "pause" && (!Number.isInteger(count) || count < 1 || count > 50)) {
    notice("Choose between 1 and 50 shipments."); return;
  }
  try {
    await api("/admin/simulation/control",{method:"POST",body:JSON.stringify({
      action, scenario:$("scenario").value, count:action === "pause" ? 0 : count
    })});
    notice(action === "pause" ? "Simulation paused. Agent pings stop while paused." : "Simulation command queued.");
    await refresh();
  } catch (error) { notice(error.message); }
}
$("sim-form").addEventListener("submit",e => {e.preventDefault(); control("start");});
$("batch").addEventListener("click",() => control("batch"));
$("pause").addEventListener("click",() => control("pause"));
