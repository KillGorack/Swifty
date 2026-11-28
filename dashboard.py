# dashboard.py

import logging
import re
import threading
from collections import deque

from flask import Flask, jsonify, request, abort
from werkzeug.serving import make_server

ACTIONS = {"start", "stop", "restart", "enable", "disable"}
LOG_TAIL_MAX = 1000


def create_app(manager, log_file):
    app = Flask(__name__)

    @app.get("/")
    def index():
        return PAGE

    @app.get("/api/status")
    def status():
        return jsonify(manager.status())

    @app.get("/log/<name>")
    def service_log(name):
        """A service's lines from the log as plain text, newest first."""
        if name not in manager.services:
            abort(404)
        match = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")

        try:
            with open(log_file, encoding="utf-8", errors="replace") as f:
                tail = deque((l for l in f if match.search(l)), maxlen=LOG_TAIL_MAX)
        except OSError as e:
            tail = [f"Could not read {log_file}: {e}\n"]

        text = "".join(reversed(tail)) or f"No lines for {name} in {log_file}\n"
        return text, 200, {"Content-Type": "text/plain; charset=utf-8"}

    @app.post("/api/services/<name>/<action>")
    def control(name, action):
        # Custom header blocks cross-site form posts from other web pages
        if request.headers.get("X-Swifty") != "1":
            abort(403)
        if action not in ACTIONS or name not in manager.services:
            abort(404)

        if action == "enable":
            ok = manager.set_enabled(name, True)
        elif action == "disable":
            ok = manager.set_enabled(name, False)
        elif action == "start":
            ok = manager.start_service(name)
        elif action == "stop":
            manager.stop_service(name)
            ok = True
        else:
            ok = manager.restart_service(name)

        return jsonify({"ok": ok})

    return app


def start_dashboard(manager, host, port, log_file):
    # Keep per-request access lines out of the log
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    try:
        server = make_server(host, port, create_app(manager, log_file), threaded=True)
    except OSError as e:
        logging.error(f"Dashboard failed to start on {host}:{port}: {e}")
        return None

    thread = threading.Thread(target=server.serve_forever, name="dashboard", daemon=True)
    thread.start()
    logging.info(f"Dashboard listening on http://{host}:{port}")
    return server


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Swifty</title>
<style>
  :root {
    --bg: #f6f7f9; --card: #ffffff; --text: #1d2330; --muted: #6b7385;
    --border: #e2e5eb; --ok: #1f8a4c; --bad: #c62f2f; --info: #2f63c6;
    --btn: #eef0f4; --btn-hover: #e2e5eb; --sel: #2f63c6;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #12151b; --card: #1b1f27; --text: #e4e7ee; --muted: #8b93a5;
      --border: #2b313c; --ok: #4cc27f; --bad: #ef6b6b; --info: #6f9bf0;
      --btn: #262b35; --btn-hover: #313744; --sel: #6f9bf0;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text);
         font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  main { max-width: 1100px; margin: 0 auto; padding: 20px 16px 40px; }
  header { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }
  h1 { font-size: 20px; margin: 0; }
  h2 { font-size: 15px; margin: 0; }
  .muted { color: var(--muted); }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 8px;
          padding: 14px 16px; margin-bottom: 16px; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }

  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; margin-bottom: 16px; }
  .tile { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 14px;
          display: flex; flex-direction: column; gap: 8px; }
  .tile.selected { border-color: var(--sel); box-shadow: 0 0 0 1px var(--sel); }
  .tile h3 { margin: 0; font-size: 15px; display: flex; align-items: center; gap: 8px; }
  /* nudged down to sit on the middle of lowercase names rather than the line box */
  .dot { width: 10px; height: 10px; border-radius: 50%; flex: none; transform: translateY(1.5px); }
  .dot.on { background: var(--ok); }
  .dot.off { background: var(--bad); }
  .tile.disabled { opacity: .6; border-style: dashed; }
  .dot.none { background: var(--muted); }
  .dot.down { background: var(--bad); animation: pulse 1.2s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: .3; } }
  .meta { font-size: 12.5px; color: var(--muted); }
  .actions { margin-top: auto; display: flex; gap: 6px; flex-wrap: wrap; }

  button { background: var(--btn); color: var(--text); border: 1px solid var(--border); border-radius: 6px;
           padding: 3px 10px; font: inherit; font-size: 13px; cursor: pointer; }
  button:hover:not(:disabled) { background: var(--btn-hover); }
  button:disabled { opacity: .5; cursor: default; }
  button.active { border-color: var(--sel); color: var(--sel); }

  .st-OK { color: var(--ok); } .st-NOK, .st-CRASH { color: var(--bad); }
  .st-START, .st-STOP { color: var(--info); }
  .feed { max-height: 320px; overflow-y: auto; font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; }
  .feed div { padding: 2px 0; border-bottom: 1px dashed var(--border); word-break: break-word; }

  .alert { display: flex; gap: 10px; align-items: baseline; padding: 6px 0; border-bottom: 1px dashed var(--border); }
  .alert:last-child { border-bottom: 0; }
  .alert .what { flex: 1; word-break: break-word; }
  .alert b { color: var(--bad); }
  #alert-count { color: var(--bad); }
  #conn.bad { color: var(--bad); font-weight: 600; }
</style>
</head>
<body>
<main>
  <header>
    <h1>Swifty</h1>
    <span class="muted" id="uptime"></span>
    <span class="muted" id="conn"></span>
  </header>

  <section class="tiles" id="tiles"></section>

  <section class="card" id="recent" hidden>
    <div class="row">
      <h2 id="recent-title"></h2>
      <span>
        <button onclick="window.open('log/' + encodeURIComponent(recentService), '_blank')">Open log</button>
        <button onclick="closeRecent()">Close</button>
      </span>
    </div>
    <div id="recent-body"></div>
  </section>

  <section class="card">
    <div class="row"><h2>Current alerts <span id="alert-count"></span></h2></div>
    <div id="alerts"></div>
  </section>
</main>

<script>
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let busy = {};
let lastData = null;
let recentService = null;

function dur(sec) {
  if (sec == null) return "—";
  sec = Math.max(0, Math.floor(sec));
  const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600),
        m = Math.floor(sec % 3600 / 60), s = sec % 60;
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m ${s}s`;
  return `${s}s`;
}
const ago = (t, now) => t == null ? "never" : dur(now - t) + " ago";
const stamp = (t) => new Date(t * 1000).toLocaleString();
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

// A service is alerting if it should run but isn't, or its last problem
// hasn't been followed by an OK yet.
function alertsFor(s, now) {
  const out = [];
  if (!s.enabled || (s.missing && s.missing.length)) return out;
  if (!s.running && s.desired === "running")
    out.push({name: s.name, text: `is down, restarting (${plural(s.restarts, "restart")})`, time: now});
  if (s.last_error_at && !(s.last_ok_at > s.last_error_at))
    out.push({name: s.name, text: s.last_error, time: s.last_error_at});
  return out;
}

function tile(s, now) {
  if (s.missing && s.missing.length) {
    return `<div class="tile disabled">
      <h3><span class="dot none"></span>${esc(s.name)}</h3>
      <div class="meta">not available: package${s.missing.length > 1 ? "s" : ""} not installed (${esc(s.missing.join(", "))})</div>
    </div>`;
  }
  if (!s.enabled) {
    const b = busy[s.name];
    return `<div class="tile disabled">
      <h3><span class="dot none"></span>${esc(s.name)}</h3>
      <div class="meta">disabled on this machine</div>
      <div class="actions">
        <button ${b ? "disabled" : ""} onclick="act('${s.name}','enable')">${b ? "Enabling..." : "Enable"}</button>
      </div>
    </div>`;
  }
  const dot = s.running ? "on" : (s.desired === "running" ? "down" : "off");
  const label = s.running ? "running" : (s.desired === "running" ? "down, restarting" : "stopped");
  const b = busy[s.name];
  const meta = s.running
    ? `PID ${s.pid} · up ${dur(now - s.started_at)} · ${plural(s.restarts, "restart")}`
    : `${label} · ${plural(s.restarts, "restart")}`;
  const toggle = s.running ? "stop" : "start";
  const toggleLabel = b === toggle ? (toggle === "stop" ? "Stopping..." : "Starting...") : (s.running ? "Stop" : "Start");
  return `<div class="tile${recentService === s.name ? " selected" : ""}">
    <h3><span class="dot ${dot}" title="${label}"></span>${esc(s.name)}</h3>
    <div class="meta">${meta}</div>
    <div class="actions">
      <button ${b ? "disabled" : ""} onclick="act('${s.name}','${toggle}')">${toggleLabel}</button>
      <button ${b ? "disabled" : ""} onclick="act('${s.name}','restart')">${b === "restart" ? "Restarting..." : "Restart"}</button>
      <button class="${recentService === s.name ? "active" : ""}" onclick="openRecent('${s.name}')">Recent</button>
      <button ${b ? "disabled" : ""} onclick="act('${s.name}','disable')" title="Stop it and keep it off on this machine">Disable</button>
    </div>
  </div>`;
}

function renderRecent() {
  const events = lastData ? (lastData.activity[recentService] || []).slice().reverse() : [];
  const line = (e) => `<div><span class="muted">${esc(stamp(e.time))}</span> ` +
                      `<span class="st-${esc(e.status)}">${esc(e.status)}</span> ${esc(e.message)}</div>`;
  $("recent-body").innerHTML =
    `<div class="feed">${events.length ? events.map(line).join("") : '<div class="muted">No events since the core started.</div>'}</div>`;
}

function render() {
  const data = lastData;
  if (!data) return;
  $("uptime").textContent = "core up " + dur(data.now - data.started_at);
  $("tiles").innerHTML = data.services.map(s => tile(s, data.now)).join("");

  const alerts = data.services.flatMap(s => alertsFor(s, data.now)).sort((a, b) => b.time - a.time);
  $("alert-count").textContent = alerts.length ? `(${alerts.length})` : "";
  $("alerts").innerHTML = alerts.length
    ? alerts.map(a => `<div class="alert">
        <span class="what"><b>${esc(a.name)}</b> ${esc(a.text)} <span class="muted">· ${ago(a.time, data.now)}</span></span>
        <button onclick="openRecent('${a.name}')">Recent</button>
      </div>`).join("")
    : '<div class="muted">All clear.</div>';

  if (recentService) renderRecent();
}

async function refresh() {
  try {
    const r = await fetch("api/status", {cache: "no-store"});
    lastData = await r.json();
    $("conn").textContent = ""; $("conn").className = "muted";
    render();
  } catch (e) {
    $("conn").textContent = "· not reachable"; $("conn").className = "bad";
  }
}

async function act(name, action) {
  if (action !== "start" && action !== "enable" && !confirm(`${action} ${name}?`)) return;
  busy[name] = action; render();
  try {
    const r = await fetch(`api/services/${name}/${action}`, {method: "POST", headers: {"X-Swifty": "1"}});
    if (!r.ok) alert(`${action} ${name} failed: HTTP ${r.status}`);
    else if (!(await r.json()).ok) alert(`${action} ${name} failed, see Current alerts`);
  } catch (e) { alert(`${action} ${name} failed: ${e}`); }
  delete busy[name]; refresh();
}

function openRecent(name) {
  if (recentService === name) return closeRecent();
  recentService = name;
  $("recent-title").textContent = `Recent: ${name}`;
  $("recent").hidden = false;
  render();
}

function closeRecent() {
  recentService = null;
  $("recent").hidden = true;
  render();
}

refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>
"""
