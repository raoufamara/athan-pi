"""List Cast devices on the LAN — useful for finding your Nest Mini's name."""

import pychromecast


def main() -> None:
    print("Searching for Cast devices on the network…")
    chromecasts, browser = pychromecast.get_chromecasts(timeout=10)
    try:
        if not chromecasts:
            print("No devices found. Make sure the Pi and the speaker are on the same Wi-Fi.")
            return
        print(f"Found {len(chromecasts)} device(s):\n")
        for cc in chromecasts:
            print(f"  • {cc.name!r}  (model={cc.model_name}, host={cc.cast_info.host})")
    finally:
        pychromecast.discovery.stop_discovery(browser)


if __name__ == "__main__":
    main()
