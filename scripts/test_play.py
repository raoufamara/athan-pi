"""Trigger a single prayer manually — handy for testing volume/audio without waiting."""

import argparse
import sys
from pathlib import Path

# Make the project root importable regardless of where this script is run from.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from athan_pi import Config, play_prayer, start_http_server, PRAYER_NAMES  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Play one athan now (for testing).")
    parser.add_argument("prayer", choices=PRAYER_NAMES)
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    cfg = Config.load(project_root / "config.yaml")

    import logging
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    try:
        start_http_server(cfg.http_host, cfg.http_port, project_root)
    except OSError:
        pass  # service already running and serving audio on this port
    play_prayer(cfg, args.prayer, project_root)

    # Give the Cast device a moment to fetch the file
    import time
    time.sleep(2)


if __name__ == "__main__":
    main()
