"""Local HTTP server (127.0.0.1:8787): player, cache, state, SSE events, verse proxy."""
import asyncio
import json
import logging
import re
from html import unescape

import aiohttp
from aiohttp import web

from . import cache

log = logging.getLogger("server")
FALLBACK_VERSE = {"text": "Denn Gott hat die Welt so sehr geliebt, dass er seinen einzigen Sohn gab.",
                  "ref": "Johannes 3,16", "source": "fallback"}


def make_app(agent) -> web.Application:
    app = web.Application()
    r = app.router
    r.add_get("/", index)
    r.add_static("/player", agent.paths.player_dir, follow_symlinks=False)
    r.add_get("/api/state", state)
    r.add_post("/api/view", set_view)
    r.add_get("/api/verse", verse)
    r.add_get("/events", events)
    r.add_get("/cache/{sha:[0-9a-f]{64}}", cache_file)
    r.add_get("/fonts/{name}", font)
    app["agent"] = agent
    return app


async def index(req: web.Request) -> web.StreamResponse:
    return web.FileResponse(req.app["agent"].paths.player_dir / "index.html", headers={"Cache-Control": "no-store"})


async def state(req: web.Request) -> web.Response:
    return web.json_response(req.app["agent"].player_state(), headers={"Cache-Control": "no-store"})


async def set_view(req: web.Request) -> web.Response:
    body = await req.json()
    await req.app["agent"].set_view(int(body.get("index", 0)), emit=False)
    return web.json_response({"ok": True})


async def events(req: web.Request) -> web.StreamResponse:
    agent = req.app["agent"]
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
    await resp.prepare(req)
    q = agent.subscribe()
    try:
        await resp.write(b"retry: 1000\n\n")
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), 15)
                if ev is None:
                    break
                await resp.write(f"data: {json.dumps(ev)}\n\n".encode())
            except asyncio.TimeoutError:
                await resp.write(b": ka\n\n")
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        agent.unsubscribe(q)
    return resp


async def cache_file(req: web.Request) -> web.StreamResponse:
    agent = req.app["agent"]
    sha = req.match_info["sha"]
    path = agent.paths.cache_dir / sha
    mime = cache.media_items(agent.hub_config).get(sha, {}).get("mime")
    if not path.is_file() or not mime:
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Content-Type": mime, "Cache-Control": "public, max-age=31536000, immutable"})


def _fonts(agent) -> list[str]:
    d = agent.paths.fonts_dir
    return sorted(p.name for p in d.iterdir() if p.suffix.lower() in (".otf", ".ttf", ".woff2")) if d.is_dir() else []


async def font(req: web.Request) -> web.StreamResponse:
    agent = req.app["agent"]
    name = req.match_info["name"]
    if name not in _fonts(agent):
        raise web.HTTPNotFound()
    return web.FileResponse(agent.paths.fonts_dir / name)


def _meta(html: str, prop: str) -> str:
    m = re.search(rf'<meta[^>]+property="{prop}"[^>]+content="([^"]*)"', html) or \
        re.search(rf'<meta[^>]+content="([^"]*)"[^>]+property="{prop}"', html)
    return unescape(m.group(1)).strip() if m else ""


async def fetch_verse(session: aiohttp.ClientSession) -> dict:
    async with session.get("https://www.bible.com/verse-of-the-day", timeout=aiohttp.ClientTimeout(total=6)) as r:
        r.raise_for_status()
        html = await r.text()
    text, title = _meta(html, "og:description"), _meta(html, "og:title")
    ref = re.sub(r"^.*?[-–:]\s*", "", title) if " - " in title else title
    if not text:
        raise ValueError("verse not found")
    return {"text": text, "ref": ref, "source": "live"}


async def verse(req: web.Request) -> web.Response:
    agent = req.app["agent"]
    path = agent.paths.verse_json
    try:
        data = await fetch_verse(agent.session)
        path.write_text(json.dumps(data))
    except Exception as e:
        log.info("verse offline: %s", e)
        try:
            data = {**json.loads(path.read_text()), "source": "cache"}
        except Exception:
            data = FALLBACK_VERSE
    return web.json_response(data)
