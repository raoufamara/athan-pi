"""athan-pi: schedule and cast the athan to a Google Cast speaker."""

from __future__ import annotations

import http.server
import logging
import socketserver
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import web_ui

import pychromecast
import pytz
import yaml
from apscheduler.schedulers.blocking import BlockingScheduler
from praytimes import PrayTimes

PRAYER_NAMES = ("fajr", "dhuhr", "asr", "maghrib", "isha")

log = logging.getLogger("athan-pi")


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #

@dataclass
class PrayerCfg:
    enabled: bool
    audio: str
    volume: Optional[float]


@dataclass
class Config:
    latitude: float
    longitude: float
    timezone: str
    calc_method: str
    asr_method: str
    speaker_name: Optional[str]
    default_volume: float
    http_host: str
    http_port: int
    web_port: int
    prayers: dict[str, PrayerCfg]
    log_level: str

    @classmethod
    def load(cls, path: Path) -> "Config":
        with path.open() as f:
            raw = yaml.safe_load(f)
        prayers = {
            name: PrayerCfg(
                enabled=raw["prayers"][name]["enabled"],
                audio=raw["prayers"][name]["audio"],
                volume=raw["prayers"][name].get("volume"),
            )
            for name in PRAYER_NAMES
        }
        return cls(
            latitude=raw["location"]["latitude"],
            longitude=raw["location"]["longitude"],
            timezone=raw["location"]["timezone"],
            calc_method=raw["calculation_method"],
            asr_method=raw.get("asr_method", "Standard"),
            speaker_name=raw["speaker"].get("name"),
            default_volume=raw["speaker"].get("default_volume", 0.5),
            http_host=raw["http"]["host"],
            http_port=raw["http"]["port"],
            web_port=raw["http"].get("web_port", 8080),
            prayers=prayers,
            log_level=raw.get("log_level", "INFO"),
        )


# --------------------------------------------------------------------------- #
# Prayer time computation
# --------------------------------------------------------------------------- #

def compute_prayer_times(cfg: Config, day: date) -> dict[str, datetime]:
    """Return a dict of prayer name -> tz-aware datetime for the given day."""
    pt = PrayTimes(cfg.calc_method)
    # Workaround: PrayTimes.__init__ has a variable-shadowing bug that
    # always leaves calcMethod set to the last entry in self.methods (Jafari).
    # Re-apply the requested method's params explicitly.
    if cfg.calc_method in pt.methods:
      pt.adjust(pt.methods[cfg.calc_method]["params"])
      pt.calcMethod = cfg.calc_method
    pt.adjust({"asr": cfg.asr_method})
    tz = pytz.timezone(cfg.timezone)
    offset = tz.utcoffset(datetime.combine(day, datetime.min.time())).total_seconds() / 3600

    times = pt.getTimes(day, (cfg.latitude, cfg.longitude), offset)
    result = {}
    for name in PRAYER_NAMES:
        hh, mm = map(int, times[name].split(":"))
        naive = datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm)
        result[name] = tz.localize(naive)
    return result


# --------------------------------------------------------------------------- #
# HTTP server (serves audio files to the Cast device)
# --------------------------------------------------------------------------- #

class _SilentHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        log.debug("http: " + format, *args)


def start_http_server(host: str, port: int, root: Path) -> None:
    """Serve `root` over HTTP in a background thread."""

    class Handler(_SilentHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(root), **kw)

    server = socketserver.ThreadingTCPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()
    log.info("HTTP server serving %s on %s:%s", root, host, port)


# --------------------------------------------------------------------------- #
# Casting
# --------------------------------------------------------------------------- #

def get_local_ip() -> str:
    """Return the LAN IP address of this machine (best-effort)."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    finally:
        s.close()


def cast_audio(speaker_name: Optional[str], url: str, volume: float) -> None:
    """Discover the speaker and cast `url` to it."""
    log.info("Discovering Cast devices (target=%s)…", speaker_name or "<any>")
    chromecasts, browser = pychromecast.get_chromecasts(timeout=10)
    try:
        if speaker_name:
            cc = next((c for c in chromecasts if c.name == speaker_name), None)
            if cc is None:
                log.error("Speaker %r not found. Available: %s",
                          speaker_name, [c.name for c in chromecasts])
                return
        else:
            if not chromecasts:
                log.error("No Cast devices found on the network.")
                return
            cc = chromecasts[0]

        cc.wait()
        cc.set_volume(max(0.0, min(1.0, volume)))
        mc = cc.media_controller
        mc.play_media(url, "audio/mpeg")
        mc.block_until_active()
        log.info("Casting %s to %s at volume %.2f", url, cc.name, volume)
    finally:
        pychromecast.discovery.stop_discovery(browser)


# --------------------------------------------------------------------------- #
# Scheduling
# --------------------------------------------------------------------------- #

def play_prayer(cfg: Config, prayer: str, project_root: Path) -> None:
    pcfg = cfg.prayers[prayer]
    if not pcfg.enabled:
        log.info("Skipping %s (disabled)", prayer)
        return

    audio_path = (project_root / pcfg.audio).resolve()
    if not audio_path.exists():
        log.error("Audio file missing for %s: %s", prayer, audio_path)
        return

    rel = audio_path.relative_to(project_root)
    url = f"http://{get_local_ip()}:{cfg.http_port}/{rel.as_posix()}"
    volume = pcfg.volume if pcfg.volume is not None else cfg.default_volume

    log.info("=== %s athan ===", prayer.upper())
    cast_audio(cfg.speaker_name, url, volume)


def schedule_today(scheduler: BlockingScheduler, cfg: Config, project_root: Path) -> None:
    """(Re)schedule today's remaining prayer jobs."""
    tz = pytz.timezone(cfg.timezone)
    now = datetime.now(tz)
    times = compute_prayer_times(cfg, now.date())

    for name, when in times.items():
        if when <= now:
            continue
        scheduler.add_job(
            play_prayer,
            trigger="date",
            run_date=when,
            args=[cfg, name, project_root],
            id=f"{name}-{when.date().isoformat()}",
            replace_existing=True,
        )
        log.info("Scheduled %s at %s", name, when.strftime("%H:%M %Z"))


def daily_refresh(scheduler: BlockingScheduler, cfg: Config, project_root: Path) -> None:
    log.info("Daily refresh: rescheduling prayers")
    schedule_today(scheduler, cfg, project_root)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main() -> None:
    project_root = Path(__file__).resolve().parent
    cfg = Config.load(project_root / "config.yaml")

    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    start_http_server(cfg.http_host, cfg.http_port, project_root)

    web_ui.init(cfg, project_root / "config.yaml", compute_prayer_times)
    web_ui.start(cfg.http_host, cfg.web_port)

    tz = pytz.timezone(cfg.timezone)
    scheduler = BlockingScheduler(timezone=tz)

    # Reschedule every day at 00:01 local time
    scheduler.add_job(
        daily_refresh,
        trigger="cron",
        hour=0, minute=1,
        args=[scheduler, cfg, project_root],
        id="daily-refresh",
    )

    schedule_today(scheduler, cfg, project_root)

    log.info("athan-pi started. Press Ctrl+C to exit.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Shutting down.")


if __name__ == "__main__":
    main()
