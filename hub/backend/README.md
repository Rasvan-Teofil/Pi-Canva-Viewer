# Hub-Backend (Phase 1)

- FastAPI + SQLAlchemy 2 + SQLite (WAL), REST + WebSocket `/ws/device/{id}`
- API-Doku live: `http://<hub-ip>:8080/docs`

## Env
- `DATA_DIR` (Default `/app/data`) → `db/hub.db`, `media/`, `screenshots/`
- `ADMIN_TOKEN` (Alias `ADMIN_PASSWORD`): leer = offen im LAN, sonst `Authorization: Bearer <token>` oder `X-Admin-Token`
- `PAIRING_SECRET`: leer = jeder Pi darf sich registrieren (Status `pending`)
- `MAX_UPLOAD_MB` (Default 200), `TZ` (Europe/Berlin)

## Lokal
```bash
cd hub/backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q
DATA_DIR=./data .venv/bin/uvicorn app.main:app --port 8080
```

## Docker
```bash
docker compose up -d --build   # im Repo-Root
```

## Ergänzungen zur SPEC
- `switch_view` = Alias für `goto`; `payload` = Alias für `args`
- `GET /api/devices/{id}/command/{cmd_id}` → Status/`command_result`
- `GET /api/devices/{id}/config` auch mit Device-Token (Pi)
- Media-Download: Admin-Token **oder** Device-Token (Header oder `?token=`)
- Extra-Spalten `devices.room`, `devices.rotation_enabled`
