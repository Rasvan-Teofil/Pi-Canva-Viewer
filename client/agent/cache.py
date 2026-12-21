"""SHA-256 addressed media cache: delta sync + pruning."""
import hashlib
import logging
import os
from pathlib import Path

import aiohttp

log = logging.getLogger("cache")


def media_items(config: dict) -> dict[str, dict]:
    """sha256 -> media dict for all media referenced by the config."""
    return {it["media"]["sha256"]: it["media"] for it in config.get("items", []) if it.get("media")}


def cached(cache_dir: Path, sha: str) -> bool:
    return (cache_dir / sha).is_file()


async def sync(session: aiohttp.ClientSession, hub_url: str, token: str, cache_dir: Path, config: dict) -> bool:
    """Download missing media, verify hash, prune the rest. Returns True if all media is cached."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    wanted = media_items(config)
    ok = True
    for sha, m in wanted.items():
        if cached(cache_dir, sha):
            continue
        try:
            await _download(session, f"{hub_url}/api/media/{m['id']}/file", token, cache_dir / sha, sha)
        except Exception as e:
            log.warning("download media %s failed: %s", m["id"], e)
            ok = False
    prune(cache_dir, set(wanted))
    return ok


async def _download(session, url, token, target: Path, sha: str) -> None:
    tmp = target.with_name(target.name + ".part")
    h = hashlib.sha256()
    try:
        async with session.get(url, headers={"Authorization": f"Bearer {token}"}) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                async for chunk in r.content.iter_chunked(1 << 20):
                    h.update(chunk)
                    f.write(chunk)
        if h.hexdigest() != sha:
            raise ValueError("sha256 mismatch")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def prune(cache_dir: Path, keep: set[str]) -> list[str]:
    removed = []
    for p in cache_dir.iterdir():
        if p.is_file() and p.name not in keep:
            p.unlink()
            removed.append(p.name)
    return removed
