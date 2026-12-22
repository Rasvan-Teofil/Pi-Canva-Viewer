#!/usr/bin/env bash
# ICF Space Screen client installer (Raspberry Pi OS Bookworm/Trixie, Wayland/labwc). Idempotent.
#   curl -fsSL https://raw.githubusercontent.com/Rasvan-Teofil/Pi-Canva-Viewer/v2/content-hub/client/install.sh | bash
#   ... | HUB_URL=http://<hub-ip>:8080 DEVICE_NAME=church-space-1 DEVICE_ROOM=Foyer PAIRING_SECRET=<secret> bash
set -euo pipefail

REPO="${REPO:-https://github.com/Rasvan-Teofil/Pi-Canva-Viewer.git}"
BRANCH="${BRANCH:-v2/content-hub}"
BASE="$HOME/space-screen"
CONF="$HOME/.config/space-screen"
ask() { # var prompt default
  local cur="${!1:-}"
  if [ -z "$cur" ] && [ -r /dev/tty ]; then read -r -p "$2 [$3]: " cur </dev/tty || true; fi
  printf -v "$1" '%s' "${cur:-$3}"
}

ask HUB_URL "Hub URL" "http://192.168.178.10:8080"
ask DEVICE_NAME "Device name" "$(hostname)"
ask DEVICE_ROOM "Room" ""
PAIRING_SECRET="${PAIRING_SECRET:-}"
[ -z "$PAIRING_SECRET" ] && [ -r /dev/tty ] && { read -r -s -p "Pairing secret (empty if none): " PAIRING_SECRET </dev/tty || true; echo; }

echo "==> Packages"
CHROMIUM=chromium; apt-cache show chromium >/dev/null 2>&1 || CHROMIUM=chromium-browser
sudo apt-get update -q
sudo apt-get install -y -q git curl python3 python3-venv cec-utils libcec6 cron grim scrot "$CHROMIUM" || \
  sudo apt-get install -y -q git curl python3 python3-venv cec-utils cron grim scrot "$CHROMIUM"

echo "==> Code"
if [ -d "$BASE/.git" ]; then git -C "$BASE" fetch -q origin "$BRANCH" && git -C "$BASE" checkout -q "$BRANCH" && git -C "$BASE" reset -q --hard "origin/$BRANCH"
else git clone -q --depth 1 -b "$BRANCH" "$REPO" "$BASE"; fi
python3 -m venv "$BASE/venv"
"$BASE/venv/bin/pip" install -q -r "$BASE/client/requirements.txt"

echo "==> Config"
mkdir -p "$CONF" "$HOME/.config/pi-screen/fonts"
HUB_URL="$HUB_URL" DEVICE_NAME="$DEVICE_NAME" DEVICE_ROOM="$DEVICE_ROOM" PAIRING_SECRET="$PAIRING_SECRET" \
  python3 - "$CONF/client.json" <<'PY'
import json, os, sys, uuid
p = sys.argv[1]
c = json.load(open(p)) if os.path.exists(p) else {}
c.setdefault("device_id", str(uuid.uuid4())); c.setdefault("token", "")
c.update(hub_url=os.environ["HUB_URL"].rstrip("/"), device_name=os.environ["DEVICE_NAME"], room=os.environ["DEVICE_ROOM"])
if os.environ["PAIRING_SECRET"]: c["pairing_secret"] = os.environ["PAIRING_SECRET"]
c.setdefault("pairing_secret", "")
json.dump(c, open(p, "w"), indent=2); os.chmod(p, 0o600)
PY

echo "==> Services"
mkdir -p "$HOME/.config/systemd/user" "$HOME/.config/labwc"
install -m 644 "$BASE/client/systemd/space-screen-agent.service" "$HOME/.config/systemd/user/"
chmod +x "$BASE/client/systemd/kiosk.sh" "$BASE/client/systemd/hide-cursor.sh"
"$BASE/client/systemd/hide-cursor.sh"
AUTO="$HOME/.config/labwc/autostart"
touch "$AUTO"
grep -q "space-screen/client/systemd/kiosk.sh" "$AUTO" || echo "$BASE/client/systemd/kiosk.sh &" >> "$AUTO"
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable space-screen-agent.service
systemctl --user restart space-screen-agent.service

echo "Done. Approve this device in the Hub UI ($HUB_URL). Logs: journalctl --user -u space-screen-agent -f"
echo "Reboot to start the kiosk: sudo reboot"
