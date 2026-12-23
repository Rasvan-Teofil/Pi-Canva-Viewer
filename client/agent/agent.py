"""Space Screen client agent: register, hub WebSocket, cache sync, local server."""
import asyncio
import json
import logging
import socket
import time
from datetime import datetime

import aiohttp
from aiohttp import web

from . import __version__, cache, cec, screenshot
from .config import ClientConfig, Paths
from .server import make_app

log = logging.getLogger("agent")


class Agent:
    def __init__(self, cfg: ClientConfig, paths: Paths | None = None, port: int = 8787, host: str = "127.0.0.1"):
        self.cfg, self.paths, self.port, self.host = cfg, paths or Paths(), port, host
        self.hub_config: dict = {}
        self.view = 0
        self.tv = "unknown"
        self.cache_ok = True
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self.session: aiohttp.ClientSession | None = None
        self.subscribers: set[asyncio.Queue] = set()
        self.started = time.monotonic()
        self.runner: web.AppRunner | None = None
        self._sync_lock = asyncio.Lock()
        self.reboot_cmd = ["systemctl", "reboot"]
        self.sync_cron = True
        self.canva_page = 0
        self.canva_pages = 0
        self.canva_autoplay = True
        self.presentation_hold = False

    # ---- helpers ----
    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.cfg.token}"}

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def emit(self, **ev) -> None:
        for q in self.subscribers:
            q.put_nowait(ev)

    @property
    def items(self) -> list[dict]:
        return [i for i in self.hub_config.get("items", []) if i.get("enabled", True)]

    def player_state(self) -> dict:
        items = []
        for it in self.items:
            m = it.get("media")
            items.append({**{k: it.get(k) for k in ("id", "type", "label", "url", "duration_s", "options")},
                          "src": f"/cache/{m['sha256']}" if m and cache.cached(self.paths.cache_dir, m["sha256"]) else None})
        fonts = self.paths.fonts_dir
        return {"version": self.hub_config.get("version", 0), "items": items,
                "nav_hide_s": self.hub_config.get("nav_hide_s", 3),
                "rotation_enabled": self.hub_config.get("rotation_enabled", True),
                "schedule": self.hub_config.get("schedule"), "current": self.view,
                "fonts": sorted(p.name for p in fonts.iterdir()) if fonts.is_dir() else []}

    # ---- registration ----
    async def register(self) -> None:
        body = {"id": self.cfg.device_id, "name": self.cfg.device_name, "agent_version": __version__,
                "pairing_secret": self.cfg.pairing_secret or None}
        async with self.session.post(f"{self.cfg.hub_url}/api/devices/register", json=body) as r:
            r.raise_for_status()
            data = await r.json()
        self.cfg.token, self.cfg.device_id = data["token"], data["device_id"]
        self.cfg.save(self.paths)
        log.info("registered as %s (%s)", self.cfg.device_id, data.get("status"))

    # ---- config ----
    def load_offline_config(self) -> None:
        try:
            self.hub_config = json.loads(self.paths.hub_config.read_text())
            log.info("loaded offline config v%s", self.hub_config.get("version"))
        except (OSError, ValueError):
            pass

    async def apply_config(self, config: dict) -> None:
        async with self._sync_lock:
            self.hub_config = config
            tmp = self.paths.hub_config.with_suffix(".tmp")
            tmp.write_text(json.dumps(config))
            tmp.replace(self.paths.hub_config)
            self.view = min(self.view, max(len(self.items) - 1, 0))
            self.emit(type="config")  # show text-only changes immediately
            self.cache_ok = await cache.sync(self.session, self.cfg.hub_url, self.cfg.token, self.paths.cache_dir, config)
            self.emit(type="config")
            if self.sync_cron:
                await asyncio.to_thread(cec.sync_crontab, config.get("schedule"))
        await self.send_status()

    async def set_view(self, index: int, emit: bool = True) -> None:
        self.view = max(0, min(index, max(len(self.items) - 1, 0)))
        self._clear_canva_state()
        if self.presentation_hold:
            self.presentation_hold = False
            self.emit(type="presentation_hold", enabled=False)
        if emit:
            self.emit(type="goto", index=self.view)
        await self.send_status()

    # ---- hub messages ----
    async def send(self, msg: dict) -> None:
        if self.ws is not None and not self.ws.closed:
            await self.ws.send_json(msg)

    def _clear_canva_state(self) -> None:
        self.canva_page = 0
        self.canva_pages = 0
        self.canva_autoplay = True

    async def send_status(self) -> None:
        item = self.items[self.view] if self.items else {}
        msg = {"type": "status", "current_view": item.get("label") or self.view,
               "current_item_id": item.get("id"), "config_version": self.hub_config.get("version", 0),
               "tv": self.tv, "cache_ok": self.cache_ok, "agent_version": __version__, "ip": local_ip(),
               "presentation_hold": self.presentation_hold}
        if item.get("type") == "canva":
            msg["canva_page"] = self.canva_page
            msg["canva_pages"] = self.canva_pages
            msg["canva_autoplay"] = self.canva_autoplay
        await self.send(msg)

    async def handle(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "config_updated":
            await self.apply_config(msg["config"] | {"version": msg.get("version", msg["config"].get("version"))})
        elif t == "command":
            ok, result, err = True, None, None
            try:
                result = await self.command(msg.get("action"), msg.get("args") or {})
            except Exception as e:
                ok, err = False, str(e)
                log.warning("command %s failed: %s", msg.get("action"), e)
            await self.send({"type": "command_result", "id": msg.get("id"), "ok": ok, "result": result, "error": err})
        elif t == "status_changed":
            log.info("device status -> %s", msg.get("status"))

    async def command(self, action: str, args: dict):
        if action in ("tv_on", "tv_off"):
            res = await cec.tv_power(action == "tv_on")
            if res["ok"]:
                self.tv = "on" if action == "tv_on" else "off"
                await self.send_status()
            else:
                raise RuntimeError(res["detail"])
            return res
        if action in ("goto", "switch_view"):
            idx = args.get("index")
            if idx is None and "item_id" in args:
                idx = next((i for i, it in enumerate(self.items) if it.get("id") == args["item_id"]), None)
            if idx is None and args.get("delta") is not None:
                n = len(self.items)
                if n < 1:
                    raise ValueError("keine Playlist-Einträge")
                idx = (self.view + int(args["delta"])) % n
            if idx is None:
                raise ValueError("goto needs args.index, item_id, or delta")
            await self.set_view(int(idx))
            return {"index": self.view}
        if action == "canva_step":
            delta = int(args.get("delta", 0))
            if not delta:
                raise ValueError("canva_step needs non-zero delta")
            item = self.items[self.view] if self.items else {}
            if item.get("type") != "canva":
                raise ValueError("aktueller Slide ist keine Canva-Präsentation")
            self.presentation_hold = True
            self.canva_autoplay = False
            self.emit(type="canva_step", delta=delta)
            self.emit(type="presentation_hold", enabled=True)
            self.emit(type="canva_autoplay", enabled=False)
            await self.send_status()
            return {"delta": delta, "presentation_hold": True}
        if action == "presentation_hold":
            enabled = bool(args.get("enabled", False))
            self.presentation_hold = enabled
            self.emit(type="presentation_hold", enabled=enabled)
            await self.send_status()
            return {"enabled": enabled}
        if action == "canva_autoplay":
            enabled = bool(args.get("enabled", True))
            item = self.items[self.view] if self.items else {}
            if item.get("type") != "canva":
                raise ValueError("aktueller Slide ist keine Canva-Präsentation")
            self.canva_autoplay = enabled
            self.emit(type="canva_autoplay", enabled=enabled)
            await self.send_status()
            return {"enabled": enabled}
        if action == "reload":
            self.emit(type="reload")
            return {"reloaded": True}
        if action == "screenshot":
            return {"size_bytes": await screenshot.take_and_upload(
                self.session, self.cfg.hub_url, self.cfg.device_id, self.cfg.token)}
        if action == "reboot":
            asyncio.get_running_loop().call_later(1, lambda: asyncio.create_task(
                asyncio.create_subprocess_exec(*self.reboot_cmd)))
            return {"rebooting": True}
        raise ValueError(f"unknown action {action}")

    # ---- connection loop ----
    async def connect_once(self) -> None:
        url = self.cfg.hub_url.replace("http", "ws", 1) + f"/ws/device/{self.cfg.device_id}"
        try:
            ws = await self.session.ws_connect(url, headers=self._auth(), heartbeat=None)
        except aiohttp.WSServerHandshakeError as e:
            if e.status in (401, 403):
                await self.register()
            raise
        self.ws = ws
        log.info("connected to hub")
        hb = asyncio.create_task(self.heartbeat_loop())
        try:
            await self.send_status()
            async for m in ws:
                if m.type == aiohttp.WSMsgType.TEXT:
                    try:
                        msg = json.loads(m.data)
                    except ValueError:
                        continue
                    asyncio.create_task(self._safe(msg))
        finally:
            hb.cancel()
            self.ws = None

    async def _safe(self, msg: dict) -> None:
        try:
            await self.handle(msg)
        except Exception:
            log.exception("handling %s failed", msg.get("type"))

    async def heartbeat_loop(self, interval: float = 15) -> None:
        while True:
            await self.send({"type": "heartbeat", "ts": datetime.now().astimezone().isoformat(),
                             "uptime_s": int(time.monotonic() - self.started)})
            await asyncio.sleep(interval)

    async def hub_loop(self) -> None:
        delay = 1.0
        while True:
            t0 = time.monotonic()
            try:
                if not self.cfg.token:
                    await self.register()
                await self.connect_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("hub connection: %s", e)
            delay = 1.0 if time.monotonic() - t0 > 60 else min(delay * 2, 30)
            await asyncio.sleep(delay)

    # ---- lifecycle ----
    async def start_local(self) -> None:
        self.paths.ensure()
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=120))
        self.load_offline_config()
        self.runner = web.AppRunner(make_app(self))
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.host, self.port)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        for q in self.subscribers:
            q.put_nowait(None)
        if self.runner:
            await self.runner.cleanup()
        if self.session:
            await self.session.close()

    async def run(self) -> None:
        await self.start_local()
        try:
            await self.hub_loop()
        finally:
            await self.stop()


def local_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return None
