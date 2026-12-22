from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from .models import Base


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
    return engine, sessionmaker(engine, expire_on_commit=False)
