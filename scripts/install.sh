#!/usr/bin/env bash
# Install athan-pi on a Raspberry Pi.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="athan-pi"

echo "==> Installing system dependencies"
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip libnss-mdns avahi-utils

echo "==> Creating Python virtualenv"
python3 -m venv "$PROJECT_DIR/.venv"
"$PROJECT_DIR/.venv/bin/pip" install --upgrade pip
"$PROJECT_DIR/.venv/bin/pip" install -r "$PROJECT_DIR/requirements.txt"

if [ ! -f "$PROJECT_DIR/config.yaml" ]; then
  echo "==> Creating config.yaml from example"
  cp "$PROJECT_DIR/config.example.yaml" "$PROJECT_DIR/config.yaml"
  echo "    Edit $PROJECT_DIR/config.yaml before starting the service."
fi

echo "==> Installing systemd unit"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
sudo tee "$SERVICE_FILE" > /dev/null <<EOF
[Unit]
Description=athan-pi — automatic athan player for Google Cast speakers
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$PROJECT_DIR
ExecStart=$PROJECT_DIR/.venv/bin/python $PROJECT_DIR/athan_pi.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
echo
echo "Done. Next steps:"
echo "  1. Drop your athan audio files into $PROJECT_DIR/audio/"
echo "  2. Edit $PROJECT_DIR/config.yaml"
echo "  3. Find your speaker name:  $PROJECT_DIR/.venv/bin/python scripts/discover_speakers.py"
echo "  4. Test:  $PROJECT_DIR/.venv/bin/python scripts/test_play.py dhuhr"
echo "  5. Enable service:  sudo systemctl enable --now $SERVICE_NAME"
