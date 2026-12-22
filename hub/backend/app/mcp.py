"""MCP server (Streamable HTTP, stateless JSON-RPC 2.0) for local AI clients.

Mounted at POST /mcp. Auth: Bearer MCP_TOKEN (fallback ADMIN_TOKEN; open if both empty).
Deliberately no delete/approve tools.
"""
import asyncio
import hashlib
import json
import os
import secrets
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select

from . import __version__
from .models import ContentSchedule, Device, MediaAsset, Playlist, PlaylistEntry, Schedule, utcnow
from .transcode import MediaError

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
ITEM_TYPES = ["image", "video", "canva", "web_embed", "verse_board"]
SAFE_COMMANDS = ["reload", "screenshot", "tv_on", "tv_off"]
MAX_URL_MB = 100
URL_TIMEOUT = 30
VIDEO_WAIT_S = int(os.getenv("MCP_VIDEO_WAIT_S", "180"))  # so lange wartet upload_media_from_url auf die Konvertierung

DEV = {"device_id_or_name": {"type": "string", "description": "Device-ID oder Name (case-insensitive), z. B. 'Lead-Team Space'"}}
ITEM_PROPS = {
    "type": {"type": "string", "enum": ITEM_TYPES},
    "title": {"type": "string"},
    "url": {"type": "string", "description": "Pflicht für canva / web_embed"},
    "media_id": {"type": "integer", "description": "Pflicht für image / video (aus list_media / upload_media_from_url)"},
    "duration_sec": {"type": "integer", "minimum": 1},
    "zoom": {"type": "number", "minimum": 0.3},
    "background_image": {"type": "boolean", "description": "Nur verse_board: YouVersion-Tagesbild als Hintergrund (options.background_image)"},
    "enabled": {"type": "boolean"},
}


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


TOOLS = [
    ("list_devices", "Alle Screens mit Status, Online-Status, last_seen und Anzahl Playlist-Items.", _schema({}, [])),
    ("get_device", "Details eines Screens inkl. Playlist, Zeitplan und Screenshot-URL.", _schema(DEV, ["device_id_or_name"])),
    ("get_playlist", "Aktuelle Playlist eines Screens.", _schema(DEV, ["device_id_or_name"])),
    ("add_playlist_item", "Neuen Slide hinzufügen und sofort an den Pi pushen.",
     _schema({**DEV, **ITEM_PROPS, "position": {"type": "integer", "minimum": 0, "description": "0 = ganz vorne; leer = ans Ende"}},
             ["device_id_or_name", "type", "title"])),
    ("update_playlist_item", "Einzelnen Playlist-Eintrag ändern (nur übergebene Felder) und pushen.",
     _schema({**DEV, "item_id": {"type": "integer"}, **{k: v for k, v in ITEM_PROPS.items() if k != "type"},
              "position": {"type": "integer", "minimum": 0}}, ["device_id_or_name", "item_id"])),
    ("remove_playlist_item", "Playlist-Eintrag entfernen und pushen.",
     _schema({**DEV, "item_id": {"type": "integer"}}, ["device_id_or_name", "item_id"])),
    ("set_playlist", "Komplette Playlist ersetzen (z. B. Umsortieren) und pushen.",
     _schema({**DEV, "items": {"type": "array", "items": {"type": "object", "properties": ITEM_PROPS, "required": ["type"]}}},
             ["device_id_or_name", "items"])),
    ("list_playlists", "Alle wiederverwendbaren Playlists inkl. zugeordneter Screens.", _schema({}, [])),
    ("assign_playlist", "Eine wiederverwendbare Playlist als Standard-Playlist einem Screen zuweisen und pushen.",
     _schema({**DEV, "playlist_id_or_name": {"type": "string", "description": "Playlist-ID oder Name (case-insensitive)"}},
             ["device_id_or_name", "playlist_id_or_name"])),
    ("list_content_schedules", "Content-Zeitpläne (optional gefiltert nach Screen).",
     _schema({"device_id_or_name": DEV["device_id_or_name"]}, [])),
    ("set_content_schedule", "Neuen Content-Zeitplan für einen Screen anlegen (HH:MM, days z. B. '1-5' oder '7') und sofort auswerten.",
     _schema({**DEV, "playlist_id_or_name": {"type": "string"}, "days": {"type": "string"},
              "start_time": {"type": "string"}, "end_time": {"type": "string"},
              "label": {"type": "string"}, "priority": {"type": "integer"}, "enabled": {"type": "boolean"}},
             ["device_id_or_name", "playlist_id_or_name", "days", "start_time", "end_time"])),
    ("list_media", "Medien der Hub-Bibliothek.", _schema({}, [])),
    ("upload_media_from_url", f"Bild/Video (JPG, PNG, SVG, HEIF/HEIC, WebP, MP4, MOV, WebM, AVI; max {MAX_URL_MB} MB) von http(s)-URL in die Bibliothek laden. Videos werden automatisch in Pi-freundliches MP4 konvertiert.",
     _schema({"url": {"type": "string"}, "filename": {"type": "string"}}, ["url"])),
    ("get_schedule", "TV-Zeitplan eines Screens lesen.", _schema(DEV, ["device_id_or_name"])),
    ("set_schedule", "TV-Zeitplan setzen (HH:MM, days z. B. '1-5' oder '1,3,7', Mo=1) und pushen.",
     _schema({**DEV, "on_time": {"type": "string"}, "off_time": {"type": "string"}, "days": {"type": "string"},
              "enabled": {"type": "boolean"}}, ["device_id_or_name", "on_time", "off_time", "days"])),
    ("send_device_command", "Sicheres Kommando an einen Screen: reload, screenshot, tv_on, tv_off.",
     _schema({**DEV, "command": {"type": "string", "enum": SAFE_COMMANDS}}, ["device_id_or_name", "command"])),
]


class ToolError(Exception):
    pass


def build_router(settings, SessionLocal, manager, h: dict[str, Callable]) -> APIRouter:
    router = APIRouter()
    token = os.getenv("MCP_TOKEN") or settings.admin_token or ""
    device_out, config_out, push_config = h["device_out"], h["config_out"], h["push_config"]
    ingest_media = h["ingest_media"]
    ensure_default_playlist = h["ensure_default_playlist"]
    playlist_summary = h["playlist_summary"]
    content_schedule_out = h["content_schedule_out"]
    evaluate_and_push_device = h["evaluate_and_push_device"]
    push_playlist_to_affected = h["push_playlist_to_affected"]

    def find_device(db, key: str) -> Device:
        key = (key or "").strip()
        d = db.get(Device, key)
        if d is None:
            matches = db.scalars(select(Device).where(func.lower(Device.name) == key.lower())).all()
            if len(matches) > 1:
                raise ToolError(f"Name '{key}' ist mehrdeutig – bitte Device-ID nutzen")
            d = matches[0] if matches else None
        if d is None:
            names = [f"{x.name or '-'} ({x.id})" for x in db.scalars(select(Device))]
            raise ToolError(f"Screen '{key}' nicht gefunden. Verfügbar: {', '.join(names) or 'keine'}")
        return d

    def find_playlist(db, key: Any) -> Playlist:
        s = str(key or "").strip()
        pl = None
        if s.isdigit():
            pl = db.get(Playlist, int(s))
        if pl is None:
            matches = db.scalars(select(Playlist).where(func.lower(Playlist.name) == s.lower())).all()
            if len(matches) > 1:
                raise ToolError(f"Playlist '{s}' ist mehrdeutig – bitte Playlist-ID nutzen")
            pl = matches[0] if matches else None
        if pl is None:
            names = [f"{x.name} ({x.id})" for x in db.scalars(select(Playlist))]
            raise ToolError(f"Playlist '{s}' nicht gefunden. Verfügbar: {', '.join(names) or 'keine'}")
        return pl

    def validate(db, t: str, url, media_id):
        if t not in ITEM_TYPES:
            raise ToolError(f"type muss einer von {ITEM_TYPES} sein")
        if t in ("image", "video"):
            if media_id is None:
                raise ToolError("media_id erforderlich für image/video")
            m = db.get(MediaAsset, int(media_id))
            if m is None:
                raise ToolError(f"Medium {media_id} existiert nicht")
            if not m.mime.startswith(t):
                raise ToolError(f"Medium {media_id} ist kein {t}")
            if m.status == "processing":
                raise ToolError(f"Medium {media_id} wird noch konvertiert – bitte kurz warten")
            if m.status == "error":
                raise ToolError(f"Medium {media_id}: Konvertierung fehlgeschlagen ({m.error_message or 'Fehler'})")
        elif t in ("canva", "web_embed") and not url:
            raise ToolError("url erforderlich für canva/web_embed")

    def make_entry(db, a: dict) -> PlaylistEntry:
        t = a.get("type")
        validate(db, t, a.get("url"), a.get("media_id"))
        opts = {}
        if a.get("zoom") is not None and float(a["zoom"]) != 1.0:
            opts["zoom"] = float(a["zoom"])
        if t == "verse_board" and a.get("background_image"):
            opts["background_image"] = True
        return PlaylistEntry(
            type=t, label=a.get("title") or a.get("label") or "",
            url=a.get("url"), media_id=int(a["media_id"]) if t in ("image", "video") else None,
            duration_s=int(a.get("duration_sec") or 30), options=opts,
            enabled=bool(a.get("enabled", True)),
        )

    def renumber(entries: list[PlaylistEntry]):
        for i, it in enumerate(entries):
            it.position = i

    async def commit_push(db, d: Device, pl: Playlist | None = None) -> dict:
        if pl is not None:
            pl.updated_at = utcnow()
            db.commit()
            db.expire_all()
            pushed_ids = await push_playlist_to_affected(db, pl.id)
            db.refresh(d)
            pushed = d.id in pushed_ids
            if not pushed and d.status == "approved":
                pushed = await push_config(d, db)
            return {**config_out(d, db), "pushed": pushed, "device_id": d.id, "device_name": d.name}
        d.config_version += 1
        db.commit()
        db.refresh(d)
        pushed = await push_config(d, db)
        return {**config_out(d, db), "pushed": pushed, "device_id": d.id, "device_name": d.name}

    def sched(d):
        s = d.schedule
        return {"on_time": s.tv_on, "off_time": s.tv_off, "days": s.days, "enabled": s.enabled} if s else None

    async def call(name: str, a: dict) -> Any:
        with SessionLocal() as db:
            if name == "list_devices":
                return [{k: o[k] for k in ("id", "name", "room", "status", "online", "last_seen", "playlist_count",
                                           "active_playlist_name", "active_schedule_label")}
                        for o in (device_out(d, db) for d in db.scalars(select(Device).order_by(Device.name)))]
            if name == "list_playlists":
                return [playlist_summary(pl, db) for pl in db.scalars(select(Playlist).order_by(Playlist.name)).all()]
            if name == "list_content_schedules":
                q = select(ContentSchedule).order_by(ContentSchedule.device_id, ContentSchedule.start_time, ContentSchedule.id)
                if a.get("device_id_or_name"):
                    d = find_device(db, a["device_id_or_name"])
                    q = q.where(ContentSchedule.device_id == d.id)
                return [content_schedule_out(cs, db) for cs in db.scalars(q).all()]
            if name == "list_media":
                return [{"id": m.id, "filename": m.filename, "mime_type": m.mime, "status": m.status, "size_bytes": m.size_bytes, "url": f"/api/media/{m.id}/file"}
                        for m in db.scalars(select(MediaAsset).order_by(MediaAsset.created_at.desc()))]
            if name == "upload_media_from_url":
                return await upload_url(db, a.get("url", ""), a.get("filename"))
            d = find_device(db, a.get("device_id_or_name", ""))
            if name == "get_device":
                return {**device_out(d, db), "playlist": config_out(d, db)["items"], "schedule": sched(d),
                        "screenshot_url": f"/api/devices/{d.id}/screenshot"}
            if name == "get_playlist":
                return {"device_id": d.id, "device_name": d.name, "items": config_out(d, db)["items"]}
            if name == "assign_playlist":
                pl = find_playlist(db, a.get("playlist_id_or_name"))
                d.default_playlist_id = pl.id
                db.commit()
                pushed = await evaluate_and_push_device(db, d, force=True)
                return {"device_id": d.id, "device_name": d.name, "playlist_id": pl.id, "playlist_name": pl.name, "pushed": pushed}
            if name == "set_content_schedule":
                from .main import ContentScheduleIn
                pl = find_playlist(db, a.get("playlist_id_or_name"))
                try:
                    cs_in = ContentScheduleIn(
                        playlist_id=pl.id, label=a.get("label") or "", days=a.get("days", ""),
                        start_time=a.get("start_time", ""), end_time=a.get("end_time", ""),
                        priority=int(a.get("priority") or 0), enabled=bool(a.get("enabled", True)),
                    )
                except Exception as e:
                    raise ToolError(f"Ungültiger Content-Zeitplan: {e}")
                cs = ContentSchedule(device_id=d.id, **cs_in.model_dump())
                db.add(cs)
                db.commit()
                db.refresh(cs)
                pushed = await evaluate_and_push_device(db, d)
                db.refresh(cs)
                return {**content_schedule_out(cs, db), "pushed": pushed}
            if name == "get_schedule":
                return {"device_id": d.id, "device_name": d.name, "schedule": sched(d)}
            if name == "add_playlist_item":
                pl = ensure_default_playlist(db, d)
                it = make_entry(db, a)
                entries = list(pl.entries)
                pos = a.get("position")
                entries.insert(len(entries) if pos is None else max(0, min(int(pos), len(entries))), it)
                pl.entries.append(it)
                renumber(entries)
                return await commit_push(db, d, pl)
            if name in ("update_playlist_item", "remove_playlist_item"):
                pl = ensure_default_playlist(db, d)
                entries = list(pl.entries)
                it = next((x for x in entries if x.id == int(a.get("item_id", -1))), None)
                if it is None:
                    raise ToolError(f"Item {a.get('item_id')} gehört nicht zu '{d.name or d.id}'")
                if name == "remove_playlist_item":
                    entries.remove(it)
                    pl.entries.remove(it)
                else:
                    if "title" in a: it.label = a["title"] or ""
                    if "url" in a: it.url = a["url"]
                    if "media_id" in a: it.media_id = a["media_id"]
                    if "duration_sec" in a: it.duration_s = int(a["duration_sec"])
                    if "enabled" in a: it.enabled = bool(a["enabled"])
                    if "zoom" in a:
                        opts = dict(it.options or {})
                        opts["zoom"] = float(a["zoom"])
                        it.options = opts
                    if "background_image" in a and it.type == "verse_board":
                        opts = dict(it.options or {})
                        if a["background_image"]:
                            opts["background_image"] = True
                        else:
                            opts.pop("background_image", None)
                        it.options = opts
                    validate(db, it.type, it.url, it.media_id)
                    if a.get("position") is not None:
                        entries.remove(it)
                        entries.insert(max(0, min(int(a["position"]), len(entries))), it)
                renumber(entries)
                return await commit_push(db, d, pl)
            if name == "set_playlist":
                raw = a.get("items")
                if not isinstance(raw, list):
                    raise ToolError("items muss eine Liste sein")
                pl = ensure_default_playlist(db, d)
                new = [make_entry(db, x) for x in raw]
                d.current_item_id = None
                d.items.clear()
                pl.entries.clear()
                db.flush()
                for it in new:
                    pl.entries.append(it)
                renumber(new)
                return await commit_push(db, d, pl)
            if name == "set_schedule":
                from .main import ScheduleIn
                try:
                    s = ScheduleIn(tv_on=a.get("on_time", ""), tv_off=a.get("off_time", ""), days=a.get("days", ""),
                                   enabled=bool(a.get("enabled", True)))
                except Exception as e:
                    raise ToolError(f"Ungültiger Zeitplan: {e}")
                if d.schedule is None:
                    d.schedule = Schedule(device_id=d.id)
                for k, v in s.model_dump().items():
                    setattr(d.schedule, k, v)
                res = await commit_push(db, d)
                return {"device_id": d.id, "schedule": sched(d), "pushed": res["pushed"]}
            if name == "send_device_command":
                cmd = a.get("command")
                if cmd not in SAFE_COMMANDS:
                    raise ToolError(f"Erlaubt nur: {SAFE_COMMANDS}")
                if d.status != "approved":
                    raise ToolError("Screen ist nicht freigeschaltet")
                if not manager.is_online(d.id):
                    raise ToolError("Screen ist offline")
                import uuid
                cid = "c-" + uuid.uuid4().hex[:10]
                if not await manager.send(d.id, {"type": "command", "id": cid, "action": cmd, "args": {}}):
                    raise ToolError("Senden fehlgeschlagen")
                manager.command_results[cid] = {"id": cid, "device_id": d.id, "action": cmd, "state": "sent"}
                return {"id": cid, "action": cmd, "state": "sent",
                        **({"screenshot_url": f"/api/devices/{d.id}/screenshot"} if cmd == "screenshot" else {})}
        raise ToolError(f"Unbekanntes Tool: {name}")

    def _download(url: str, tmp_fd: int) -> tuple[int, str]:
        limit = MAX_URL_MB * 1024 * 1024
        hsh, size = hashlib.sha256(), 0
        req = urllib.request.Request(url, headers={"User-Agent": "ICF-Space-Screen-Hub/" + __version__})
        with urllib.request.urlopen(req, timeout=URL_TIMEOUT) as r, os.fdopen(tmp_fd, "wb") as out:
            while chunk := r.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise ToolError(f"Datei größer als {MAX_URL_MB} MB")
                hsh.update(chunk)
                out.write(chunk)
        return size, hsh.hexdigest()

    async def upload_url(db, url: str, filename: str | None) -> dict:
        if not url.lower().startswith(("http://", "https://")):
            raise ToolError("Nur http/https-URLs erlaubt")
        fd, tmp = tempfile.mkstemp(dir=settings.media_dir, suffix=".part")
        try:
            try:
                size, digest = await asyncio.to_thread(_download, url, fd)
            except ToolError:
                raise
            except Exception as e:
                raise ToolError(f"Download fehlgeschlagen: {e}")
            name = filename or url.split("?")[0].rstrip("/").split("/")[-1] or "upload"
            try:
                m, dup = await ingest_media(db, Path(tmp), digest, size, name, "")
            except MediaError as e:
                raise ToolError(e.message)
            deadline = asyncio.get_running_loop().time() + VIDEO_WAIT_S
            while m.status == "processing" and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(1)
                db.expire_all()
                m = db.get(MediaAsset, m.id) or m
            if m.status == "error":
                raise ToolError(f"Konvertierung fehlgeschlagen: {m.error_message or 'Fehler'}")
            out = {"media_id": m.id, "url": f"/api/media/{m.id}/file", "mime_type": m.mime, "size_bytes": m.size_bytes,
                   "status": m.status, "deduplicated": dup}
            if m.status == "processing":
                out["note"] = "Video wird noch konvertiert – später per list_media prüfen (status=ready), erst dann in eine Playlist legen."
            return out
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def ok(id_, result):
        return {"jsonrpc": "2.0", "id": id_, "result": result}

    def err(id_, code, msg):
        return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": msg}}

    async def handle(msg: dict) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            return err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
        method, id_, params = msg["method"], msg.get("id"), msg.get("params") or {}
        if id_ is None:  # notification
            return None
        if method == "initialize":
            pv = params.get("protocolVersion")
            return ok(id_, {"protocolVersion": pv if pv in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                            "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": {"name": "icf-space-screen-hub", "version": __version__},
                            "instructions": "Screens (Pis) im ICF Heilbronn steuern: Playlists, Content-Zeitpläne, Medien, TV-Zeitpläne. "
                                            "Screens per ID oder Name ansprechen."})
        if method == "ping":
            return ok(id_, {})
        if method == "tools/list":
            return ok(id_, {"tools": [{"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]})
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            if name not in {t[0] for t in TOOLS}:
                return err(id_, -32602, f"Unknown tool: {name}")
            try:
                data = await call(name, args)
                return ok(id_, {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}],
                                "structuredContent": data if isinstance(data, dict) else {"result": data},
                                "isError": False})
            except (ToolError, ValueError, TypeError) as e:
                return ok(id_, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        return err(id_, -32601, f"Method not found: {method}")

    def authorized(request: Request) -> bool:
        if not token:
            return True
        a = request.headers.get("authorization") or ""
        got = a[7:].strip() if a.lower().startswith("bearer ") else ""
        return secrets.compare_digest(got, token)

    @router.post("/mcp", include_in_schema=False)
    async def mcp_post(request: Request):
        if not authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(err(None, -32700, "Parse error"), status_code=400)
        if isinstance(body, list):
            out = [r for r in [await handle(m) for m in body] if r is not None]
            return JSONResponse(out) if out else Response(status_code=202)
        res = await handle(body)
        return JSONResponse(res) if res is not None else Response(status_code=202)

    @router.get("/mcp", include_in_schema=False)
    @router.delete("/mcp", include_in_schema=False)
    async def mcp_other(request: Request):
        return Response(status_code=405, headers={"Allow": "POST"})

    return router
