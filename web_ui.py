"""Web UI for athan-pi: view prayer times and adjust volumes."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

import yaml
from flask import Flask, jsonify, request

log = logging.getLogger("athan-pi.web")

_app = Flask(__name__)
_cfg = None
_cfg_path: Path | None = None
_compute_fn = None
_lock = threading.Lock()


# --------------------------------------------------------------------------- #
# Lifecycle
# --------------------------------------------------------------------------- #

def init(cfg, cfg_path: Path, compute_fn) -> None:
    """Call once from main() before start()."""
    global _cfg, _cfg_path, _compute_fn
    _cfg = cfg
    _cfg_path = cfg_path
    _compute_fn = compute_fn


def start(host: str, port: int) -> None:
    """Start the web UI in a background daemon thread."""
    from werkzeug.serving import make_server
    server = make_server(host, port, _app, threaded=True)
    t = threading.Thread(target=server.serve_forever, name="web-ui", daemon=True)
    t.start()
    log.info("Web UI available at http://%s:%d", host, port)


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@_app.route("/")
def index():
    return _HTML


@_app.route("/api/times")
def api_times():
    import pytz
    tz = pytz.timezone(_cfg.timezone)
    now = datetime.now(tz)
    times = _compute_fn(_cfg, now.date())
    now_str = now.strftime("%H:%M")

    next_found = False
    prayers = []
    for name, when in times.items():
        pcfg = _cfg.prayers[name]
        time_str = when.strftime("%H:%M")
        is_past = time_str < now_str
        is_next = pcfg.enabled and not is_past and not next_found
        if is_next:
            next_found = True
        prayers.append({
            "name": name,
            "time": time_str,
            "enabled": pcfg.enabled,
            "volume": round(pcfg.volume if pcfg.volume is not None else _cfg.default_volume, 2),
            "volume_is_default": pcfg.volume is None,
            "is_past": is_past,
            "is_next": is_next,
        })

    return jsonify({
        "date": now.date().isoformat(),
        "timezone": _cfg.timezone,
        "now": now_str,
        "prayers": prayers,
        "default_volume": _cfg.default_volume,
    })


@_app.route("/api/volume", methods=["POST"])
def api_volume():
    data = request.get_json(force=True)
    with _lock:
        _apply_volume(data)
    return jsonify({"ok": True})


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _apply_volume(data: dict) -> None:
    if "default_volume" in data:
        _cfg.default_volume = round(max(0.0, min(1.0, float(data["default_volume"]))), 2)

    for name, vol in data.get("prayers", {}).items():
        if name not in _cfg.prayers:
            continue
        _cfg.prayers[name].volume = (
            None if vol is None
            else round(max(0.0, min(1.0, float(vol))), 2)
        )

    _persist()


def _persist() -> None:
    """Write current volume settings back to config.yaml."""
    with _cfg_path.open() as f:
        raw = yaml.safe_load(f)
    raw["speaker"]["default_volume"] = _cfg.default_volume
    for name, pcfg in _cfg.prayers.items():
        raw["prayers"][name]["volume"] = pcfg.volume
    with _cfg_path.open("w") as f:
        yaml.dump(raw, f, default_flow_style=False, allow_unicode=True, sort_keys=False)


# --------------------------------------------------------------------------- #
# HTML (single-file, no templates directory needed)
# --------------------------------------------------------------------------- #

_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Athan Pi</title>
<style>
:root {
  --bg: #111827;
  --surface: #1f2937;
  --border: rgba(255,255,255,0.07);
  --accent: #f59e0b;
  --green: #34d399;
  --muted: #6b7280;
  --text: #f3f4f6;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: var(--bg);
  color: var(--text);
  min-height: 100vh;
  padding: 1rem;
}
.container { max-width: 440px; margin: 0 auto; }

/* Header */
header { text-align: center; padding: 1.5rem 0 1rem; }
header h1 { font-size: 1.1rem; color: var(--accent); letter-spacing: 2px; text-transform: uppercase; margin-bottom: 0.75rem; }
#clock { font-size: 3.5rem; font-weight: 200; letter-spacing: 3px; line-height: 1; }
#date-str { color: var(--muted); font-size: 0.85rem; margin-top: 0.4rem; }

/* Cards */
.card { background: var(--surface); border-radius: 12px; padding: 1rem 1.25rem; margin-bottom: 0.75rem; }
.card-title { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 1.5px; color: var(--muted); margin-bottom: 0.75rem; }

/* Prayer rows */
.prayer-row { display: flex; align-items: center; padding: 0.55rem 0; border-bottom: 1px solid var(--border); }
.prayer-row:last-child { border-bottom: none; }
.pr-name { width: 5rem; font-size: 0.9rem; text-transform: capitalize; }
.pr-time { flex: 1; font-size: 1.15rem; font-weight: 500; font-variant-numeric: tabular-nums; }
.pr-badge { font-size: 0.65rem; font-weight: 600; letter-spacing: 0.5px; padding: 2px 8px; border-radius: 999px; text-transform: uppercase; }
.badge-next { background: rgba(52,211,153,0.15); color: var(--green); }
.row-next .pr-name, .row-next .pr-time { color: var(--green); }
.row-past .pr-name, .row-past .pr-time { opacity: 0.35; }
.row-disabled { opacity: 0.2; }

/* Volume rows */
.vol-row { display: flex; align-items: center; gap: 0.6rem; padding: 0.55rem 0; border-bottom: 1px solid var(--border); }
.vol-row:last-child { border-bottom: none; }
.vl-name { width: 5rem; font-size: 0.88rem; text-transform: capitalize; }
.vl-slider { flex: 1; -webkit-appearance: none; height: 4px; border-radius: 2px; background: #374151; outline: none; cursor: pointer; }
.vl-slider::-webkit-slider-thumb { -webkit-appearance: none; width: 16px; height: 16px; border-radius: 50%; background: var(--accent); cursor: pointer; }
.vl-slider:disabled { opacity: 0.3; cursor: default; }
.vl-val { width: 2.8rem; text-align: right; font-size: 0.8rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.vl-toggle { font-size: 0.65rem; width: 4rem; text-align: right; color: var(--muted); cursor: pointer; user-select: none; }
.vl-toggle.on { color: var(--accent); }

/* Save button */
.save-btn {
  display: block; width: 100%; padding: 0.8rem;
  background: var(--accent); color: #111; font-weight: 700;
  border: none; border-radius: 8px; font-size: 0.95rem;
  cursor: pointer; margin-top: 0.75rem; letter-spacing: 0.5px;
  transition: opacity 0.15s;
}
.save-btn:active { opacity: 0.75; }
.status { text-align: center; font-size: 0.78rem; color: var(--green); min-height: 1.4rem; padding-top: 0.35rem; }
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>&#x1f54c; Athan Pi</h1>
    <div id="clock">--:--:--</div>
    <div id="date-str">---</div>
  </header>

  <div class="card">
    <div class="card-title">Prayer Times</div>
    <div id="prayers">Loading&hellip;</div>
  </div>

  <div class="card">
    <div class="card-title">Volume</div>
    <div id="volumes">Loading&hellip;</div>
    <button class="save-btn" onclick="saveVolume()">Save</button>
    <div class="status" id="status"></div>
  </div>
</div>

<script>
let data = null;

function tick() {
  const n = new Date();
  document.getElementById('clock').textContent =
    n.toLocaleTimeString('en-CA', {hour12: false});
  document.getElementById('date-str').textContent =
    n.toLocaleDateString('en-CA', {weekday:'long', year:'numeric', month:'long', day:'numeric'});
}

function renderPrayers(d) {
  let html = '';
  for (const p of d.prayers) {
    let cls = 'prayer-row';
    if (!p.enabled) cls += ' row-disabled';
    else if (p.is_next) cls += ' row-next';
    else if (p.is_past) cls += ' row-past';
    const badge = p.is_next ? '<span class="pr-badge badge-next">Next</span>' : '';
    html += `<div class="${cls}">
      <span class="pr-name">${p.name}</span>
      <span class="pr-time">${p.time}</span>
      ${badge}
    </div>`;
  }
  document.getElementById('prayers').innerHTML = html;
}

function renderVolumes(d) {
  data = d;
  let html = `<div class="vol-row">
    <span class="vl-name" style="font-weight:600">Default</span>
    <input type="range" class="vl-slider" id="vol-default" min="0" max="100"
      value="${Math.round(d.default_volume*100)}"
      oninput="document.getElementById('vv-default').textContent=this.value+'%'">
    <span class="vl-val" id="vv-default">${Math.round(d.default_volume*100)}%</span>
    <span class="vl-toggle" style="visibility:hidden">&#x200b;</span>
  </div>`;

  for (const p of d.prayers) {
    const isCustom = !p.volume_is_default;
    const pct = Math.round(p.volume * 100);
    html += `<div class="vol-row">
      <span class="vl-name">${p.name}</span>
      <input type="range" class="vl-slider" id="vol-${p.name}" min="0" max="100"
        value="${pct}" ${isCustom ? '' : 'disabled'}
        oninput="document.getElementById('vv-${p.name}').textContent=this.value+'%'">
      <span class="vl-val" id="vv-${p.name}">${isCustom ? pct+'%' : '&mdash;'}</span>
      <span class="vl-toggle ${isCustom ? 'on' : ''}" id="tog-${p.name}"
        onclick="togglePrayer('${p.name}')">${isCustom ? 'custom' : 'default'}</span>
    </div>`;
  }
  document.getElementById('volumes').innerHTML = html;
}

function togglePrayer(name) {
  const sl = document.getElementById('vol-' + name);
  const vv = document.getElementById('vv-' + name);
  const tg = document.getElementById('tog-' + name);
  const defPct = parseInt(document.getElementById('vol-default').value);
  if (sl.disabled) {
    sl.disabled = false; sl.value = defPct;
    vv.textContent = defPct + '%';
    tg.textContent = 'custom'; tg.classList.add('on');
  } else {
    sl.disabled = true;
    vv.innerHTML = '&mdash;';
    tg.textContent = 'default'; tg.classList.remove('on');
  }
}

async function loadData() {
  try {
    const r = await fetch('/api/times');
    const d = await r.json();
    renderPrayers(d);
    renderVolumes(d);
  } catch(e) {
    console.error('loadData failed', e);
  }
}

async function saveVolume() {
  const defVol = parseInt(document.getElementById('vol-default').value) / 100;
  const prayers = {};
  for (const p of data.prayers) {
    const sl = document.getElementById('vol-' + p.name);
    prayers[p.name] = sl.disabled ? null : parseInt(sl.value) / 100;
  }
  try {
    const r = await fetch('/api/volume', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({default_volume: defVol, prayers})
    });
    if (r.ok) {
      const s = document.getElementById('status');
      s.textContent = 'Saved ✓';
      setTimeout(() => s.textContent = '', 2500);
      loadData();
    }
  } catch(e) {
    document.getElementById('status').textContent = 'Save failed';
  }
}

setInterval(tick, 1000);
tick();
loadData();
setInterval(loadData, 60000);
</script>
</body>
</html>"""
