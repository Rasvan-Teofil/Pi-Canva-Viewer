import asyncio
import hashlib
import sys
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.agent import Agent  # noqa: E402
from agent.config import ClientConfig, Paths  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 50
SHA = hashlib.sha256(PNG).hexdigest()


class FakeHub:
    def __init__(self):
        self.registered = []
        self.received = asyncio.Queue()
        self.ws: web.WebSocketResponse | None = None
        self.connected = asyncio.Event()
        self.media = {1: PNG}
        self.auth = []
        app = web.Application()
        app.router.add_post("/api/devices/register", self.register)
        app.router.add_get("/api/media/{id}/file", self.media_file)
        app.router.add_get("/ws/device/{id}", self.ws_handler)
        self.app = app

    async def register(self, req):
        body = await req.json()
        self.registered.append(body)
        return web.json_response({"device_id": body["id"], "token": "tok-123", "status": "pending"})

    async def media_file(self, req):
        self.auth.append(req.headers.get("Authorization"))
        return web.Response(body=self.media[int(req.match_info["id"])])

    async def ws_handler(self, req):
        self.auth.append(req.headers.get("Authorization"))
        ws = web.WebSocketResponse()
        await ws.prepare(req)
        self.ws = ws
        self.connected.set()
        async for m in ws:
            await self.received.put(m.json())
        return ws

    async def expect(self, type_, timeout=3):
        while True:
            m = await asyncio.wait_for(self.received.get(), timeout)
            if m["type"] == type_:
                return m


def hub_config(version=1, items=None):
    items = items if items is not None else [
        {"id": 10, "type": "image", "label": "Bild", "enabled": True, "duration_s": 5, "options": {},
         "media": {"id": 1, "sha256": SHA, "mime": "image/png"}},
        {"id": 11, "type": "web_embed", "label": "Notion", "url": "https://x.y", "enabled": True,
         "duration_s": 10, "options": {"zoom": 1.5, "reload_minutes": 5}, "media": None},
    ]
    return {"version": version, "items": items, "nav_hide_s": 3, "rotation_enabled": True,
            "schedule": {"tv_on": "07:30", "tv_off": "21:00", "days": "1-5", "enabled": True}}


@pytest.fixture
def paths(tmp_path):
    p = Paths(tmp_path / "cfg", tmp_path / "cache", tmp_path / "fonts")
    p.ensure()
    return p


@pytest.fixture
async def hub():
    h = FakeHub()
    srv = TestServer(h.app)
    await srv.start_server()
    h.url = str(srv.make_url("")).rstrip("/")
    yield h
    await srv.close()


@pytest.fixture
async def agent(hub, paths):
    cfg = ClientConfig(hub_url=hub.url, device_id="pi-1", device_name="Test", pairing_secret="s3")
    a = Agent(cfg, paths, port=0)
    a.sync_cron = False
    await a.start_local()
    yield a
    await a.stop()
