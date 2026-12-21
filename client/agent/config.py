"""Local config + paths."""
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

FIELDS = ("hub_url", "device_id", "device_name", "room", "token", "pairing_secret")


@dataclass
class Paths:
    config_dir: Path = field(default_factory=lambda: Path.home() / ".config/space-screen")
    cache_dir: Path = field(default_factory=lambda: Path.home() / ".local/share/space-screen/cache")
    fonts_dir: Path = field(default_factory=lambda: Path.home() / ".config/pi-screen/fonts")
    player_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent / "player")

    @property
    def client_json(self) -> Path:
        return self.config_dir / "client.json"

    @property
    def hub_config(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def verse_json(self) -> Path:
        return self.config_dir / "verse.json"

    def ensure(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)


@dataclass
class ClientConfig:
    hub_url: str = ""
    device_id: str = ""
    device_name: str = ""
    room: str = ""
    token: str = ""
    pairing_secret: str = ""

    @classmethod
    def load(cls, paths: Paths) -> "ClientConfig":
        data = {}
        if paths.client_json.is_file():
            data = json.loads(paths.client_json.read_text())
        cfg = cls(**{k: str(data.get(k) or "") for k in FIELDS})
        cfg.hub_url = (os.getenv("HUB_URL") or cfg.hub_url).rstrip("/")
        cfg.device_name = os.getenv("DEVICE_NAME") or cfg.device_name
        cfg.room = os.getenv("DEVICE_ROOM") or cfg.room
        cfg.pairing_secret = os.getenv("PAIRING_SECRET") or cfg.pairing_secret
        cfg.device_id = cfg.device_id or str(uuid.uuid4())
        cfg.device_name = cfg.device_name or cfg.device_id[:8]
        return cfg

    def save(self, paths: Paths) -> None:
        paths.ensure()
        tmp = paths.client_json.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(paths.client_json)
