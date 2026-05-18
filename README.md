# athan-pi

Automated Islamic prayer call (athan) playback on a Google Nest / Chromecast speaker, driven by a Raspberry Pi.

The Pi computes the five daily prayer times for your location, then casts an athan audio file to your Nest Mini (or any Google Cast device) at each prayer time.

## How it works

```
┌──────────────────┐         ┌──────────────────┐
│   Raspberry Pi   │         │   Nest Mini      │
│                  │         │                  │
│  ┌────────────┐  │  cast   │  ┌────────────┐  │
│  │ scheduler  │──┼─────────┼─▶│  speaker   │  │
│  └────────────┘  │  (LAN)  │  └────────────┘  │
│  ┌────────────┐  │         │                  │
│  │ http server│  │◀────────┼── fetches mp3    │
│  └────────────┘  │         │                  │
└──────────────────┘         └──────────────────┘
```

1. A Python service runs continuously on the Pi (managed by `systemd`).
2. Each midnight it recomputes the day's five prayer times for the configured location.
3. It schedules five jobs via `APScheduler`.
4. At each prayer time, it discovers the Nest Mini on the LAN and casts the athan MP3 served by a small local HTTP server.

No cloud account required — everything runs on your local network.

## Hardware

- Raspberry Pi (any Wi-Fi capable model; Pi Zero 2 W is plenty)
- Google Nest Mini (or any Chromecast / Cast-enabled speaker)
- Both on the same Wi-Fi network

## Setup

### 1. Get the code on the Pi

```bash
git clone https://github.com/<you>/athan-pi.git
cd athan-pi
```

### 2. Run the installer

```bash
./scripts/install.sh
```

This will:
- install system dependencies (`python3-venv`, `libnss-mdns`, `avahi-utils`)
- create a Python virtualenv at `.venv/` and install pip dependencies
- copy `config.example.yaml` → `config.yaml`
- install the `athan-pi.service` systemd unit (not started yet)

### 3. Add an athan MP3

Audio files are not bundled with the repo (license/size). Drop your own MP3
into `audio/`:

```bash
# Either copy from your computer
scp athan.mp3 user@pi:~/athan-pi/audio/

# Or download directly on the Pi
cd ~/athan-pi/audio
wget -O athan.mp3 "<your-athan-url>"
```

You can also keep a separate softer recording for Fajr as `audio/athan_fajr.mp3`.

**Tip — trim leading silence:**

```bash
sudo apt install ffmpeg
ffmpeg -ss 3 -i athan.mp3 -c copy athan_trimmed.mp3 && mv athan_trimmed.mp3 athan.mp3
```

### 4. Find your speaker's name

```bash
.venv/bin/python scripts/discover_speakers.py
```

You'll see something like:

```
  • 'Bedroom speaker'  (model=Google Nest Mini, host=192.168.0.50)
```

### 5. Edit the config

```bash
nano config.yaml
```

Set at least:
- `location.latitude` / `location.longitude` / `location.timezone`
- `speaker.name` (exact match from step 4 — quote it if it contains spaces or emoji)

### 6. Verify computed prayer times

```bash
.venv/bin/python scripts/show_times.py
```

```
Prayer times for 2026-05-18 at (45.5019, -73.5674) [America/Toronto]
Method: ISNA, Asr: Standard

  fajr     03:26 EDT  ✓
  dhuhr    12:51 EDT  ✓
  asr      16:55 EDT  ✓
  maghrib  20:43 EDT  ✓
  isha     21:59 EDT  ✓
```

### 7. Test playback once

```bash
.venv/bin/python scripts/test_play.py dhuhr
```

The athan should play on your speaker within a few seconds.

### 8. Enable the service

```bash
sudo systemctl enable --now athan-pi
sudo systemctl status athan-pi
```

Done — the athan will now play automatically at every enabled prayer time, every day.

## Daily operations

```bash
# Live logs
journalctl -u athan-pi -f

# After editing config.yaml
sudo systemctl restart athan-pi

# Stop / start
sudo systemctl stop athan-pi
sudo systemctl start athan-pi

# Check today's schedule
journalctl -u athan-pi --since today | grep -i scheduled
```

## Configuration reference

All settings live in `config.yaml`. Key fields:

| Field | Description |
| --- | --- |
| `location.latitude` / `location.longitude` | Your coordinates |
| `location.timezone` | IANA timezone (e.g. `America/Toronto`) |
| `calculation_method` | Prayer time method (default: `ISNA` for North America) |
| `asr_method` | `Standard` (Shafi'i/Maliki/Hanbali) or `Hanafi` |
| `speaker.name` | Friendly name of your Nest Mini in the Google Home app |
| `speaker.default_volume` | Fallback volume 0.0 – 1.0 |
| `prayers.<name>.enabled` | Toggle individual prayers on/off |
| `prayers.<name>.audio` | Path to the athan MP3 to use |
| `prayers.<name>.volume` | Per-prayer volume override (or `null` for default) |

Fajr commonly uses a softer athan and lower volume — set `prayers.fajr.audio`
and `prayers.fajr.volume` independently.

### Volume notes

- Range is `0.0` (mute) to `1.0` (max). On a Nest Mini, `0.5` is comfortable
  room volume; `0.25` is quiet enough for early Fajr.
- The athan plays at the configured volume, and the speaker stays at that
  volume after playback. If you were listening to music at a different level,
  it will resume at the athan's volume.

## Helper scripts

| Script | What it does |
| --- | --- |
| `scripts/install.sh` | One-time install (apt + venv + systemd) |
| `scripts/discover_speakers.py` | List Cast devices visible on the LAN |
| `scripts/show_times.py` | Print today's computed prayer times |
| `scripts/test_play.py <prayer>` | Cast one athan immediately for testing |

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `discover_speakers.py` finds nothing | Pi and speaker on different Wi-Fi networks (e.g. guest SSID, 2.4 vs 5 GHz isolated) |
| Speaker found but `test_play.py` is silent | Volume too low — increase `default_volume` or per-prayer `volume` |
| `Audio file missing` in logs | MP3 not in `audio/` or filename doesn't match `config.yaml` |
| Plays correctly via `test_play.py` but not on schedule | Wrong `timezone` in config, or service not running (`systemctl status athan-pi`) |
| `ModuleNotFoundError: No module named 'pychromecast'` | Running with system Python instead of `.venv/bin/python` |

## Roadmap

- [x] Core scheduling + casting
- [ ] Web UI for toggles, volume, manual test
- [ ] Speaker group support
- [ ] Optional du'a chained after athan
- [ ] Pre-prayer notification (Telegram / ntfy)
- [ ] Restore previous speaker volume after playback
- [ ] Docker image

## License

MIT — see [LICENSE](LICENSE).
