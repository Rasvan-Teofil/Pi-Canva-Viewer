# ICF Space Screen Hub v2 – Spezifikation

> Status: Entwurf zur Implementierung · Branch `v2/content-hub` · v1 archiviert als Tag `v1-legacy` / Branch `legacy/v1`

## 1. Zielbild & Grundentscheidungen

- **Hub-and-Spoke:** ein zentraler Master (Content Hub), beliebig viele Pi-Clients.
- **Master:** Docker-Container auf dem Linux-MacBook im Space, im LAN per IP erreichbar (`http://<hub-ip>:8080`).
- **Clients:** Standard Raspberry Pi OS (Bookworm/Trixie, Wayland/labwc) + Einzeiler-Install-Skript. Kein eigenes OS.
- **Wiedergabe:** einheitlich im Chromium-Kiosk (HTML5-Video, Bilder, Canva, Web-Embeds, Tagesvers).
- **Echtzeit:** Push per WebSocket, Änderung → Anzeige **< 2 s**.
- **Cache:** jeder Pi cacht Medien lokal (SHA-256 Delta-Sync), läuft offline weiter.
- **Konfiguration nur im Hub:** Playlists, Zeitpläne, Labels – kein Source-Code-Edit, kein SSH nötig.
- **Repo:** v1 archiviert (`v1-legacy`, `legacy/v1`), Neustart auf `v2/content-hub`.

## 2. Systemarchitektur & Datenfluss

```mermaid
flowchart LR
  subgraph Hub["Content Hub (Docker, Linux-MacBook)"]
    UI["Web-UI (React + Vite)"]
    API["FastAPI (REST + WebSocket)"]
    DB[("SQLite ./data/db")]
    MED[("Media ./data/media")]
    UI --> API
    API --> DB
    API --> MED
  end
  subgraph Pi["Raspberry Pi (n Stück)"]
    AG["space-screen-agent (systemd, Python)"]
    CA[("Cache ~/.local/share/space-screen/cache")]
    HS["Lokaler HTTP 127.0.0.1:8787"]
    KI["Chromium Kiosk"]
    CEC["HDMI-CEC (cec-ctl)"]
    AG --> CA
    AG --> HS
    HS --> KI
    AG --> CEC
  end
  Admin["Admin-Browser im LAN"] --> UI
  AG <-->|"WS /ws/device/{id}"| API
  AG -->|"GET /api/media/{id}/file"| API
  KI -->|"Canva / Notion / Looker / Bible.com"| Web(("Internet"))
  CEC --> TV["Samsung 65 Zoll TV"]
```

```mermaid
sequenceDiagram
  participant A as Admin (Web-UI)
  participant H as Hub (FastAPI)
  participant P as Pi-Agent
  participant K as Kiosk (Chromium)
  A->>H: POST /api/media (Upload)
  H->>H: SHA-256 berechnen, speichern
  A->>H: PUT /api/devices/{id}/config (Playlist)
  H-->>P: WS config_updated {version, items[]}
  P->>P: Hash-Diff gegen Cache
  P->>H: GET /api/media/{id}/file (nur fehlende)
  P->>P: Cache-Cleanup ungenutzter Dateien
  P-->>K: SSE lokal: playlist_changed
  K->>K: Preload + Wechsel ohne Weißblitz
  P-->>H: WS status {current_item, config_version}
  Note over A,K: Gesamtlatenz Ziel < 2 s (ohne große Video-Downloads)
```

## 3. Content-Typen & Kiosk-Player

| Typ | Quelle | Offline | Parameter |
|---|---|---|---|
| `image` | Upload JPG/PNG/WebP | ja (Cache) | `duration_s`, `fit` (contain/cover), `bg_color` |
| `video` | Upload MP4/WebM (H.264) | ja (Cache) | `duration_s` oder `until_end`; `<video autoplay muted loop playsinline>` |
| `canva` | Canva Embed-/Präsentations-URL | nein | `url`, `label`, `reload_min`, `duration_s` |
| `web_embed` | Notion, Looker, beliebige URL | nein | `url`, `label`, `zoom` (z. B. 1.6), `reload_min`, `duration_s` |
| `verse_board` | ICF Tagesvers-Dashboard (v1-Stil) | Template ja, Vers online | `label`, `duration_s`; Vers von Bible.com (VOTD), Fallback: letzter Vers |

**Fonts:** Flama (lizenziert) nur lokal unter `~/.config/pi-screen/fonts` – **nie im Repo** (`*.otf`/`*.ttf` in `.gitignore`). Lizenzfreien Fallback-Font definieren.

**Player-Anforderungen**
- Eine Single-Page (`client/player/`), ausgeliefert vom lokalen Agent auf `127.0.0.1:8787`.
- Pill-Navigation unten links (runde Tags mit Labels), **Auto-Hide** nach `nav_hide_s` (Standard 3 s), erscheint bei View-Wechsel.
- Preloading des nächsten Items; Crossfade, **kein weißer Blitz** (schwarzer Hintergrund, iframe erst nach `load` einblenden).
- Web-Embeds: überlagertes Rendering (gestapelte iframes, Sichtbarkeit per `z-index`/`visibility`), **kein** Laden mit `opacity:0` (sonst bleiben Notion-Spalten leer).
- Zoom für Embeds via CSS `transform: scale()` mit kompensierter Breite/Höhe.
- Rotation gemäß Playlist; manueller Wechsel per Hub-Befehl.

## 4. Master: Content Hub (Docker)

**Stack**
- Backend: FastAPI (Python 3.12), Uvicorn, SQLModel (SQLAlchemy) auf SQLite.
- Frontend: React + Vite (TypeScript), statisches Bundle vom selben Container ausgeliefert.
- Ein Image, Multi-Stage-Build (Node-Build → Python-Runtime).

```yaml
# docker-compose.yml
services:
  hub:
    build: ./hub
    container_name: space-screen-hub
    restart: unless-stopped
    ports: ["8080:8080"]
    environment:
      TZ: Europe/Berlin
      ADMIN_TOKEN: ${ADMIN_TOKEN:-}
      PAIRING_SECRET: ${PAIRING_SECRET:-}
    volumes:
      - ./data/db:/app/data/db
      - ./data/media:/app/data/media
```

**Funktionen**
- **Geräte-Dashboard:** Name, Online/Offline, IP, letzter Heartbeat, aktueller View, Agent-Version, Live-Screenshot-Vorschau.
- **Auto-Discovery:** neue Pis melden sich selbst an → Status `pending` → Freischalten im UI.
- **Screen-Konfiguration:** Playlist per Drag & Drop, Item-Parameter, Nav-Auto-Hide, Start-View.
- **Quick-Push:** Bild/Link direkt auf ein oder alle Geräte (temporär oder dauerhaft).
- **TV-Zeitplan (HDMI-CEC):** An/Aus-Zeit + Wochentage pro Gerät.
- **Live-Steuerung:** TV an/aus, View wechseln, Reload, Reboot, Screenshot anfordern.
- **Mediathek:** zentraler Upload, SHA-256-Hash, Größe, MIME, Thumbnail, Verwendung in Playlists.

## 5. Client: Raspberry Pi Agent

**Installation**
```bash
curl -fsSL https://raw.githubusercontent.com/Rasvan-Teofil/Pi-Canva-Viewer/v2/content-hub/client/install.sh | bash
# nicht-interaktiv:
curl -fsSL .../client/install.sh | HUB_URL=http://<hub-ip>:8080 DEVICE_NAME=church-space-1 PAIRING_SECRET=<secret> bash
```
- Fragt Hub-URL + Gerätenamen ab (oder Env), generiert feste Device-ID (UUID) in `~/.config/space-screen/device.json`.
- Installiert Abhängigkeiten (`chromium`, `grim`, `cec-utils`, `python3-venv`), venv, systemd-User-Service, labwc-Autostart für Kiosk.
- Idempotent: erneutes Ausführen = Update.

**Agent (Python, systemd)**
- WebSocket zum Hub mit Auto-Reconnect (Backoff 1–30 s), Heartbeat alle 15 s.
- Cache `~/.local/share/space-screen/cache`: Dateiname = SHA-256; Delta-Sync, Cleanup nicht referenzierter Dateien.
- Lokaler HTTP-Server `127.0.0.1:8787`: Player, `/playlist.json`, `/cache/<sha>`, `/events` (SSE an Player).
- HDMI-CEC: Zeitplan lokal ausgeführt (interner Scheduler oder Cron aus Hub-Config), Sofortbefehle via `cec-ctl`.
- Screenshot: `grim -s 0.5` (Wayland) → Upload `POST /api/devices/{id}/screenshot`.
- Offline-Resilienz: letzte Config in `~/.config/space-screen/config.json`, Player + Cache laufen ohne Hub weiter.
- Logging: journald (`journalctl --user -u space-screen-agent`).

## 6. Datenmodell (SQLite) & API

**devices**
| Spalte | Typ | Hinweis |
|---|---|---|
| id | TEXT PK | UUID vom Client |
| name | TEXT | |
| status | TEXT | pending / approved / disabled |
| token_hash | TEXT | Device-Token nach Pairing |
| ip | TEXT | |
| last_seen | DATETIME | |
| current_item_id | INTEGER NULL | FK playlist_items |
| config_version | INTEGER | +1 bei jeder Änderung |
| agent_version | TEXT | |
| nav_hide_s | INTEGER | Standard 3 |
| screenshot_path | TEXT NULL | |
| created_at | DATETIME | |

**playlist_items**
| Spalte | Typ | Hinweis |
|---|---|---|
| id | INTEGER PK | |
| device_id | TEXT FK | |
| position | INTEGER | Reihenfolge |
| type | TEXT | image / video / canva / web_embed / verse_board |
| label | TEXT | Pill-Text |
| media_id | INTEGER NULL | FK media_assets |
| url | TEXT NULL | |
| duration_s | INTEGER NULL | NULL = bis Ende (Video) |
| options | JSON | fit, bg_color, zoom, reload_min … |
| enabled | BOOLEAN | |

**media_assets**
| Spalte | Typ |
|---|---|
| id | INTEGER PK |
| filename | TEXT |
| mime | TEXT |
| size_bytes | INTEGER |
| sha256 | TEXT UNIQUE |
| width / height | INTEGER NULL |
| duration_s | REAL NULL |
| created_at | DATETIME |

**schedules**
| Spalte | Typ | Hinweis |
|---|---|---|
| id | INTEGER PK | |
| device_id | TEXT FK | |
| tv_on | TEXT | "07:30" |
| tv_off | TEXT | "21:00" |
| days | TEXT | "1-5" (ISO, Mo=1) |
| enabled | BOOLEAN | |

**REST**
| Methode | Pfad | Zweck |
|---|---|---|
| GET | /api/devices | Liste inkl. Status |
| POST | /api/devices/register | Anmeldung Pi (Pairing-Secret) |
| PATCH | /api/devices/{id} | Name, Freischaltung |
| GET/PUT | /api/devices/{id}/config | Playlist + Schedule + Optionen |
| POST | /api/devices/{id}/command | tv_on, tv_off, goto, reload, reboot, screenshot |
| GET/POST | /api/devices/{id}/screenshot | abrufen / hochladen |
| GET/POST | /api/media | Liste / Upload (multipart) |
| DELETE | /api/media/{id} | löschen (nur unbenutzt) |
| GET | /api/media/{id}/file | Datei (ETag = sha256) |

**WebSocket** `/ws/device/{id}`
```json
{"type":"config_updated","version":12,"config":{"items":[],"schedule":{},"nav_hide_s":3}}
{"type":"command","id":"c-81","action":"goto","args":{"item_id":4}}
{"type":"heartbeat","ts":"2026-12-21T19:30:00+01:00","uptime_s":3600}
{"type":"status","config_version":12,"current_item_id":4,"tv":"on","cache_ok":true,"ip":"192.168.178.106"}
```
- Hub → Pi: `config_updated`, `command`; Pi → Hub: `heartbeat`, `status`, `command_result`.

## 7. Sicherheit & Betrieb

- Reiner LAN-Betrieb, keine Cloud-Abhängigkeit (außer Online-Content selbst).
- Optional `ADMIN_TOKEN` für Web-UI/REST.
- `PAIRING_SECRET` für Registrierung neuer Pis; danach Device-Token pro Gerät.
- Keine Passwörter/Secrets im Repo; `.env` ignoriert.
- Backup: Ordner `./data` sichern.
- Updates: Hub `docker compose up -d --build`; Client: Install-Skript erneut ausführen.

## 8. Ziel-Ordnerstruktur & Meilensteine

```
.
├── SPEC.md
├── README.md
├── docker-compose.yml
├── hub/
│   ├── Dockerfile
│   ├── backend/        # FastAPI, SQLModel, WS-Manager
│   └── frontend/       # React + Vite
└── client/
    ├── install.sh
    ├── agent/          # Python-Agent (WS, Cache, CEC, Screenshot)
    ├── player/         # Kiosk-Player (HTML/JS/CSS, verse_board-Template)
    └── systemd/        # Service-Units, labwc-Autostart
```

| Phase | Inhalt | Ergebnis |
|---|---|---|
| 1 | Hub-Backend: Modelle, REST, WS, Media-Upload, docker-compose | Hub läuft im Container, API testbar |
| 2 | Client-Agent + Player + install.sh: Registrierung, Cache-Sync, image/video/canva/web_embed | Pi zeigt Hub-Playlist < 2 s nach Änderung |
| 3 | Hub-UI: Geräte-Dashboard, Playlist-Editor, Mediathek, Quick-Push, Live-Steuerung | Komplett ohne Code bedienbar |
| 4 | verse_board, HDMI-CEC-Zeitplan, Screenshots, Auth/Pairing, Offline-Tests | Ablösung v1 auf allen Pis |
