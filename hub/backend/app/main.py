"""ICF Space Screen Hub v2 – FastAPI backend (Phase 1)."""
import hashlib
import json
import os
import re
import secrets
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import __version__
from .config import Settings, load_settings
from .db import make_engine
from .models import Device, MediaAsset, MediaFolder, PlaylistItem, Schedule, utcnow
from .ws import ConnectionManager

ITEM_TYPES = ("image", "video", "canva", "web_embed", "verse_board")
COMMANDS = ("tv_on", "tv_off", "goto", "switch_view", "reload", "reboot", "screenshot")
ALLOWED_MIME = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
    "video/mp4": ".mp4", "video/webm": ".webm",
}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DAYS_RE = re.compile(r"^[1-7](-[1-7])?(,[1-7](-[1-7])?)*$")


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def sniff_mime(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp":
        return "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    return None


def image_size(path: Path, mime: str) -> tuple[int | None, int | None]:
    try:
        data = path.open("rb").read(64 * 1024)
        if mime == "image/png":
            return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        if mime == "image/webp":
            if data[12:16] == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            if data[12:16] == b"VP8 ":
                return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
            if data[12:16] == b"VP8L":
                b = data[21:25]
                return 1 + (((b[1] & 0x3F) << 8) | b[0]), 1 + (((b[3] & 0xF) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        if mime == "image/jpeg":
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
                i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    except Exception:
        pass
    return None, None


# ---------- Schemas ----------
class RegisterIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = ""
    agent_version: str | None = None
    pairing_secret: str | None = None


class DevicePatch(BaseModel):
    name: str | None = None
    room: str | None = None
    status: Literal["pending", "approved", "disabled"] | None = None
    approved: bool | None = None
    rotation_enabled: bool | None = None
    nav_hide_s: int | None = Field(default=None, ge=0, le=3600)


class ItemIn(BaseModel):
    type: Literal["image", "video", "canva", "web_embed", "verse_board"]
    label: str = ""
    media_id: int | None = None
    url: str | None = None
    duration_s: int | None = Field(default=None, ge=1)
    options: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ScheduleIn(BaseModel):
    tv_on: str = "07:30"
    tv_off: str = "21:00"
    days: str = "1-5"
    enabled: bool = True

    @field_validator("tv_on", "tv_off")
    @classmethod
    def _time(cls, v: str) -> str:
        if not TIME_RE.match(v):
            raise ValueError("Format HH:MM")
        return v

    @field_validator("days")
    @classmethod
    def _days(cls, v: str) -> str:
        if not DAYS_RE.match(v):
            raise ValueError("Format z. B. 1-5 oder 1,3,5 (ISO, Mo=1)")
        return v


class ConfigIn(BaseModel):
    items: list[ItemIn] = Field(default_factory=list)
    schedule: ScheduleIn | None = None
    nav_hide_s: int | None = Field(default=None, ge=0, le=3600)
    rotation_enabled: bool | None = None


class FolderIn(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return clean_folder(v, allow_empty=False)


class MediaPatch(BaseModel):
    filename: str | None = None
    folder: str | None = None


def clean_folder(v: str, allow_empty: bool = True) -> str:
    v = re.sub(r"\s+", " ", (v or "").strip())
    if not v:
        if allow_empty:
            return ""
        raise ValueError("Ordnername fehlt")
    if len(v) > 60 or "/" in v or "\\" in v or any(ord(c) < 32 for c in v):
        raise ValueError("Ordnername ungültig (max. 60 Zeichen, kein / oder \\)")
    return v


class CommandIn(BaseModel):
    action: Literal["tv_on", "tv_off", "goto", "switch_view", "reload", "reboot", "screenshot"]
    args: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] | None = None  # alias for args


# ---------- App factory ----------
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    engine, SessionLocal = make_engine(settings.db_path)
    manager = ConnectionManager()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(title="ICF Space Screen Hub", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.manager = manager
    app.state.engine = engine

    def get_db():
        with SessionLocal() as db:
            yield db

    def bearer(authorization: str | None) -> str | None:
        if authorization and authorization.lower().startswith("bearer "):
            return authorization[7:].strip()
        return None

    def is_admin(authorization: str | None, x_admin_token: str | None) -> bool:
        if not settings.admin_token:
            return True
        tok = bearer(authorization) or x_admin_token or ""
        return secrets.compare_digest(tok, settings.admin_token)

    def require_admin(authorization: str | None = Header(default=None), x_admin_token: str | None = Header(default=None)):
        if not is_admin(authorization, x_admin_token):
            raise HTTPException(401, "Admin-Token erforderlich", headers={"WWW-Authenticate": "Bearer"})

    def device_by_token(db: Session, token: str | None) -> Device | None:
        if not token:
            return None
        return db.scalar(select(Device).where(Device.token_hash == sha256_hex(token)))

    def get_device(db: Session, device_id: str) -> Device:
        dev = db.get(Device, device_id)
        if dev is None:
            raise HTTPException(404, "Gerät nicht gefunden")
        return dev

    def media_out(m: MediaAsset, db: Session | None = None) -> dict:
        out = {
            "id": m.id, "filename": m.filename, "mime": m.mime, "size_bytes": m.size_bytes,
            "sha256": m.sha256, "width": m.width, "height": m.height, "duration_s": m.duration_s,
            "created_at": m.created_at.isoformat() if m.created_at else None,
            "url": f"/api/media/{m.id}/file", "folder": m.folder or "",
        }
        if db is not None:
            out["used_in"] = db.scalar(select(func.count()).select_from(PlaylistItem).where(PlaylistItem.media_id == m.id))
        return out

    def device_out(d: Device, db: Session) -> dict:
        st = manager.device_state.get(d.id, {})
        return {
            "id": d.id, "name": d.name, "room": d.room, "status": d.status,
            "approved": d.status == "approved", "online": manager.is_online(d.id),
            "ip": d.ip, "last_seen": d.last_seen.isoformat() if d.last_seen else None,
            "current_item_id": d.current_item_id, "current_view": st.get("current_view"),
            "tv": st.get("tv"), "config_version": d.config_version, "agent_version": d.agent_version,
            "nav_hide_s": d.nav_hide_s, "rotation_enabled": d.rotation_enabled,
            "has_screenshot": bool(d.screenshot_path and Path(d.screenshot_path).is_file()),
            "playlist_count": db.scalar(select(func.count()).select_from(PlaylistItem).where(PlaylistItem.device_id == d.id)),
            "created_at": d.created_at.isoformat() if d.created_at else None,
        }

    def config_out(d: Device) -> dict:
        items = []
        for it in d.items:
            items.append({
                "id": it.id, "position": it.position, "type": it.type, "label": it.label,
                "media_id": it.media_id, "url": it.url, "duration_s": it.duration_s,
                "options": it.options or {}, "enabled": it.enabled,
                "media": media_out(it.media) if it.media else None,
            })
        s = d.schedule
        return {
            "version": d.config_version,
            "items": items,
            "schedule": {"tv_on": s.tv_on, "tv_off": s.tv_off, "days": s.days, "enabled": s.enabled} if s else None,
            "nav_hide_s": d.nav_hide_s,
            "rotation_enabled": d.rotation_enabled,
        }

    async def push_config(d: Device) -> bool:
        if d.status != "approved":
            return False
        return await manager.send(d.id, {"type": "config_updated", "version": d.config_version, "config": config_out(d)})

    # ---------- Health ----------
    @app.get("/api/health")
    def health(db: Session = Depends(get_db)):
        return {
            "status": "ok", "version": __version__,
            "devices": db.scalar(select(func.count()).select_from(Device)),
            "online": len(manager.connections),
            "time": datetime.now().astimezone().isoformat(),
        }

    # ---------- Devices ----------
    @app.post("/api/devices/register")
    def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
        if settings.pairing_secret and not secrets.compare_digest(body.pairing_secret or "", settings.pairing_secret):
            raise HTTPException(403, "Pairing-Secret ungültig")
        dev = db.get(Device, body.id)
        if dev is None:
            dev = Device(id=body.id, name=body.name or body.id, status="pending")
            db.add(dev)
            db.add(Schedule(device_id=body.id))
        elif dev.status == "disabled":
            raise HTTPException(403, "Gerät deaktiviert")
        elif body.name and not dev.name:
            dev.name = body.name
        token = secrets.token_urlsafe(32)
        dev.token_hash = sha256_hex(token)
        dev.agent_version = body.agent_version or dev.agent_version
        dev.ip = request.client.host if request.client else dev.ip
        dev.last_seen = utcnow()
        db.commit()
        return {"device_id": dev.id, "token": token, "status": dev.status, "ws_url": f"/ws/device/{dev.id}"}

    @app.get("/api/devices", dependencies=[Depends(require_admin)])
    def list_devices(db: Session = Depends(get_db)):
        return [device_out(d, db) for d in db.scalars(select(Device).order_by(Device.created_at))]

    @app.get("/api/devices/{device_id}", dependencies=[Depends(require_admin)])
    def read_device(device_id: str, db: Session = Depends(get_db)):
        return device_out(get_device(db, device_id), db)

    @app.patch("/api/devices/{device_id}", dependencies=[Depends(require_admin)])
    async def patch_device(device_id: str, body: DevicePatch, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        was_approved = d.status == "approved"
        if body.name is not None:
            d.name = body.name
        if body.room is not None:
            d.room = body.room
        if body.approved is not None:
            d.status = "approved" if body.approved else "pending"
        if body.status is not None:
            d.status = body.status
        changed_cfg = False
        if body.rotation_enabled is not None and body.rotation_enabled != d.rotation_enabled:
            d.rotation_enabled = body.rotation_enabled
            changed_cfg = True
        if body.nav_hide_s is not None and body.nav_hide_s != d.nav_hide_s:
            d.nav_hide_s = body.nav_hide_s
            changed_cfg = True
        if changed_cfg:
            d.config_version += 1
        db.commit()
        if d.status == "approved" and (changed_cfg or not was_approved):
            await push_config(d)
        elif d.status != "approved" and was_approved:
            await manager.send(d.id, {"type": "status_changed", "status": d.status})
        return device_out(d, db)

    @app.delete("/api/devices/{device_id}", dependencies=[Depends(require_admin)], status_code=204)
    async def delete_device(device_id: str, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        d.current_item_id = None
        db.flush()
        shot = d.screenshot_path
        db.delete(d)
        db.commit()
        if shot:
            Path(shot).unlink(missing_ok=True)
        ws = manager.connections.get(device_id)
        if ws is not None:
            try:
                await ws.close(code=4004)
            except Exception:
                pass
            await manager.disconnect(device_id, ws)
        return Response(status_code=204)

    # ---------- Config ----------
    @app.get("/api/devices/{device_id}/config")
    def get_config(device_id: str, db: Session = Depends(get_db),
                   authorization: str | None = Header(default=None), x_admin_token: str | None = Header(default=None)):
        d = get_device(db, device_id)
        if not is_admin(authorization, x_admin_token):
            dev = device_by_token(db, bearer(authorization))
            if dev is None or dev.id != device_id:
                raise HTTPException(401, "Token erforderlich")
        return config_out(d)

    @app.put("/api/devices/{device_id}/config", dependencies=[Depends(require_admin)])
    async def put_config(device_id: str, body: ConfigIn, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        for i, it in enumerate(body.items):
            if it.type in ("image", "video"):
                if it.media_id is None:
                    raise HTTPException(422, f"Item {i}: media_id erforderlich")
                m = db.get(MediaAsset, it.media_id)
                if m is None:
                    raise HTTPException(422, f"Item {i}: Medium {it.media_id} existiert nicht")
                if not m.mime.startswith(it.type):
                    raise HTTPException(422, f"Item {i}: Medium ist kein {it.type}")
            elif it.type in ("canva", "web_embed") and not it.url:
                raise HTTPException(422, f"Item {i}: url erforderlich")
        try:
            d.current_item_id = None
            d.items.clear()
            db.flush()
            for pos, it in enumerate(body.items):
                d.items.append(PlaylistItem(
                    position=pos, type=it.type, label=it.label,
                    media_id=it.media_id if it.type in ("image", "video") else None,
                    url=it.url, duration_s=it.duration_s, options=it.options, enabled=it.enabled,
                ))
            if body.schedule is not None:
                if d.schedule is None:
                    d.schedule = Schedule(device_id=d.id)
                for k, v in body.schedule.model_dump().items():
                    setattr(d.schedule, k, v)
            if body.nav_hide_s is not None:
                d.nav_hide_s = body.nav_hide_s
            if body.rotation_enabled is not None:
                d.rotation_enabled = body.rotation_enabled
            d.config_version += 1
            db.commit()
        except Exception:
            db.rollback()
            raise
        db.refresh(d)
        pushed = await push_config(d)
        return {**config_out(d), "pushed": pushed}

    # ---------- Commands ----------
    @app.post("/api/devices/{device_id}/command", dependencies=[Depends(require_admin)], status_code=202)
    async def send_command(device_id: str, body: CommandIn, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        if d.status != "approved":
            raise HTTPException(409, "Gerät nicht freigeschaltet")
        if not manager.is_online(device_id):
            raise HTTPException(503, "Gerät offline")
        action = "goto" if body.action == "switch_view" else body.action
        cid = "c-" + uuid.uuid4().hex[:10]
        msg = {"type": "command", "id": cid, "action": action, "args": body.payload or body.args}
        if not await manager.send(device_id, msg):
            raise HTTPException(503, "Senden fehlgeschlagen")
        manager.command_results[cid] = {"id": cid, "device_id": device_id, "action": action, "state": "sent"}
        return {"id": cid, "action": action, "state": "sent"}

    @app.get("/api/devices/{device_id}/command/{command_id}", dependencies=[Depends(require_admin)])
    def command_status(device_id: str, command_id: str):
        r = manager.command_results.get(command_id)
        if r is None or r["device_id"] != device_id:
            raise HTTPException(404, "Befehl unbekannt")
        return r

    # ---------- Screenshots ----------
    @app.post("/api/devices/{device_id}/screenshot")
    async def upload_screenshot(device_id: str, request: Request, file: UploadFile | None = File(default=None),
                                authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        dev = device_by_token(db, bearer(authorization))
        if dev is None or dev.id != device_id:
            raise HTTPException(401, "Device-Token erforderlich")
        data = await file.read() if file is not None else await request.body()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(415, "Nur PNG")
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(413, "Zu groß")
        target = settings.screenshot_dir / f"{device_id}.png"
        fd, tmp = tempfile.mkstemp(dir=settings.screenshot_dir, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, target)
        d.screenshot_path = str(target)
        db.commit()
        return {"ok": True, "size_bytes": len(data)}

    @app.get("/api/devices/{device_id}/screenshot", dependencies=[Depends(require_admin)])
    def get_screenshot(device_id: str, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        if not d.screenshot_path or not Path(d.screenshot_path).is_file():
            raise HTTPException(404, "Kein Screenshot")
        return FileResponse(d.screenshot_path, media_type="image/png", headers={"Cache-Control": "no-store"})

    # ---------- Media ----------
    def ensure_folder(db: Session, name: str) -> None:
        if name and db.scalar(select(MediaFolder).where(MediaFolder.name == name)) is None:
            db.add(MediaFolder(name=name))

    @app.get("/api/media/folders", dependencies=[Depends(require_admin)])
    def list_folders(db: Session = Depends(get_db)):
        counts = dict(db.execute(select(MediaAsset.folder, func.count()).group_by(MediaAsset.folder)).all())
        names = {f.name: f for f in db.scalars(select(MediaFolder).order_by(MediaFolder.name))}
        for n in counts:
            if n and n not in names:
                names[n] = None  # Ordner nur über Medien bekannt
        return [{"name": n, "count": counts.get(n, 0),
                 "created_at": names[n].created_at.isoformat() if names[n] else None}
                for n in sorted(names, key=str.casefold)]

    @app.post("/api/media/folders", dependencies=[Depends(require_admin)], status_code=201)
    def create_folder(body: FolderIn, db: Session = Depends(get_db)):
        existing = db.scalar(select(MediaFolder).where(MediaFolder.name == body.name))
        if existing is not None:
            return JSONResponse(status_code=200, content={"name": existing.name, "count": db.scalar(select(func.count()).select_from(MediaAsset).where(MediaAsset.folder == existing.name)), "created_at": existing.created_at.isoformat()})
        f = MediaFolder(name=body.name)
        db.add(f)
        db.commit()
        return {"name": f.name, "count": 0, "created_at": f.created_at.isoformat()}

    @app.delete("/api/media/folders/{name}", dependencies=[Depends(require_admin)], status_code=204)
    def delete_folder(name: str, db: Session = Depends(get_db)):
        f = db.scalar(select(MediaFolder).where(MediaFolder.name == name))
        moved = db.scalars(select(MediaAsset).where(MediaAsset.folder == name)).all()
        if f is None and not moved:
            raise HTTPException(404, "Ordner nicht gefunden")
        for m in moved:
            m.folder = ""
        if f is not None:
            db.delete(f)
        db.commit()
        return Response(status_code=204)

    @app.patch("/api/media/{media_id}", dependencies=[Depends(require_admin)])
    def patch_media(media_id: int, body: MediaPatch, db: Session = Depends(get_db)):
        m = db.get(MediaAsset, media_id)
        if m is None:
            raise HTTPException(404, "Medium nicht gefunden")
        if body.filename is not None:
            name = Path(body.filename.strip()).name
            if not name or len(name) > 200:
                raise HTTPException(422, "Dateiname ungültig")
            m.filename = name
        if body.folder is not None:
            try:
                m.folder = clean_folder(body.folder)
            except ValueError as e:
                raise HTTPException(422, str(e))
            ensure_folder(db, m.folder)
        db.commit()
        return media_out(m, db)

    @app.get("/api/media", dependencies=[Depends(require_admin)])
    def list_media(db: Session = Depends(get_db)):
        return [media_out(m, db) for m in db.scalars(select(MediaAsset).order_by(MediaAsset.created_at.desc()))]

    @app.post("/api/media", dependencies=[Depends(require_admin)], status_code=201)
    async def upload_media(file: UploadFile = File(...), folder: str = Form(default=""), db: Session = Depends(get_db)):
        try:
            folder = clean_folder(folder)
        except ValueError as e:
            raise HTTPException(422, str(e))
        limit = settings.max_upload_mb * 1024 * 1024
        h = hashlib.sha256()
        size = 0
        head = b""
        fd, tmp = tempfile.mkstemp(dir=settings.media_dir, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    if not head:
                        head = chunk[:32]
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, f"Maximal {settings.max_upload_mb} MB")
                    h.update(chunk)
                    out.write(chunk)
            mime = sniff_mime(head)
            if mime is None or mime not in ALLOWED_MIME:
                raise HTTPException(415, "Erlaubt: JPG, PNG, WebP, MP4, WebM")
            digest = h.hexdigest()
            existing = db.scalar(select(MediaAsset).where(MediaAsset.sha256 == digest))
            if existing is not None:
                os.unlink(tmp)
                return JSONResponse(status_code=200, content={**media_out(existing, db), "deduplicated": True})
            target = settings.media_dir / f"{digest}{ALLOWED_MIME[mime]}"
            os.replace(tmp, target)
            w, hgt = image_size(target, mime) if mime.startswith("image/") else (None, None)
            name = Path(file.filename or f"upload{ALLOWED_MIME[mime]}").name
            m = MediaAsset(filename=name, mime=mime, size_bytes=size, sha256=digest, width=w, height=hgt, folder=folder)
            db.add(m)
            ensure_folder(db, folder)
            db.commit()
            return {**media_out(m, db), "deduplicated": False}
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def media_path(m: MediaAsset) -> Path:
        return settings.media_dir / f"{m.sha256}{ALLOWED_MIME.get(m.mime, '')}"

    @app.get("/api/media/{media_id}/file")
    def media_file(media_id: int, request: Request, db: Session = Depends(get_db),
                   authorization: str | None = Header(default=None), x_admin_token: str | None = Header(default=None),
                   token: str | None = None):
        if not is_admin(authorization, x_admin_token) and device_by_token(db, bearer(authorization) or token) is None:
            raise HTTPException(401, "Token erforderlich")
        m = db.get(MediaAsset, media_id)
        if m is None or not media_path(m).is_file():
            raise HTTPException(404, "Medium nicht gefunden")
        etag = f'"{m.sha256}"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        return FileResponse(media_path(m), media_type=m.mime, filename=m.filename,
                            content_disposition_type="inline",
                            headers={"ETag": etag, "Cache-Control": "public, max-age=31536000, immutable"})

    @app.delete("/api/media/{media_id}", dependencies=[Depends(require_admin)], status_code=204)
    def delete_media(media_id: int, db: Session = Depends(get_db)):
        m = db.get(MediaAsset, media_id)
        if m is None:
            raise HTTPException(404, "Medium nicht gefunden")
        used = db.scalars(select(PlaylistItem.device_id).where(PlaylistItem.media_id == media_id)).all()
        if used:
            raise HTTPException(409, {"detail": "Medium wird in Playlists verwendet", "devices": sorted(set(used))})
        path = media_path(m)
        db.delete(m)
        db.commit()
        path.unlink(missing_ok=True)
        return Response(status_code=204)

    # ---------- WebSocket ----------
    @app.websocket("/ws/device/{device_id}")
    async def device_ws(ws: WebSocket, device_id: str):
        tok = bearer(ws.headers.get("authorization")) or ws.query_params.get("token")
        with SessionLocal() as db:
            d = db.get(Device, device_id)
            if d is None or not tok or d.token_hash != sha256_hex(tok) or d.status == "disabled":
                await ws.close(code=4401)
                return
            await ws.accept()
            await manager.connect(device_id, ws)
            d.ip = ws.client.host if ws.client else d.ip
            d.last_seen = utcnow()
            db.commit()
            await ws.send_json({"type": "hello", "status": d.status, "server_version": __version__})
            if d.status == "approved":
                db.refresh(d)
                await ws.send_json({"type": "config_updated", "version": d.config_version, "config": config_out(d)})
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                with SessionLocal() as db:
                    d = db.get(Device, device_id)
                    if d is None:
                        break
                    d.last_seen = utcnow()
                    if mtype == "heartbeat":
                        await ws.send_json({"type": "heartbeat_ack", "ts": datetime.now().astimezone().isoformat()})
                    elif mtype == "status":
                        st = manager.device_state.setdefault(device_id, {})
                        for k in ("current_view", "tv", "cache_ok", "config_version"):
                            if k in msg:
                                st[k] = msg[k]
                        if msg.get("ip"):
                            d.ip = str(msg["ip"])
                        if msg.get("agent_version"):
                            d.agent_version = str(msg["agent_version"])
                        cid = msg.get("current_item_id")
                        if cid is None or db.get(PlaylistItem, cid) is not None:
                            d.current_item_id = cid
                        if isinstance(msg.get("config_version"), int) and msg["config_version"] != d.config_version and d.status == "approved":
                            await ws.send_json({"type": "config_updated", "version": d.config_version, "config": config_out(d)})
                    elif mtype == "command_result":
                        cid = msg.get("id")
                        if cid in manager.command_results:
                            manager.command_results[cid].update(
                                state="ok" if msg.get("ok", True) else "error",
                                result=msg.get("result"), error=msg.get("error"), finished_at=utcnow().isoformat(),
                            )
                    db.commit()
        except WebSocketDisconnect:
            pass
        finally:
            await manager.disconnect(device_id, ws)
            with SessionLocal() as db:
                d = db.get(Device, device_id)
                if d is not None:
                    d.last_seen = utcnow()
                    db.commit()

    # ---------- MCP (Streamable HTTP, stateless) ----------
    from .mcp import build_router
    app.include_router(build_router(settings, SessionLocal, manager, {
        "device_out": device_out, "config_out": config_out, "push_config": push_config, "media_out": media_out,
        "sniff_mime": sniff_mime, "image_size": image_size, "allowed_mime": ALLOWED_MIME,
    }))

    # ---------- Static frontend ----------
    static_dir = settings.static_dir

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith(("api/", "ws/")) or full_path == "mcp":
            raise HTTPException(404, "Not found")
        if static_dir is None:
            return HTMLResponse(
                "<h1>ICF Space Screen Hub</h1><p>Backend läuft (v" + __version__ + "). "
                "Frontend noch nicht gebaut. API-Doku: <a href='/docs'>/docs</a></p>"
            )
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(static_dir / "index.html")

    return app


app = create_app() if os.getenv("HUB_NO_AUTOAPP") != "1" else None
