# audio

Drop your athan MP3 files here. They are gitignored so the repo stays light.

Suggested filenames (referenced by `config.example.yaml`):

- `athan.mp3`        — main athan, used for Dhuhr / Asr / Maghrib / Isha
- `athan_fajr.mp3`   — softer Fajr athan (with *as-salatu khayrun min an-nawm*)

Any path under this directory works — just point `prayers.<name>.audio` at it
in `config.yaml`.

## Where to find athan recordings

Many free recordings are available online (e.g. archive.org, islamcan.com,
or the Saudi/Makkah/Madinah official MP3s). Make sure the file is a plain MP3
that your Chromecast can stream (no DRM).
