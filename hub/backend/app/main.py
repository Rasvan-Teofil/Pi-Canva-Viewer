"""ICF Space Screen Hub v2 – FastAPI backend."""
import asyncio
import hashlib
import json
import os
import re
import secrets
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import __version__
from .config import Settings, load_settings
from .db import _unique_playlist_name, infer_location, make_engine
from .models import (
    ContentSchedule,
    Device,
    MediaAsset,
    MediaFolder,
    Playlist,
    PlaylistEntry,
    PlaylistItem,
    Schedule,
    utcnow,
)
from .scheduler import resolve_effective_playlist
from .transcode import ALLOWED_HINT, MediaError, detect_kind, process_image, transcode_video
from .ws import ConnectionManager

ITEM_TYPES = ("image", "video", "canva", "web_embed", "verse_board")
COMMANDS = ("tv_on", "tv_off", "goto", "switch_view", "reload", "reboot", "screenshot", "canva_step", "canva_autoplay", "presentation_hold")
DEVICE_LOCATIONS = frozenset({"Space", "Pilgrams"})
ALLOWED_MIME = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "video/mp4": ".mp4", "video/webm": ".webm",  # webm nur noch Altbestand (neue Videos werden zu MP4)
}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DAYS_RE = re.compile(r"^[1-7](-[1-7])?(,[1-7](-[1-7])?)*$")


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def hash_file(path: Path) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def with_ext(name: str, ext: str) -> str:
    stem = Path(name).stem or "upload"
    return stem + ext


# ---------- Schemas ----------
class RegisterIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = ""
    agent_version: str | None = None
    pairing_secret: str | None = None


class DevicePatch(BaseModel):
    name: str | None = None
    room: str | None = None
    location: str | None = None
    status: Literal["pending", "approved", "disabled"] | None = None
    approved: bool | None = None
    rotation_enabled: bool | None = None
    nav_hide_s: int | None = Field(default=None, ge=0, le=3600)
    default_playlist_id: int | None = None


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


class PlaylistIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    items: list[ItemIn] | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", (v or "").strip())
        if not v:
            raise ValueError("Name darf nicht leer sein")
        return v


class PlaylistAssignIn(BaseModel):
    device_ids: list[str] = Field(default_factory=list)


class ContentScheduleIn(BaseModel):
    playlist_id: int
    label: str = Field(default="", max_length=120)
    days: str = "1-5"
    start_time: str = "09:00"
    end_time: str = "13:00"
    priority: int = Field(default=0, ge=-100, le=100)
    enabled: bool = True

    @field_validator("start_time", "end_time")
    @classmethod
    def _time(cls, v: str) -> str:
        if not TIME_RE.match(v):
            raise ValueError("Format HH:MM")
        return v

    @field_validator("days")
    @classmethod
    def _days(cls, v: str) -> str:
        if not DAYS_RE.match(v):
            raise ValueError("Format z. B. 1-5, 7 oder 1,3,5 (ISO, Mo=1..So=7)")
        return v


class ContentSchedulePatch(BaseModel):
    playlist_id: int | None = None
    label: str | None = Field(default=None, max_length=120)
    days: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    priority: int | None = Field(default=None, ge=-100, le=100)
    enabled: bool | None = None

    @field_validator("start_time", "end_time")
    @classmethod
    def _time(cls, v: str | None) -> str | None:
        if v is not None and not TIME_RE.match(v):
            raise ValueError("Format HH:MM")
        return v

    @field_validator("days")
    @classmethod
    def _days(cls, v: str | None) -> str | None:
        if v is not None and not DAYS_RE.match(v):
            raise ValueError("Format z. B. 1-5, 7 oder 1,3,5 (ISO, Mo=1..So=7)")
        return v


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
    action: Literal["tv_on", "tv_off", "goto", "switch_view", "reload", "reboot", "screenshot", "canva_step", "canva_autoplay", "presentation_hold"]
    args: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] | None = None  # alias for args


# ---------- App factory ----------
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    engine, SessionLocal = make_engine(settings.db_path)
    manager = ConnectionManager()

    incoming_dir = settings.media_dir / ".incoming"
    thumb_dir = settings.media_dir / "thumbs"
    for _d in (incoming_dir, thumb_dir):
        _d.mkdir(parents=True, exist_ok=True)
    jobs: set[asyncio.Task] = set()
    job_sem: list[asyncio.Semaphore] = []  # lazy: gehört zur laufenden Event-Loop

    def raw_path(sha: str) -> Path:
        return incoming_dir / f"{sha}.src"

    def set_error(db: Session, m: MediaAsset, msg: str):
        m.status, m.error_message, m.thumb_path = "error", msg[:200], None
        db.commit()
        raw_path(m.sha256).unlink(missing_ok=True)

    def transcode_asset(mid: int) -> None:
        """Läuft im Thread: Rohdatei -> Pi-freundliches MP4 + Thumbnail, danach atomar austauschen."""
        out = thumb_tmp = None
        try:
            with SessionLocal() as db:
                m = db.get(MediaAsset, mid)
                if m is None or m.status != "processing":
                    return
                raw = raw_path(m.sha256)
                if not raw.is_file():
                    set_error(db, m, "Originaldatei fehlt")
                    return
                out = incoming_dir / f"{mid}.out.mp4"
                thumb_tmp = incoming_dir / f"{mid}.thumb.jpg"
                try:
                    info = transcode_video(raw, out, thumb_tmp)
                except Exception as e:
                    msg = str(e) if e.args else type(e).__name__
                    if "Timeout" in type(e).__name__ or "timed out" in msg:
                        msg = "Konvertierung dauerte zu lange"
                    db.expire_all()
                    m = db.get(MediaAsset, mid)
                    if m is not None:
                        set_error(db, m, "Konvertierung fehlgeschlagen: " + msg)
                    return
                new_sha, new_size = hash_file(out)
                db.expire_all()
                m = db.get(MediaAsset, mid)
                if m is None:
                    return
                dup = db.scalar(select(MediaAsset).where(MediaAsset.sha256 == new_sha, MediaAsset.id != mid))
                if dup is not None:
                    set_error(db, m, f"Identisches Video ist schon in der Mediathek („{dup.filename}“)")
                    return
                old_sha = m.sha256
                os.replace(out, settings.media_dir / f"{new_sha}.mp4")
                thumb_rel = None
                if info["has_thumb"]:
                    thumb_rel = f"thumbs/{mid}.jpg"
                    os.replace(thumb_tmp, settings.media_dir / thumb_rel)
                m.sha256, m.size_bytes, m.mime = new_sha, new_size, "video/mp4"
                m.width, m.height, m.duration_s = info["width"], info["height"], info["duration"]
                m.thumb_path, m.status, m.error_message = thumb_rel, "ready", None
                try:
                    db.commit()
                except Exception as e:
                    db.rollback()
                    (settings.media_dir / f"{new_sha}.mp4").unlink(missing_ok=True)
                    if thumb_rel:
                        (settings.media_dir / thumb_rel).unlink(missing_ok=True)
                    m = db.get(MediaAsset, mid)
                    if m is not None:
                        set_error(db, m, f"Speichern fehlgeschlagen: {e}")
                    return
                raw_path(old_sha).unlink(missing_ok=True)
        finally:
            for p in (out, thumb_tmp):
                if p is not None:
                    p.unlink(missing_ok=True)

    def start_job(mid: int) -> None:
        async def _go():
            if not job_sem:
                job_sem.append(asyncio.Semaphore(max(1, int(os.getenv("TRANSCODE_JOBS", "1")))))
            async with job_sem[0]:
                try:
                    await asyncio.to_thread(transcode_asset, mid)
                except Exception:
                    with SessionLocal() as db:
                        m = db.get(MediaAsset, mid)
                        if m is not None and m.status == "processing":
                            set_error(db, m, "Konvertierung fehlgeschlagen: interner Fehler")
        t = asyncio.get_running_loop().create_task(_go())
        jobs.add(t)
        t.add_done_callback(jobs.discard)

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

    def get_playlist_or_404(db: Session, playlist_id: int) -> Playlist:
        pl = db.get(Playlist, playlist_id)
        if pl is None:
            raise HTTPException(404, "Playlist nicht gefunden")
        return pl

    def media_out(m: MediaAsset, db: Session | None = None) -> dict:
        out = {
            "id": m.id, "filename": m.filename, "mime": m.mime, "size_bytes": m.size_bytes,
            "sha256": m.sha256, "width": m.width, "height": m.height, "duration_s": m.duration_s,
            "created_at": m.created_at.isoformat() if m.created_at else None,
            "url": f"/api/media/{m.id}/file", "folder": m.folder or "",
            "status": m.status or "ready", "error_message": m.error_message,
            "has_thumb": bool(m.thumb_path), "thumb_url": f"/api/media/{m.id}/thumb" if m.thumb_path else None,
        }
        if db is not None:
            c_entries = db.scalar(select(func.count()).select_from(PlaylistEntry).where(PlaylistEntry.media_id == m.id)) or 0
            c_legacy = db.scalar(select(func.count()).select_from(PlaylistItem).where(PlaylistItem.media_id == m.id)) or 0
            out["used_in"] = c_entries + c_legacy
        return out

    def entry_out(it: PlaylistEntry | PlaylistItem) -> dict:
        return {
            "id": it.id, "position": it.position, "type": it.type, "label": it.label,
            "media_id": it.media_id, "url": it.url, "duration_s": it.duration_s,
            "options": it.options or {}, "enabled": it.enabled,
            "media": media_out(it.media) if it.media else None,
        }

    def validate_items(db: Session, items: list[ItemIn]) -> None:
        for i, it in enumerate(items):
            if it.type in ("image", "video"):
                if it.media_id is None:
                    raise HTTPException(422, f"Item {i}: media_id erforderlich")
                m = db.get(MediaAsset, it.media_id)
                if m is None:
                    raise HTTPException(422, f"Item {i}: Medium {it.media_id} existiert nicht")
                if not m.mime.startswith(it.type):
                    raise HTTPException(422, f"Item {i}: Medium {it.media_id} ist kein {it.type}")
                if m.status == "processing":
                    raise HTTPException(409, f"Item {i}: Medium {it.media_id} wird noch konvertiert")
                if m.status == "error":
                    raise HTTPException(409, f"Item {i}: Konvertierung fehlgeschlagen ({m.error_message or 'Fehler'})")
            elif it.type in ("canva", "web_embed") and not it.url:
                raise HTTPException(422, f"Item {i}: url erforderlich")

    def ensure_default_playlist(db: Session, d: Device) -> Playlist:
        if d.default_playlist_id is not None:
            pl = db.get(Playlist, d.default_playlist_id)
            if pl is not None:
                return pl
        pl = Playlist(name=_unique_playlist_name(db, d.name or d.id), description="")
        db.add(pl)
        db.flush()
        d.default_playlist_id = pl.id
        if d.active_playlist_id is None:
            d.active_playlist_id = pl.id
        return pl

    def playlist_summary(pl: Playlist, db: Session, include_items: bool = False) -> dict:
        devs = db.scalars(
            select(Device).where(Device.default_playlist_id == pl.id).order_by(Device.name)
        ).all()
        sched_devs = db.scalars(
            select(Device)
            .join(ContentSchedule, ContentSchedule.device_id == Device.id)
            .where(ContentSchedule.playlist_id == pl.id)
            .distinct()
            .order_by(Device.name)
        ).all()
        entries = sorted(pl.entries, key=lambda x: x.position)
        enabled = [e for e in entries if e.enabled]
        first = enabled[0] if enabled else (entries[0] if entries else None)
        out = {
            "id": pl.id,
            "name": pl.name,
            "description": pl.description or "",
            "item_count": len(entries),
            "enabled_count": len(enabled),
            "preview_item": entry_out(first) if first else None,
            "assigned_devices": [{"id": d.id, "name": d.name, "online": manager.is_online(d.id)} for d in devs],
            "scheduled_devices": [{"id": d.id, "name": d.name} for d in sched_devs],
            "created_at": pl.created_at.isoformat() if pl.created_at else None,
            "updated_at": pl.updated_at.isoformat() if pl.updated_at else None,
        }
        if include_items:
            out["items"] = [entry_out(e) for e in entries]
        return out

    def content_schedule_out(cs: ContentSchedule, db: Session) -> dict:
        pl = db.get(Playlist, cs.playlist_id)
        dev = db.get(Device, cs.device_id)
        return {
            "id": cs.id,
            "device_id": cs.device_id,
            "device_name": dev.name if dev else cs.device_id,
            "playlist_id": cs.playlist_id,
            "playlist_name": pl.name if pl else "",
            "label": cs.label or "",
            "days": cs.days,
            "start_time": cs.start_time,
            "end_time": cs.end_time,
            "priority": cs.priority,
            "enabled": cs.enabled,
            "is_active": bool(dev and dev.active_schedule_id == cs.id),
        }

    def config_out(d: Device, db: Session | None = None) -> dict:
        if db is not None:
            eff_pl, _ = resolve_effective_playlist(db, d, settings.tz)
            raw_entries = sorted(eff_pl.entries, key=lambda x: x.position) if eff_pl is not None else sorted(d.items, key=lambda x: x.position)
        else:
            raw_entries = sorted(d.default_playlist.entries, key=lambda x: x.position) if d.default_playlist is not None else sorted(d.items, key=lambda x: x.position)
        items = [entry_out(it) for it in raw_entries]
        s = d.schedule
        return {
            "version": d.config_version,
            "items": items,
            "schedule": {"tv_on": s.tv_on, "tv_off": s.tv_off, "days": s.days, "enabled": s.enabled} if s else None,
            "nav_hide_s": d.nav_hide_s,
            "rotation_enabled": d.rotation_enabled,
        }

    def device_out(d: Device, db: Session) -> dict:
        st = manager.device_state.get(d.id, {})
        eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz)
        def_pl = db.get(Playlist, d.default_playlist_id) if d.default_playlist_id is not None else None
        raw_entries = sorted(eff_pl.entries, key=lambda x: x.position) if eff_pl is not None else sorted(d.items, key=lambda x: x.position)
        enabled_entries = [it for it in raw_entries if it.enabled]
        first = enabled_entries[0] if enabled_entries else (raw_entries[0] if raw_entries else None)
        cs_count = db.scalar(
            select(func.count()).select_from(ContentSchedule).where(ContentSchedule.device_id == d.id)
        ) or 0
        cur_item = st["current_item_id"] if "current_item_id" in st else d.current_item_id
        cur_entry = next((it for it in enabled_entries if it.id == cur_item), None) if cur_item else None
        cur_idx = next((i for i, it in enumerate(enabled_entries) if it.id == cur_item), None) if cur_item else None
        return {
            "id": d.id, "name": d.name, "room": d.room, "location": d.location, "status": d.status,
            "approved": d.status == "approved", "online": manager.is_online(d.id),
            "ip": d.ip, "last_seen": d.last_seen.isoformat() if d.last_seen else None,
            "current_item_id": cur_item, "current_view": st.get("current_view"),
            "current_item": entry_out(cur_entry) if cur_entry else None,
            "current_slide_index": cur_idx,
            "current_slide_count": len(enabled_entries),
            "canva_page": st.get("canva_page"),
            "canva_pages": st.get("canva_pages"),
            "canva_autoplay": st.get("canva_autoplay"),
            "presentation_hold": st.get("presentation_hold"),
            "tv": st.get("tv"), "config_version": d.config_version, "agent_version": d.agent_version,
            "nav_hide_s": d.nav_hide_s, "rotation_enabled": d.rotation_enabled,
            "has_screenshot": bool(d.screenshot_path and Path(d.screenshot_path).is_file()),
            "playlist_count": len(raw_entries),
            "effective_item_count": len(enabled_entries),
            "default_playlist_id": d.default_playlist_id,
            "default_playlist_name": def_pl.name if def_pl else None,
            "active_playlist_id": eff_pl.id if eff_pl else None,
            "active_playlist_name": eff_pl.name if eff_pl else None,
            "active_schedule_id": eff_sched.id if eff_sched else None,
            "active_schedule_label": (eff_sched.label or (eff_pl.name if eff_pl else "")) if eff_sched else None,
            "content_schedule_count": cs_count,
            "preview_item": entry_out(first) if first else None,
            "created_at": d.created_at.isoformat() if d.created_at else None,
        }

    async def push_config(d: Device, db: Session | None = None) -> bool:
        if d.status != "approved":
            return False
        return await manager.send(d.id, {"type": "config_updated", "version": d.config_version, "config": config_out(d, db)})

    async def evaluate_and_push_device(db: Session, d: Device, force: bool = False, now: datetime | None = None) -> bool:
        eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz, now)
        eff_pid = eff_pl.id if eff_pl else None
        eff_sid = eff_sched.id if eff_sched else None
        changed = (d.active_playlist_id != eff_pid) or (d.active_schedule_id != eff_sid)
        if changed or force:
            d.active_playlist_id = eff_pid
            d.active_schedule_id = eff_sid
            d.config_version += 1
            db.commit()
            db.refresh(d)
            return await push_config(d, db)
        return False

    async def evaluate_all_schedules(now: datetime | None = None) -> list[str]:
        """Prüft für alle freigeschalteten Screens, ob ein Content-Zeitplan gewechselt hat."""
        pushed_ids: list[str] = []
        with SessionLocal() as db:
            devices = db.scalars(select(Device).where(Device.status == "approved")).all()
            changed: list[Device] = []
            for d in devices:
                eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz, now)
                eff_pid = eff_pl.id if eff_pl else None
                eff_sid = eff_sched.id if eff_sched else None
                if d.active_playlist_id != eff_pid or d.active_schedule_id != eff_sid:
                    d.active_playlist_id = eff_pid
                    d.active_schedule_id = eff_sid
                    d.config_version += 1
                    changed.append(d)
            if changed:
                db.commit()
                for d in changed:
                    db.refresh(d)
                    await push_config(d, db)
                    pushed_ids.append(d.id)
        return pushed_ids

    async def push_playlist_to_affected(db: Session, playlist_id: int) -> list[str]:
        """Aktualisiert config_version & pusht an alle Screens, die diese Playlist gerade ausspielen."""
        devices = db.scalars(select(Device)).all()
        affected: list[Device] = []
        for d in devices:
            eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz)
            eff_pid = eff_pl.id if eff_pl else None
            eff_sid = eff_sched.id if eff_sched else None
            if eff_pid == playlist_id or d.active_playlist_id == playlist_id:
                d.active_playlist_id = eff_pid
                d.active_schedule_id = eff_sid
                d.config_version += 1
                affected.append(d)
        if affected:
            db.commit()
        pushed: list[str] = []
        for d in affected:
            db.refresh(d)
            if await push_config(d, db):
                pushed.append(d.id)
        return pushed

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with SessionLocal() as db:  # nach Neustart unfertige Konvertierungen fortsetzen
            for m in db.scalars(select(MediaAsset).where(MediaAsset.status == "processing")).all():
                start_job(m.id)
            # Initialen aktiven Playlist-/Zeitplan-Stand je Device angleichen (ohne Versions-Bump)
            for d in db.scalars(select(Device)).all():
                eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz)
                d.active_playlist_id = eff_pl.id if eff_pl else None
                d.active_schedule_id = eff_sched.id if eff_sched else None
            db.commit()

        poll_s = max(1, int(os.getenv("CONTENT_SCHEDULE_POLL_S", "20")))

        async def _schedule_loop():
            while True:
                try:
                    await asyncio.sleep(poll_s)
                    await evaluate_all_schedules()
                except asyncio.CancelledError:
                    break
                except Exception:
                    pass

        sched_task = asyncio.get_running_loop().create_task(_schedule_loop())
        try:
            yield
        finally:
            sched_task.cancel()
            try:
                await sched_task
            except asyncio.CancelledError:
                pass
            engine.dispose()

    app = FastAPI(title="ICF Space Screen Hub", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.manager = manager
    app.state.engine = engine
    app.state.evaluate_all_schedules = evaluate_all_schedules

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
        if not dev.location:
            dev.location = infer_location(dev.id, dev.name or "", dev.room)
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
            d.room = body.room.strip() or None
        if "location" in body.model_fields_set:
            loc = (body.location or "").strip()
            if loc and loc not in DEVICE_LOCATIONS:
                raise HTTPException(422, f"Standort ungültig (erlaubt: {', '.join(sorted(DEVICE_LOCATIONS))})")
            d.location = loc or None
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
        if "default_playlist_id" in body.model_fields_set and body.default_playlist_id != d.default_playlist_id:
            if body.default_playlist_id is not None:
                get_playlist_or_404(db, body.default_playlist_id)
            d.default_playlist_id = body.default_playlist_id
            eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz)
            d.active_playlist_id = eff_pl.id if eff_pl else None
            d.active_schedule_id = eff_sched.id if eff_sched else None
            changed_cfg = True
        if changed_cfg:
            d.config_version += 1
        db.commit()
        if d.status == "approved" and (changed_cfg or not was_approved):
            await push_config(d, db)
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

    # ---------- Config (backwards-compatible per-device API) ----------
    @app.get("/api/devices/{device_id}/config")
    def get_config(device_id: str, db: Session = Depends(get_db),
                   authorization: str | None = Header(default=None), x_admin_token: str | None = Header(default=None)):
        d = get_device(db, device_id)
        if not is_admin(authorization, x_admin_token):
            dev = device_by_token(db, bearer(authorization))
            if dev is None or dev.id != device_id:
                raise HTTPException(401, "Token erforderlich")
        return config_out(d, db)

    @app.put("/api/devices/{device_id}/config", dependencies=[Depends(require_admin)])
    async def put_config(device_id: str, body: ConfigIn, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        validate_items(db, body.items)
        try:
            pl = ensure_default_playlist(db, d)
            d.current_item_id = None
            d.items.clear()
            pl.entries.clear()
            db.flush()
            for pos, it in enumerate(body.items):
                pl.entries.append(PlaylistEntry(
                    position=pos, type=it.type, label=it.label,
                    media_id=it.media_id if it.type in ("image", "video") else None,
                    url=it.url, duration_s=it.duration_s, options=it.options, enabled=it.enabled,
                ))
            pl.updated_at = utcnow()
            if body.schedule is not None:
                if d.schedule is None:
                    d.schedule = Schedule(device_id=d.id)
                for k, v in body.schedule.model_dump().items():
                    setattr(d.schedule, k, v)
            if body.nav_hide_s is not None:
                d.nav_hide_s = body.nav_hide_s
            if body.rotation_enabled is not None:
                d.rotation_enabled = body.rotation_enabled
            eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz)
            d.active_playlist_id = eff_pl.id if eff_pl else None
            d.active_schedule_id = eff_sched.id if eff_sched else None
            d.config_version += 1
            # Auch weitere Screens aktualisieren, die dieselbe Playlist aktiv nutzen
            other_affected: list[Device] = []
            for other in db.scalars(select(Device).where(Device.id != d.id)).all():
                opl, _ = resolve_effective_playlist(db, other, settings.tz)
                if opl is not None and opl.id == pl.id:
                    other.config_version += 1
                    other_affected.append(other)
            db.commit()
        except Exception:
            db.rollback()
            raise
        db.refresh(d)
        pushed = await push_config(d, db)
        for other in other_affected:
            db.refresh(other)
            await push_config(other, db)
        return {**config_out(d, db), "pushed": pushed}

    # ---------- Reusable Playlists ----------
    @app.get("/api/playlists", dependencies=[Depends(require_admin)])
    def list_playlists(db: Session = Depends(get_db)):
        pls = db.scalars(select(Playlist).order_by(Playlist.name)).all()
        return [playlist_summary(pl, db) for pl in pls]

    @app.post("/api/playlists", dependencies=[Depends(require_admin)], status_code=201)
    def create_playlist(body: PlaylistIn, db: Session = Depends(get_db)):
        if body.items:
            validate_items(db, body.items)
        pl = Playlist(name=body.name, description=body.description or "")
        db.add(pl)
        db.flush()
        for pos, it in enumerate(body.items or []):
            pl.entries.append(PlaylistEntry(
                position=pos, type=it.type, label=it.label,
                media_id=it.media_id if it.type in ("image", "video") else None,
                url=it.url, duration_s=it.duration_s, options=it.options, enabled=it.enabled,
            ))
        db.commit()
        db.refresh(pl)
        return playlist_summary(pl, db, include_items=True)

    @app.get("/api/playlists/{playlist_id}", dependencies=[Depends(require_admin)])
    def read_playlist(playlist_id: int, db: Session = Depends(get_db)):
        return playlist_summary(get_playlist_or_404(db, playlist_id), db, include_items=True)

    @app.put("/api/playlists/{playlist_id}", dependencies=[Depends(require_admin)])
    async def update_playlist(playlist_id: int, body: PlaylistIn, db: Session = Depends(get_db)):
        pl = get_playlist_or_404(db, playlist_id)
        if body.items is not None:
            validate_items(db, body.items)
        try:
            pl.name = body.name
            pl.description = body.description or ""
            if body.items is not None:
                pl.entries.clear()
                db.flush()
                for pos, it in enumerate(body.items):
                    pl.entries.append(PlaylistEntry(
                        position=pos, type=it.type, label=it.label,
                        media_id=it.media_id if it.type in ("image", "video") else None,
                        url=it.url, duration_s=it.duration_s, options=it.options, enabled=it.enabled,
                    ))
            pl.updated_at = utcnow()
            db.commit()
        except Exception:
            db.rollback()
            raise
        pushed_devices = await push_playlist_to_affected(db, pl.id)
        db.refresh(pl)
        return {**playlist_summary(pl, db, include_items=True), "pushed_devices": pushed_devices}

    @app.post("/api/playlists/{playlist_id}/duplicate", dependencies=[Depends(require_admin)], status_code=201)
    def duplicate_playlist(playlist_id: int, db: Session = Depends(get_db)):
        src = get_playlist_or_404(db, playlist_id)
        dup = Playlist(name=_unique_playlist_name(db, f"{src.name} (Kopie)"), description=src.description or "")
        db.add(dup)
        db.flush()
        for pos, it in enumerate(src.entries):
            dup.entries.append(PlaylistEntry(
                position=pos, type=it.type, label=it.label, media_id=it.media_id,
                url=it.url, duration_s=it.duration_s, options=dict(it.options or {}), enabled=it.enabled,
            ))
        db.commit()
        db.refresh(dup)
        return playlist_summary(dup, db, include_items=True)

    @app.delete("/api/playlists/{playlist_id}", dependencies=[Depends(require_admin)], status_code=204)
    async def delete_playlist(playlist_id: int, db: Session = Depends(get_db)):
        pl = get_playlist_or_404(db, playlist_id)
        affected_ids = {
            d.id for d in db.scalars(select(Device)).all()
            if d.default_playlist_id == pl.id or d.active_playlist_id == pl.id
        }
        for cs in db.scalars(select(ContentSchedule).where(ContentSchedule.playlist_id == pl.id)).all():
            affected_ids.add(cs.device_id)
        for d in db.scalars(select(Device).where(Device.default_playlist_id == pl.id)).all():
            d.default_playlist_id = None
        db.delete(pl)
        db.commit()
        for did in affected_ids:
            d = db.get(Device, did)
            if d is not None:
                await evaluate_and_push_device(db, d, force=True)
        return Response(status_code=204)

    @app.post("/api/playlists/{playlist_id}/assign", dependencies=[Depends(require_admin)])
    async def assign_playlist(playlist_id: int, body: PlaylistAssignIn, db: Session = Depends(get_db)):
        pl = get_playlist_or_404(db, playlist_id)
        target_ids = set(body.device_ids)
        for did in target_ids:
            get_device(db, did)
        changed: list[Device] = []
        for d in db.scalars(select(Device)).all():
            if d.id in target_ids and d.default_playlist_id != pl.id:
                d.default_playlist_id = pl.id
                changed.append(d)
            elif d.id not in target_ids and d.default_playlist_id == pl.id:
                d.default_playlist_id = None
                changed.append(d)
        db.commit()
        pushed: list[str] = []
        for d in changed:
            if await evaluate_and_push_device(db, d, force=True):
                pushed.append(d.id)
        db.refresh(pl)
        return {**playlist_summary(pl, db, include_items=True), "pushed_devices": pushed}

    # ---------- Content Schedules ----------
    @app.get("/api/content-schedules", dependencies=[Depends(require_admin)])
    def list_all_content_schedules(db: Session = Depends(get_db)):
        rows = db.scalars(select(ContentSchedule).order_by(ContentSchedule.device_id, ContentSchedule.start_time, ContentSchedule.id)).all()
        return [content_schedule_out(cs, db) for cs in rows]

    @app.get("/api/devices/{device_id}/content-schedules", dependencies=[Depends(require_admin)])
    def list_device_content_schedules(device_id: str, db: Session = Depends(get_db)):
        get_device(db, device_id)
        rows = db.scalars(
            select(ContentSchedule).where(ContentSchedule.device_id == device_id)
            .order_by(ContentSchedule.start_time, ContentSchedule.id)
        ).all()
        return [content_schedule_out(cs, db) for cs in rows]

    @app.post("/api/devices/{device_id}/content-schedules", dependencies=[Depends(require_admin)], status_code=201)
    async def create_content_schedule(device_id: str, body: ContentScheduleIn, db: Session = Depends(get_db)):
        d = get_device(db, device_id)
        get_playlist_or_404(db, body.playlist_id)
        cs = ContentSchedule(
            device_id=d.id, playlist_id=body.playlist_id, label=body.label.strip(),
            days=body.days, start_time=body.start_time, end_time=body.end_time,
            priority=body.priority, enabled=body.enabled,
        )
        db.add(cs)
        db.commit()
        db.refresh(cs)
        await evaluate_and_push_device(db, d)
        db.refresh(cs)
        return content_schedule_out(cs, db)

    @app.patch("/api/content-schedules/{schedule_id}", dependencies=[Depends(require_admin)])
    async def patch_content_schedule(schedule_id: int, body: ContentSchedulePatch, db: Session = Depends(get_db)):
        cs = db.get(ContentSchedule, schedule_id)
        if cs is None:
            raise HTTPException(404, "Content-Zeitplan nicht gefunden")
        if body.playlist_id is not None:
            get_playlist_or_404(db, body.playlist_id)
            cs.playlist_id = body.playlist_id
        if body.label is not None:
            cs.label = body.label.strip()
        if body.days is not None:
            cs.days = body.days
        if body.start_time is not None:
            cs.start_time = body.start_time
        if body.end_time is not None:
            cs.end_time = body.end_time
        if body.priority is not None:
            cs.priority = body.priority
        if body.enabled is not None:
            cs.enabled = body.enabled
        db.commit()
        d = db.get(Device, cs.device_id)
        if d is not None:
            await evaluate_and_push_device(db, d, force=(d.active_schedule_id == cs.id))
        db.refresh(cs)
        return content_schedule_out(cs, db)

    @app.delete("/api/content-schedules/{schedule_id}", dependencies=[Depends(require_admin)], status_code=204)
    async def delete_content_schedule(schedule_id: int, db: Session = Depends(get_db)):
        cs = db.get(ContentSchedule, schedule_id)
        if cs is None:
            raise HTTPException(404, "Content-Zeitplan nicht gefunden")
        did = cs.device_id
        was_active = bool(db.get(Device, did) and db.get(Device, did).active_schedule_id == cs.id)
        db.delete(cs)
        db.commit()
        d = db.get(Device, did)
        if d is not None:
            await evaluate_and_push_device(db, d, force=was_active)
        return Response(status_code=204)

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
                names[n] = None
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

    async def ingest_media(db: Session, tmp: Path, digest: str, size: int, filename: str | None, folder: str) -> tuple[MediaAsset, bool]:
        """Gemeinsame Pipeline für Upload und MCP-URL-Import. Gibt (Medium, deduplicated) zurück."""
        def read_head() -> bytes:
            with tmp.open("rb") as f:
                return f.read(8192)
        name = Path(filename or "").name or "upload"
        det = detect_kind(await asyncio.to_thread(read_head), name)
        if det is None:
            raise MediaError(415, ALLOWED_HINT)
        kind, mime = det
        existing = db.scalar(select(MediaAsset).where(MediaAsset.sha256 == digest))
        if existing is not None:
            return existing, True
        if kind == "video":
            os.replace(tmp, raw_path(digest))
            m = MediaAsset(filename=with_ext(name, ".mp4"), mime="video/mp4", size_bytes=size, sha256=digest,
                           folder=folder, status="processing")
            db.add(m)
            ensure_folder(db, folder)
            db.commit()
            start_job(m.id)
            return m, False
        res = await asyncio.to_thread(process_image, tmp, kind, mime, settings.media_dir)
        final_digest, final_size = digest, size
        if res.changed:
            final_digest, final_size = await asyncio.to_thread(hash_file, res.path)
            existing = db.scalar(select(MediaAsset).where(MediaAsset.sha256 == final_digest))
            if existing is not None:
                res.path.unlink(missing_ok=True)
                return existing, True
        os.replace(res.path, settings.media_dir / f"{final_digest}{res.ext}")
        if kind == "heif":
            name = with_ext(name, res.ext)
        m = MediaAsset(filename=name, mime=res.mime, size_bytes=final_size, sha256=final_digest,
                       width=res.width, height=res.height, folder=folder)
        db.add(m)
        ensure_folder(db, folder)
        db.commit()
        return m, False

    @app.post("/api/media", dependencies=[Depends(require_admin)], status_code=201)
    async def upload_media(file: UploadFile = File(...), folder: str = Form(default=""), db: Session = Depends(get_db)):
        try:
            folder = clean_folder(folder)
        except ValueError as e:
            raise HTTPException(422, str(e))
        limit = settings.max_upload_mb * 1024 * 1024
        h = hashlib.sha256()
        size = 0
        fd, tmp = tempfile.mkstemp(dir=settings.media_dir, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, f"Maximal {settings.max_upload_mb} MB")
                    h.update(chunk)
                    out.write(chunk)
            try:
                m, dup = await ingest_media(db, Path(tmp), h.hexdigest(), size, file.filename, folder)
            except MediaError as e:
                raise HTTPException(e.status, e.message)
            if dup:
                return JSONResponse(status_code=200, content={**media_out(m, db), "deduplicated": True})
            return {**media_out(m, db), "deduplicated": False}
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def media_path(m: MediaAsset) -> Path:
        if m.status == "processing":
            return raw_path(m.sha256)
        return settings.media_dir / f"{m.sha256}{ALLOWED_MIME.get(m.mime, '')}"

    def media_auth(db: Session, authorization, x_admin_token, token):
        if not is_admin(authorization, x_admin_token) and device_by_token(db, bearer(authorization) or token) is None:
            raise HTTPException(401, "Token erforderlich")

    @app.get("/api/media/{media_id}/file")
    def media_file(media_id: int, request: Request, db: Session = Depends(get_db),
                   authorization: str | None = Header(default=None), x_admin_token: str | None = Header(default=None),
                   token: str | None = None):
        media_auth(db, authorization, x_admin_token, token)
        m = db.get(MediaAsset, media_id)
        if m is None or not media_path(m).is_file():
            raise HTTPException(404, "Medium nicht gefunden")
        if m.status != "ready":
            raise HTTPException(409, "Medium wird noch konvertiert" if m.status == "processing" else "Konvertierung fehlgeschlagen")
        etag = f'"{m.sha256}"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        headers = {"ETag": etag, "Cache-Control": "public, max-age=31536000, immutable"}
        if m.mime == "image/svg+xml":
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
        return FileResponse(media_path(m), media_type=m.mime, filename=m.filename,
                            content_disposition_type="inline", headers=headers)

    @app.get("/api/media/{media_id}/thumb")
    def media_thumb(media_id: int, request: Request, db: Session = Depends(get_db),
                    authorization: str | None = Header(default=None), x_admin_token: str | None = Header(default=None),
                    token: str | None = None):
        media_auth(db, authorization, x_admin_token, token)
        m = db.get(MediaAsset, media_id)
        p = settings.media_dir / m.thumb_path if m is not None and m.thumb_path else None
        if p is None or not p.is_file():
            raise HTTPException(404, "Keine Vorschau vorhanden")
        etag = f'"{m.sha256}-t"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        return FileResponse(p, media_type="image/jpeg", headers={"ETag": etag, "Cache-Control": "public, max-age=86400"})

    @app.delete("/api/media/{media_id}", dependencies=[Depends(require_admin)], status_code=204)
    def delete_media(media_id: int, db: Session = Depends(get_db)):
        m = db.get(MediaAsset, media_id)
        if m is None:
            raise HTTPException(404, "Medium nicht gefunden")
        used_pl_ids = sorted(set(db.scalars(select(PlaylistEntry.playlist_id).where(PlaylistEntry.media_id == media_id)).all()))
        used_legacy_devs = list(db.scalars(select(PlaylistItem.device_id).where(PlaylistItem.media_id == media_id)).all())
        if used_pl_ids or used_legacy_devs:
            pl_names = db.scalars(select(Playlist.name).where(Playlist.id.in_(used_pl_ids))).all() if used_pl_ids else []
            dev_ids = set(used_legacy_devs)
            if used_pl_ids:
                dev_ids.update(db.scalars(select(Device.id).where(Device.default_playlist_id.in_(used_pl_ids))).all())
            raise HTTPException(409, {
                "detail": "Medium wird in Playlists verwendet",
                "playlists": sorted(pl_names),
                "devices": sorted(dev_ids),
            })
        paths = [media_path(m), raw_path(m.sha256)]
        if m.thumb_path:
            paths.append(settings.media_dir / m.thumb_path)
        db.delete(m)
        db.commit()
        for p in paths:
            p.unlink(missing_ok=True)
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
            eff_pl, eff_sched = resolve_effective_playlist(db, d, settings.tz)
            d.active_playlist_id = eff_pl.id if eff_pl else None
            d.active_schedule_id = eff_sched.id if eff_sched else None
            db.commit()
            await ws.send_json({"type": "hello", "status": d.status, "server_version": __version__})
            if d.status == "approved":
                db.refresh(d)
                await ws.send_json({"type": "config_updated", "version": d.config_version, "config": config_out(d, db)})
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
                        for k in ("current_view", "tv", "cache_ok", "config_version", "canva_page", "canva_pages", "canva_autoplay", "presentation_hold"):
                            if k in msg:
                                st[k] = msg[k]
                        if "canva_page" not in msg:
                            for ck in ("canva_page", "canva_pages", "canva_autoplay"):
                                st.pop(ck, None)
                        if msg.get("ip"):
                            d.ip = str(msg["ip"])
                        if msg.get("agent_version"):
                            d.agent_version = str(msg["agent_version"])
                        cid = msg.get("current_item_id")
                        if cid is None or db.get(PlaylistEntry, cid) is not None or db.get(PlaylistItem, cid) is not None:
                            st["current_item_id"] = cid
                            if cid is None or db.get(PlaylistItem, cid) is not None:
                                d.current_item_id = cid
                        if isinstance(msg.get("config_version"), int) and msg["config_version"] != d.config_version and d.status == "approved":
                            await ws.send_json({"type": "config_updated", "version": d.config_version, "config": config_out(d, db)})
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
        "ingest_media": ingest_media, "get_job_tasks": lambda: jobs,
        "ensure_default_playlist": ensure_default_playlist,
        "playlist_summary": playlist_summary,
        "content_schedule_out": content_schedule_out,
        "evaluate_and_push_device": evaluate_and_push_device,
        "push_playlist_to_affected": push_playlist_to_affected,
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
