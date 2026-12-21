#!/bin/sh
# Chromium kiosk pointing at the local agent; waits for it to come up.
until curl -fs http://127.0.0.1:8787/api/state >/dev/null; do sleep 1; done
BIN=$(command -v chromium-browser || command -v chromium)
exec "$BIN" --kiosk --noerrdialogs --disable-infobars --no-first-run --disable-session-crashed-bubble \
  --autoplay-policy=no-user-gesture-required --ozone-platform=wayland --check-for-update-interval=31536000 \
  --password-store=basic --disable-features=Translate --lang=de \
  http://127.0.0.1:8787
