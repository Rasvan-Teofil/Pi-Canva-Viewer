#!/bin/sh
# Chromium kiosk pointing at the local agent; waits for it to come up.
until curl -fs http://127.0.0.1:8787/api/state >/dev/null; do sleep 1; done
BIN=$(command -v chromium-browser || command -v chromium)
PROFILE_DIR="${PROFILE_DIR:-$HOME/.config/chromium}"
# Disable Google Translate in the profile on every start (reboot-proof, no sudo).
mkdir -p "$PROFILE_DIR/Default"
python3 - "$PROFILE_DIR/Default/Preferences" <<'PY' || true
import json, sys, os
p = sys.argv[1]
try:
    prefs = json.load(open(p)) if os.path.exists(p) else {}
except Exception:
    prefs = {}
prefs["translate"] = {"enabled": False}
prefs["translate_blocked_languages"] = ["de", "en"]
prefs.setdefault("intl", {})["accept_languages"] = "de-DE,de,en"
prefs.setdefault("profile", {})["exit_type"] = "Normal"
json.dump(prefs, open(p, "w"))
PY
exec "$BIN" --kiosk --noerrdialogs --disable-infobars --no-first-run --disable-session-crashed-bubble \
  --autoplay-policy=no-user-gesture-required --ozone-platform=wayland --check-for-update-interval=31536000 \
  --user-data-dir="$PROFILE_DIR" --password-store=basic \
  --disable-translate --disable-features=Translate,TranslateUI --lang=de --accept-lang=de-DE,de \
  http://127.0.0.1:8787
