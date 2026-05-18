"""Print today's computed prayer times — useful for verifying config + calc method."""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from athan_pi import Config, compute_prayer_times  # noqa: E402


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    cfg = Config.load(project_root / "config.yaml")
    times = compute_prayer_times(cfg, date.today())

    print(f"Prayer times for {date.today().isoformat()} "
          f"at ({cfg.latitude}, {cfg.longitude}) [{cfg.timezone}]")
    print(f"Method: {cfg.calc_method}, Asr: {cfg.asr_method}\n")

    for name, when in times.items():
        enabled = cfg.prayers[name].enabled
        marker = "✓" if enabled else "✗ (disabled)"
        print(f"  {name:8s} {when.strftime('%H:%M %Z')}  {marker}")


if __name__ == "__main__":
    main()
