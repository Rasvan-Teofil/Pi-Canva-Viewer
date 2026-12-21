import os
import struct
import zlib

os.environ.setdefault("HUB_NO_AUTOAPP", "1")

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_png(w=4, h=3, seed=0):
    raw = b"".join(b"\x00" + bytes([seed % 256, 0, 0]) * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def make_mp4(size=4096):
    return b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + bytes(range(256)) * (size // 256)


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def _make(admin_token="", pairing_secret="", max_upload_mb=200):
        s = Settings(data_dir=tmp_path, admin_token=admin_token, pairing_secret=pairing_secret,
                     max_upload_mb=max_upload_mb, static_dir=None)
        for d in (s.db_path.parent, s.media_dir, s.screenshot_dir):
            d.mkdir(parents=True, exist_ok=True)
        c = TestClient(create_app(s))
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


def register(client, dev_id="pi-1", name="Church Space 1", **kw):
    r = client.post("/api/devices/register", json={"id": dev_id, "name": name, "agent_version": "0.1", **kw})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def approve(client, dev_id="pi-1", headers=None):
    r = client.patch(f"/api/devices/{dev_id}", json={"approved": True}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()
