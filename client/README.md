# Space Screen Client (Raspberry Pi)

Agent (Python, asyncio) + HTML5 kiosk player. Raspberry Pi OS Bookworm/Trixie with Wayland/labwc.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/Rasvan-Teofil/Pi-Canva-Viewer/v2/content-hub/client/install.sh | bash
# non-interactive
curl -fsSL https://raw.githubusercontent.com/Rasvan-Teofil/Pi-Canva-Viewer/v2/content-hub/client/install.sh | \
  HUB_URL=http://<hub-ip>:8080 DEVICE_NAME=church-space-1 DEVICE_ROOM=Foyer PAIRING_SECRET=<secret> bash
```

Re-running updates the code and keeps `device_id`/`token`. The device registers as `pending`; approve it in the Hub UI.

## Files

| Path | Purpose |
|---|---|
| `~/.config/space-screen/client.json` | `hub_url, device_id, device_name, room, token, pairing_secret` (mode 600) |
| `~/.config/space-screen/config.json` | last valid hub config (offline start) |
| `~/.local/share/space-screen/cache/` | media by SHA-256 |
| `~/.config/pi-screen/fonts/` | optional licensed Flama font (never committed) |

Local server `127.0.0.1:8787`: `/` player, `/api/state`, `/events` (SSE), `/cache/<sha>`, `/fonts/<name>`, `/api/verse`.
HDMI-CEC schedule is written to the user crontab (lines tagged `# space-screen-cec`).

## Troubleshooting

```bash
journalctl --user -u space-screen-agent -f      # agent logs
systemctl --user restart space-screen-agent
curl -s http://127.0.0.1:8787/api/state | head -c 400
curl -N http://127.0.0.1:8787/events            # live events
crontab -l | grep space-screen-cec               # CEC schedule
cec-ctl --tv --image-view-on; cec-ctl --tv --standby   # manual CEC test (needs /dev/cec0)
XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 grim /tmp/s.png   # screenshot test
```

Registration rejected (403): wrong `pairing_secret`; edit `client.json` and restart. Hub reset: the agent re-registers automatically.

## Dev

```bash
pip install -r requirements-dev.txt && pytest
```
