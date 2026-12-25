"""Web UI for athan-pi: view prayer times and adjust volumes."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

import yaml
from flask import Flask, jsonify, request

log = logging.getLogger("athan-pi.web")

DAILY_PRAYERS = ("dhuhr", "asr", "maghrib", "isha")

_app = Flask(__name__)
_cfg = None
_cfg_path: Path | None = None
_compute_fn = None
_play_fn = None
_project_root: Path | None = None
_is_casting_fn = None
_lock = threading.Lock()


# --------------------------------------------------------------------------- #
# Lifecycle
# --------------------------------------------------------------------------- #

def init(cfg, cfg_path: Path, compute_fn, play_fn=None, project_root: Path | None = None,
         is_casting_fn=None) -> None:
    """Call once from main() before start()."""
    global _cfg, _cfg_path, _compute_fn, _play_fn, _project_root, _is_casting_fn
    _cfg = cfg
    _cfg_path = cfg_path
    _compute_fn = compute_fn
    _play_fn = play_fn
    _project_root = project_root
    _is_casting_fn = is_casting_fn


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
        "speaker_name": _cfg.speaker_name,
        "fajr_audio": _cfg.prayers["fajr"].audio,
        "daily_audio": _cfg.prayers["dhuhr"].audio,
    })


_AUDIO_EXTS = (".mp3", ".m4a", ".aac", ".wav", ".ogg")


@_app.route("/api/audio-files")
def api_audio_files():
    audio_dir = _project_root / "audio"
    files = (
        sorted(p.name for p in audio_dir.iterdir() if p.suffix.lower() in _AUDIO_EXTS)
        if audio_dir.is_dir() else []
    )
    return jsonify({"files": files})


@_app.route("/api/audio", methods=["POST"])
def api_audio():
    data = request.get_json(force=True)
    target = data.get("target")
    value = (data.get("value") or "").strip()
    if target not in ("fajr", "daily") or not value:
        return jsonify({"ok": False, "error": "invalid target or value"}), 400

    is_url = value.startswith(("http://", "https://"))
    if not is_url:
        # Local file: store as a path relative to the project root.
        if not (_project_root / value).resolve().is_relative_to(_project_root.resolve()):
            return jsonify({"ok": False, "error": "invalid path"}), 400
        if not (_project_root / value).exists():
            return jsonify({"ok": False, "error": "file not found"}), 400

    names = ("fajr",) if target == "fajr" else DAILY_PRAYERS
    with _lock:
        for name in names:
            _cfg.prayers[name].audio = value
        with _cfg_path.open() as f:
            raw = yaml.safe_load(f)
        for name in names:
            raw["prayers"][name]["audio"] = value
        with _cfg_path.open("w") as f:
            yaml.dump(raw, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return jsonify({"ok": True})


@_app.route("/api/volume", methods=["POST"])
def api_volume():
    data = request.get_json(force=True)
    with _lock:
        _apply_volume(data)
    return jsonify({"ok": True})


@_app.route("/api/speakers")
def api_speakers():
    """List Cast devices on the LAN via mDNS only (no per-device connection)."""
    import threading as _threading
    from pychromecast.discovery import CastBrowser, SimpleCastListener
    import zeroconf

    names = set()
    zconf = zeroconf.Zeroconf()
    browser = CastBrowser(SimpleCastListener(lambda *a: None), zconf)
    try:
        browser.start_discovery()
        _threading.Event().wait(3)
        names = {info.friendly_name for info in browser.devices.values()}
    finally:
        browser.stop_discovery()
        zconf.close()
    return jsonify({"current": _cfg.speaker_name, "available": sorted(names)})


@_app.route("/api/speaker", methods=["POST"])
def api_speaker():
    data = request.get_json(force=True)
    name = (data.get("name") or "").strip()
    with _lock:
        _cfg.speaker_name = name or None
        with _cfg_path.open() as f:
            raw = yaml.safe_load(f)
        raw["speaker"]["name"] = _cfg.speaker_name
        with _cfg_path.open("w") as f:
            yaml.dump(raw, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return jsonify({"ok": True})


@_app.route("/api/prayer", methods=["POST"])
def api_prayer():
    data = request.get_json(force=True)
    name = data.get("name")
    if name not in _cfg.prayers:
        return jsonify({"ok": False, "error": "unknown prayer"}), 400
    with _lock:
        _cfg.prayers[name].enabled = bool(data.get("enabled", True))
        with _cfg_path.open() as f:
            raw = yaml.safe_load(f)
        raw["prayers"][name]["enabled"] = _cfg.prayers[name].enabled
        with _cfg_path.open("w") as f:
            yaml.dump(raw, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return jsonify({"ok": True})


@_app.route("/api/test/<prayer>", methods=["POST"])
def api_test(prayer):
    if prayer not in _cfg.prayers:
        return jsonify({"ok": False, "error": "unknown prayer"}), 400
    if _play_fn is None or _project_root is None:
        return jsonify({"ok": False, "error": "test play unavailable"}), 503
    if _is_casting_fn is not None and _is_casting_fn():
        return jsonify({"ok": False, "error": "busy"}), 409
    threading.Thread(
        target=_play_fn, args=(_cfg, prayer, _project_root), kwargs={"force": True},
        daemon=True,
    ).start()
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

_HTML = r"""<!DOCTYPE html>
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
.row-disabled .pr-name, .row-disabled .pr-time { opacity: 0.3; }
.pr-toggle { width: 2.2rem; height: 1.3rem; margin-right: 0.5rem; accent-color: var(--accent); cursor: pointer; }
.pr-test {
  border: 1px solid var(--border); background: transparent; color: var(--muted);
  border-radius: 6px; font-size: 0.7rem; padding: 3px 8px; cursor: pointer;
  margin-left: 0.5rem; white-space: nowrap;
}
.pr-test:hover { color: var(--accent); border-color: var(--accent); }
.pr-test:disabled { opacity: 0.4; cursor: default; }

/* Speaker */
.speaker-row { display: flex; align-items: center; gap: 0.6rem; }
.speaker-select {
  flex: 1; background: #111827; color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 0.5rem 0.6rem; font-size: 0.9rem;
}
.refresh-btn {
  border: 1px solid var(--border); background: transparent; color: var(--muted);
  border-radius: 8px; padding: 0.5rem 0.7rem; font-size: 0.85rem; cursor: pointer;
}
.refresh-btn:hover { color: var(--accent); border-color: var(--accent); }
.speaker-status { font-size: 0.78rem; color: var(--muted); margin-top: 0.5rem; min-height: 1.1rem; }

/* Audio */
.audio-block { padding: 0.6rem 0; border-bottom: 1px solid var(--border); }
.audio-block:last-child { border-bottom: none; }
.audio-label { font-size: 0.85rem; font-weight: 600; margin-bottom: 0.5rem; }
.audio-row { display: flex; gap: 0.5rem; margin-bottom: 0.4rem; }
.audio-mode { display: flex; gap: 1rem; font-size: 0.78rem; color: var(--muted); margin-bottom: 0.5rem; }
.audio-mode label { display: flex; align-items: center; gap: 0.3rem; cursor: pointer; }
.audio-select, .audio-url {
  flex: 1; background: #111827; color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 0.5rem 0.6rem; font-size: 0.85rem; min-width: 0;
}
.audio-save {
  border: 1px solid var(--border); background: transparent; color: var(--muted);
  border-radius: 8px; padding: 0.5rem 0.8rem; font-size: 0.8rem; cursor: pointer;
}
.audio-save:hover { color: var(--accent); border-color: var(--accent); }
.audio-hint { font-size: 0.7rem; color: var(--muted); min-height: 1rem; }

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
    <div class="card-title">Speaker</div>
    <div class="speaker-row">
      <select class="speaker-select" id="speaker-select" onchange="saveSpeaker()"></select>
      <button class="refresh-btn" onclick="loadSpeakers()">&#x21bb; Scan</button>
    </div>
    <div class="speaker-status" id="speaker-status"></div>
  </div>

  <div class="card">
    <div class="card-title">Audio</div>
    <div id="audio-fajr" class="audio-block"></div>
    <div id="audio-daily" class="audio-block"></div>
  </div>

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
      <input type="checkbox" class="pr-toggle" ${p.enabled ? 'checked' : ''}
        title="Enable ${p.name}" onchange="togglePrayerEnabled('${p.name}', this.checked)">
      <span class="pr-name">${p.name}</span>
      <span class="pr-time">${p.time}</span>
      ${badge}
      <button class="pr-test" onclick="testPrayer('${p.name}', this)">&#9654; Test</button>
    </div>`;
  }
  document.getElementById('prayers').innerHTML = html;
}

async function togglePrayerEnabled(name, enabled) {
  try {
    await fetch('/api/prayer', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, enabled})
    });
    loadData();
  } catch (e) {
    console.error('toggle failed', e);
  }
}

async function testPrayer(name, btn) {
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Casting…';
  try {
    const r = await fetch('/api/test/' + name, {method: 'POST'});
    if (r.status === 409) {
      btn.textContent = 'Busy…';
      setTimeout(() => { btn.disabled = false; btn.textContent = original; }, 3000);
      return;
    }
    if (!r.ok) throw new Error('request failed');
    // Discovery + casting can take up to ~15s; keep the button locked so
    // repeat clicks don't queue up and overlap playback.
    setTimeout(() => { btn.disabled = false; btn.textContent = original; }, 15000);
  } catch (e) {
    btn.textContent = 'Failed';
    setTimeout(() => { btn.disabled = false; btn.textContent = original; }, 2500);
  }
}

let _speakersLoading = false;

async function loadSpeakers() {
  if (_speakersLoading) return;
  _speakersLoading = true;
  const sel = document.getElementById('speaker-select');
  const status = document.getElementById('speaker-status');
  sel.disabled = true;
  status.textContent = 'Scanning for Cast devices…';
  try {
    const r = await fetch('/api/speakers');
    const d = await r.json();
    const names = new Set(d.available);
    if (d.current && !names.has(d.current)) names.add(d.current);
    sel.innerHTML = '';
    for (const name of names) {
      const opt = document.createElement('option');
      opt.value = name;
      opt.textContent = name + (name === d.current ? '  (current)' : '');
      if (name === d.current) opt.selected = true;
      sel.appendChild(opt);
    }
    if (names.size === 0) {
      const opt = document.createElement('option');
      opt.textContent = 'No devices found';
      sel.appendChild(opt);
    }
    status.textContent = d.available.length
      ? `Found ${d.available.length} device(s) on the network.`
      : 'No Cast devices found — check Wi-Fi.';
  } catch (e) {
    status.textContent = 'Scan failed.';
  } finally {
    sel.disabled = false;
    _speakersLoading = false;
  }
}

async function saveSpeaker() {
  const sel = document.getElementById('speaker-select');
  const status = document.getElementById('speaker-status');
  if (!sel.value) return;
  try {
    await fetch('/api/speaker', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name: sel.value})
    });
    status.textContent = `Speaker set to "${sel.value}" ✓`;
  } catch (e) {
    status.textContent = 'Failed to save speaker.';
  }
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
    loadAudio(d);
  } catch(e) {
    console.error('loadData failed', e);
  }
}

let audioFiles = [];

function buildAudioBlock(target, label, current) {
  const isUrl = /^https?:\/\//.test(current);
  const currentFile = isUrl ? '' : current.replace(/^audio\//, '');
  const options = audioFiles.map(f =>
    `<option value="${f}" ${!isUrl && f === currentFile ? 'selected' : ''}>${f}</option>`
  ).join('');
  return `
    <div class="audio-label">${label}</div>
    <div class="audio-mode">
      <label><input type="radio" name="mode-${target}" value="local" ${!isUrl ? 'checked' : ''}
        onchange="setAudioMode('${target}', 'local')"> Local file</label>
      <label><input type="radio" name="mode-${target}" value="url" ${isUrl ? 'checked' : ''}
        onchange="setAudioMode('${target}', 'url')"> URL</label>
    </div>
    <div class="audio-row">
      <select class="audio-select" id="audio-select-${target}" style="${isUrl ? 'display:none' : ''}">${options}</select>
      <input type="text" class="audio-url" id="audio-url-${target}" placeholder="https://example.com/athan.mp3"
        value="${isUrl ? current : ''}" style="${isUrl ? '' : 'display:none'}">
      <button class="audio-save" onclick="saveAudio('${target}')">Save</button>
    </div>
    <div class="audio-hint" id="audio-hint-${target}"></div>
  `;
}

function setAudioMode(target, mode) {
  document.getElementById('audio-select-' + target).style.display = mode === 'local' ? '' : 'none';
  document.getElementById('audio-url-' + target).style.display = mode === 'url' ? '' : 'none';
}

async function saveAudio(target) {
  const mode = document.querySelector(`input[name="mode-${target}"]:checked`).value;
  const hint = document.getElementById('audio-hint-' + target);
  let value;
  if (mode === 'local') {
    const f = document.getElementById('audio-select-' + target).value;
    if (!f) { hint.textContent = 'No local files found in audio/.'; return; }
    value = 'audio/' + f;
  } else {
    value = document.getElementById('audio-url-' + target).value.trim();
    if (!/^https?:\/\//.test(value)) { hint.textContent = 'Enter a valid http(s) URL.'; return; }
  }
  try {
    const r = await fetch('/api/audio', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({target, value})
    });
    const d = await r.json();
    hint.textContent = d.ok ? 'Saved ✓' : ('Failed: ' + (d.error || ''));
    if (d.ok) setTimeout(() => { hint.textContent = ''; }, 2500);
  } catch (e) {
    hint.textContent = 'Save failed.';
  }
}

async function loadAudio(d) {
  if (audioFiles.length === 0) {
    try {
      const r = await fetch('/api/audio-files');
      const j = await r.json();
      audioFiles = j.files;
    } catch (e) {
      audioFiles = [];
    }
  }
  document.getElementById('audio-fajr').innerHTML = buildAudioBlock('fajr', 'Fajr', d.fajr_audio);
  document.getElementById('audio-daily').innerHTML =
    buildAudioBlock('daily', 'Dhuhr / Asr / Maghrib / Isha', d.daily_audio);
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
loadSpeakers();
setInterval(loadData, 60000);
</script>
</body>
</html>"""
