from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from .models import Base, Device, Playlist, PlaylistEntry


def _migrate(engine):
    """Sichere, idempotente SQLite-Migrationen (laufende DBs bleiben nutzbar)."""
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(media_assets)").fetchall()}
        if "folder" not in cols:
            conn.exec_driver_sql("ALTER TABLE media_assets ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
        if "status" not in cols:
            conn.exec_driver_sql("ALTER TABLE media_assets ADD COLUMN status TEXT NOT NULL DEFAULT 'ready'")
        if "error_message" not in cols:
            conn.exec_driver_sql("ALTER TABLE media_assets ADD COLUMN error_message TEXT")
        if "thumb_path" not in cols:
            conn.exec_driver_sql("ALTER TABLE media_assets ADD COLUMN thumb_path TEXT")

        dcols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(devices)").fetchall()}
        if "default_playlist_id" not in dcols:
            conn.exec_driver_sql(
                "ALTER TABLE devices ADD COLUMN default_playlist_id INTEGER REFERENCES playlists(id) ON DELETE SET NULL"
            )
        if "active_playlist_id" not in dcols:
            conn.exec_driver_sql("ALTER TABLE devices ADD COLUMN active_playlist_id INTEGER")
        if "active_schedule_id" not in dcols:
            conn.exec_driver_sql("ALTER TABLE devices ADD COLUMN active_schedule_id INTEGER")
        if "location" not in dcols:
            conn.exec_driver_sql("ALTER TABLE devices ADD COLUMN location TEXT")


def infer_location(device_id: str, name: str = "", room: str | None = None) -> str | None:
    """Heuristik für bestehende Geräte (id/Name/Raum)."""
    blob = f"{device_id} {name or ''} {room or ''}".lower()
    if "pilgram" in blob or "bistro" in blob:
        return "Pilgrams"
    if "space" in blob or "celebration" in blob or "lead-team" in blob or "lead_team" in blob:
        return "Space"
    return None


def _migrate_device_locations(SessionLocal):
    with SessionLocal() as db:
        changed = False
        for d in db.scalars(select(Device)).all():
            if d.location:
                continue
            guess = infer_location(d.id, d.name or "", d.room)
            if guess:
                d.location = guess
                changed = True
        if changed:
            db.commit()


def _unique_playlist_name(db, base_name: str) -> str:
    base = (base_name or "Playlist").strip() or "Playlist"
    existing = {n.casefold() for n in db.scalars(select(Playlist.name)).all()}
    if base.casefold() not in existing:
        return base
    i = 2
    while f"{base} ({i})".casefold() in existing:
        i += 1
    return f"{base} ({i})"


def _migrate_legacy_playlists(SessionLocal):
    """Überführt bestehende per-Device PlaylistItems verlustfrei in wiederverwendbare Playlists."""
    with SessionLocal() as db:
        devices = db.scalars(
            select(Device).where(Device.default_playlist_id.is_(None)).order_by(Device.created_at)
        ).all()
        changed = False
        for d in devices:
            if not d.items:
                continue
            pl = Playlist(name=_unique_playlist_name(db, d.name or d.id), description="")
            db.add(pl)
            db.flush()
            for pos, it in enumerate(sorted(d.items, key=lambda x: x.position)):
                pl.entries.append(PlaylistEntry(
                    position=pos,
                    type=it.type,
                    label=it.label,
                    media_id=it.media_id,
                    url=it.url,
                    duration_s=it.duration_s,
                    options=dict(it.options or {}),
                    enabled=it.enabled,
                ))
            d.default_playlist_id = pl.id
            d.active_playlist_id = pl.id
            d.current_item_id = None
            d.items.clear()
            changed = True
        if changed:
            db.commit()


def make_engine(db_path):
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    _migrate(engine)
    SessionLocal = sessionmaker(engine, expire_on_commit=False)
    _migrate_legacy_playlists(SessionLocal)
    _migrate_device_locations(SessionLocal)
    return engine, SessionLocal
