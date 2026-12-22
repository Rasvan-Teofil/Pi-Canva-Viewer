import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    data_dir: Path
    admin_token: str
    pairing_secret: str
    max_upload_mb: int
    static_dir: Path | None
    tz: str = "Europe/Berlin"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "hub.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def screenshot_dir(self) -> Path:
        return self.data_dir / "screenshots"


def load_settings() -> Settings:
    here = Path(__file__).resolve().parent
    static = os.getenv("STATIC_DIR")
    candidates = [Path(static)] if static else [here.parent / "static", here.parent.parent / "frontend" / "dist"]
    static_dir = next((c for c in candidates if (c / "index.html").is_file()), None)
    s = Settings(
        data_dir=Path(os.getenv("DATA_DIR", "/app/data")),
        # ADMIN_TOKEN per SPEC; ADMIN_PASSWORD accepted as alias
        admin_token=os.getenv("ADMIN_TOKEN") or os.getenv("ADMIN_PASSWORD") or "",
        pairing_secret=os.getenv("PAIRING_SECRET", ""),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "200")),
        static_dir=static_dir,
        tz=os.getenv("TZ", "Europe/Berlin") or "Europe/Berlin",
    )
    for d in (s.db_path.parent, s.media_dir, s.screenshot_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
