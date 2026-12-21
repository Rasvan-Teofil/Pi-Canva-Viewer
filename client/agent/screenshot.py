"""Wayland screenshot (grim, scrot fallback) + upload."""
import asyncio
import logging
import os
import tempfile
from pathlib import Path

import aiohttp

log = logging.getLogger("screenshot")


def _env() -> dict:
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
    env.setdefault("WAYLAND_DISPLAY", "wayland-0")
    env.setdefault("DISPLAY", ":0")
    return env


async def capture() -> bytes:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "s.png"
        err = ""
        for cmd in (["grim", "-s", "0.5", str(out)], ["scrot", "-o", str(out)]):
            try:
                p = await asyncio.create_subprocess_exec(
                    *cmd, env=_env(), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
                _, e = await asyncio.wait_for(p.communicate(), 20)
                if p.returncode == 0 and out.is_file():
                    return out.read_bytes()
                err = e.decode(errors="replace").strip()
            except FileNotFoundError:
                err = f"{cmd[0]} not installed"
            log.warning("%s failed: %s", cmd[0], err)
        raise RuntimeError(f"screenshot failed: {err}")


async def upload(session: aiohttp.ClientSession, hub_url: str, device_id: str, token: str, png: bytes) -> None:
    form = aiohttp.FormData()
    form.add_field("file", png, filename="screenshot.png", content_type="image/png")
    async with session.post(f"{hub_url}/api/devices/{device_id}/screenshot", data=form,
                            headers={"Authorization": f"Bearer {token}"}) as r:
        r.raise_for_status()


async def take_and_upload(session, hub_url, device_id, token) -> int:
    png = await capture()
    await upload(session, hub_url, device_id, token, png)
    return len(png)
