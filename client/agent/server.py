"""Local HTTP server (127.0.0.1:8787): player, cache, state, SSE events, verse proxy."""
import asyncio
import json
import logging
import re
import time
import urllib.request
from html import unescape

import aiohttp
from aiohttp import web

from . import cache, verse_source

log = logging.getLogger("server")
FALLBACK_VERSE = {"text": "Denn Gott hat die Welt so sehr geliebt, dass er seinen einzigen Sohn gab.",
                  "ref": "Johannes 3,16", "source": "fallback"}


@web.middleware
async def no_store_player(req: web.Request, handler):
    """Player/board files change with every deploy: never serve them from Chromium's HTTP cache."""
    resp = await handler(req)
    if req.path.startswith("/player/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def make_app(agent) -> web.Application:
    app = web.Application(middlewares=[no_store_player])
    r = app.router
    r.add_get("/", index)
    r.add_static("/player", agent.paths.player_dir, follow_symlinks=False)
    r.add_get("/api/state", state)
    r.add_post("/api/view", set_view)
    r.add_post("/api/canva-state", canva_state)
    r.add_post("/api/presentation-state", presentation_state)
    r.add_get("/api/verse", verse)
    r.add_get("/verse", verse_v1)
    r.add_get("/events", events)
    r.add_get("/cache/{sha:[0-9a-f]{64}}", cache_file)
    r.add_get("/fonts/{name}", font)
    r.add_get("/api/canva-info", canva_info)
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


async def canva_state(req: web.Request) -> web.Response:
    body = await req.json()
    agent = req.app["agent"]
    page = int(body.get("page") or 0)
    pages = int(body.get("pages") or 0)
    agent.canva_page = page
    agent.canva_pages = pages
    if "autoplay" in body:
        agent.canva_autoplay = bool(body["autoplay"])
    await agent.send_status()
    return web.json_response({"ok": True})


async def presentation_state(req: web.Request) -> web.Response:
    body = await req.json()
    agent = req.app["agent"]
    if "hold" in body:
        agent.presentation_hold = bool(body["hold"])
        await agent.send_status()
    return web.json_response({"ok": True, "presentation_hold": agent.presentation_hold})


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


async def fetch_verse(session=None) -> dict:
    """German verse of the day (YouVersion, HFA) exactly like v1 board-server."""
    v = await asyncio.to_thread(verse_source.verse_of_the_day, {})
    if not v or not v.get("text"):
        raise ValueError("verse not found")
    ref = v.get("reference", "")
    if v.get("version"):
        ref = f"{ref} ({v['version']})"
    return {"text": v["text"], "ref": ref, "reference": v.get("reference", ""),
            "version": v.get("version", ""), "date": v.get("date", ""), "source": "live"}


async def verse_v1(req: web.Request) -> web.Response:
    """v1 board format for player/board/board.js."""
    try:
        v = await asyncio.to_thread(verse_source.verse_of_the_day, {})
    except Exception:
        v = None
    return web.json_response(dict(v, ok=True) if v else {"ok": False, "source": "error"},
                             headers={"Cache-Control": "no-store"})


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


# ---- Canva (port from legacy/v1 board-server.py) ----
CANVA_TTL = 1800
_canva_cache: dict = {}


def canva_embed_url(url: str) -> str:
    """Canva link (edit/view/watch/embed) -> https://www.canva.com/design/<id>/<token>/view?embed"""
    url = (url or "").strip()
    m = re.search(r"canva\.com/design/([^/?#]+)(?:/([^/?#]+))?", url)
    if not m:
        return url
    parts = ["https://www.canva.com/design", m.group(1)]
    if m.group(2) and m.group(2) not in ("view", "edit", "watch"):
        parts.append(m.group(2))
    return "/".join(parts) + "/view?embed"


def canva_parse_pages(html: str) -> int:
    ids = re.findall(r'"A\?":"i","a":"(P[A-Za-z0-9_-]{15})"', html)
    return len(dict.fromkeys(ids))


def canva_pages(url: str) -> int:
    now = time.time()
    hit = _canva_cache.get(url)
    if hit and now - hit[0] < CANVA_TTL:
        return hit[1]
    pages = 0
    try:
        rq = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) Chrome/130"})
        with urllib.request.urlopen(rq, timeout=10) as resp:
            pages = canva_parse_pages(resp.read().decode("utf-8", "replace"))
    except Exception as e:
        log.info("canva pages unreadable: %s", e)
    pages = max(pages, 1)
    _canva_cache[url] = (now if pages > 1 else now - CANVA_TTL + 120, pages)
    return pages


async def canva_info(req: web.Request) -> web.Response:
    embed = canva_embed_url(req.query.get("url", ""))
    pages = await asyncio.to_thread(canva_pages, embed) if "canva.com" in embed else 1
    return web.json_response({"embed_url": embed, "pages": pages}, headers={"Cache-Control": "no-store"})
