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

## Quick start

```bash
git clone https://github.com/<you>/athan-pi.git
cd athan-pi
cp config.example.yaml config.yaml
# edit config.yaml: set location, speaker name, etc.
./scripts/install.sh
```

Then drop your athan audio files into `audio/` (see `audio/README.md`) and start the service:

```bash
sudo systemctl enable --now athan-pi
```

## Configuration

All settings live in `config.yaml`. Key fields:

| Field | Description |
| --- | --- |
| `location.latitude` / `location.longitude` | Your coordinates |
| `location.timezone` | IANA timezone (e.g. `America/Toronto`) |
| `calculation_method` | Prayer time method (default: `ISNA` for North America) |
| `speaker.name` | Friendly name of your Nest Mini in the Google Home app |
| `prayers.<name>.enabled` | Toggle individual prayers on/off |
| `prayers.<name>.audio` | Path to the athan MP3 to use |
| `prayers.<name>.volume` | Cast volume 0.0 – 1.0 |

Fajr commonly uses a softer athan and lower volume — you can set `prayers.fajr.audio` and `prayers.fajr.volume` independently.

## Roadmap

- [ ] Core scheduling + casting
- [ ] Web UI for toggles, volume, manual test
- [ ] Speaker group support
- [ ] Optional du'a chained after athan
- [ ] Pre-prayer notification (Telegram / ntfy)
- [ ] Docker image

## License

MIT — see [LICENSE](LICENSE).
