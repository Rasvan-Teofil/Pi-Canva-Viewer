import asyncio
import json

import aiohttp

from agent import cache, cec
from agent.config import ClientConfig

from conftest import PNG, SHA, hub_config


async def test_register_persists_config(agent, hub, paths):
    await agent.register()
    assert hub.registered[0]["id"] == "pi-1" and hub.registered[0]["pairing_secret"] == "s3"
    saved = json.loads(paths.client_json.read_text())
    assert saved["token"] == "tok-123" and saved["device_id"] == "pi-1" and saved["hub_url"] == hub.url
    assert ClientConfig.load(paths).token == "tok-123"


async def test_cache_sync_verify_prune(agent, hub, paths):
    (paths.cache_dir / ("0" * 64)).write_bytes(b"stale")
    agent.cfg.token = "tok"
    assert await cache.sync(agent.session, hub.url, "tok", paths.cache_dir, hub_config())
    assert (paths.cache_dir / SHA).read_bytes() == PNG
    assert not (paths.cache_dir / ("0" * 64)).exists()
    assert hub.auth[-1] == "Bearer tok"
    n = len(hub.auth)
    await cache.sync(agent.session, hub.url, "tok", paths.cache_dir, hub_config())
    assert len(hub.auth) == n  # delta: no re-download
    await cache.sync(agent.session, hub.url, "tok", paths.cache_dir, hub_config(items=[]))
    assert list(paths.cache_dir.iterdir()) == []


async def test_cache_rejects_hash_mismatch(agent, hub, paths):
    hub.media[1] = b"corrupt"
    assert not await cache.sync(agent.session, hub.url, "tok", paths.cache_dir, hub_config())
    assert list(paths.cache_dir.iterdir()) == []


def test_cron_lines_and_merge(tmp_path):
    sched = {"tv_on": "07:30", "tv_off": "21:05", "days": "1-5", "enabled": True}
    lines = cec.cron_lines(sched, python="/py", client_dir=tmp_path)
    assert lines[0] == f"30 7 * * 1-5 cd {tmp_path} && /py -m agent.cec tv_on # space-screen-cec"
    assert lines[1].startswith("5 21 * * 1-5") and lines[1].endswith("tv_off # space-screen-cec")
    old = "0 3 * * * backup\n" + lines[0].replace("30 7", "1 1") + "\n"
    merged = cec.merge_crontab(old, lines)
    assert merged.count("space-screen-cec") == 2 and "0 3 * * * backup" in merged and "1 1 *" not in merged
    assert cec.merge_crontab(merged, cec.cron_lines({**sched, "enabled": False})) == "0 3 * * * backup\n"
    assert cec.merge_crontab("", []) == ""


async def test_tv_power_without_hardware(monkeypatch):
    monkeypatch.setattr(cec.shutil, "which", lambda _: None)
    res = await cec.tv_power(True)
    assert res["ok"] is False and res["tool"] is None


async def test_ws_dispatch(agent, hub, paths, monkeypatch):
    calls = []

    async def fake_power(on):
        calls.append(on)
        return {"ok": True, "tool": "cec-ctl", "detail": ""}

    monkeypatch.setattr(cec, "tv_power", fake_power)
    agent.cfg.token = "tok"
    task = asyncio.create_task(agent.connect_once())
    await asyncio.wait_for(hub.connected.wait(), 3)
    assert hub.auth[-1] == "Bearer tok"
    await hub.expect("status")
    q = agent.subscribe()

    await hub.ws.send_json({"type": "config_updated", "version": 4, "config": hub_config(4)})
    st = await hub.expect("status")
    assert st["config_version"] == 4 and st["current_item_id"] == 10
    assert (paths.cache_dir / SHA).is_file() and json.loads(paths.hub_config.read_text())["version"] == 4

    async def cmd(i, action, args=None):
        await hub.ws.send_json({"type": "command", "id": i, "action": action, "args": args or {}})
        return await hub.expect("command_result")

    r = await cmd("c1", "goto", {"index": 1})
    assert r["id"] == "c1" and r["ok"] and agent.view == 1
    assert (await cmd("c1b", "goto", {"delta": 1}))["ok"] and agent.view == 0
    assert (await cmd("c1c", "goto", {"delta": -1}))["ok"] and agent.view == 1
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert {"type": "goto", "index": 1} in events

    r = await cmd("c2", "reload")
    assert r["ok"] and q.get_nowait() == {"type": "reload"}
    assert (await cmd("c3", "tv_off"))["ok"] and (await cmd("c4", "tv_on"))["ok"]
    assert calls == [False, True] and agent.tv == "on"
    assert not (await cmd("c5", "bogus"))["ok"]
    assert (await cmd("c6", "switch_view", {"item_id": 10}))["ok"] and agent.view == 0
    task.cancel()


async def test_canva_commands(agent):
    agent.hub_config = hub_config(
        items=[{"id": 20, "type": "canva", "label": "Deck", "url": "https://www.canva.com/design/X/Y/view",
                "enabled": True, "duration_s": 60, "options": {}, "media": None}],
    )
    agent.view = 0
    q = agent.subscribe()
    res = await agent.command("canva_step", {"delta": 1})
    assert res["delta"] == 1 and res["presentation_hold"] is True and agent.presentation_hold
    events = {q.get_nowait()["type"] for _ in range(3)}
    assert events == {"canva_step", "presentation_hold", "canva_autoplay"}
    assert (await agent.command("canva_autoplay", {"enabled": False})) == {"enabled": False}
    assert not agent.canva_autoplay
    assert q.get_nowait() == {"type": "canva_autoplay", "enabled": False}
    try:
        await agent.command("canva_step", {"delta": 0})
        assert False, "expected ValueError"
    except ValueError:
        pass


async def test_local_server_state_and_events(agent, paths, monkeypatch):
    from agent import server

    async def offline(_):
        raise OSError("offline")

    monkeypatch.setattr(server, "fetch_verse", offline)
    agent.cfg.token = "tok"
    agent.hub_config = hub_config(7)
    (paths.cache_dir / SHA).write_bytes(PNG)
    base = f"http://127.0.0.1:{agent.port}"
    async with aiohttp.ClientSession() as s:
        st = await (await s.get(f"{base}/api/state")).json()
        assert st["version"] == 7 and st["nav_hide_s"] == 3 and st["schedule"]["days"] == "1-5"
        assert st["items"][0]["src"] == f"/cache/{SHA}" and st["items"][1]["options"]["zoom"] == 1.5
        r = await s.get(base + st["items"][0]["src"])
        assert r.content_type == "image/png" and await r.read() == PNG
        assert "<script" in await (await s.get(f"{base}/")).text()
        pj = await s.get(f"{base}/player/player.js")
        assert pj.status == 200 and pj.headers["Cache-Control"] == "no-store"
        async with s.get(f"{base}/events") as ev:
            await asyncio.sleep(0.1)
            agent.emit(type="goto", index=1)
            line = b""
            while b"goto" not in line:
                line = await asyncio.wait_for(ev.content.readline(), 2)
            assert json.loads(line[6:]) == {"type": "goto", "index": 1}
        await s.post(f"{base}/api/view", json={"index": 1})
        assert agent.view == 1
        v = await (await s.get(f"{base}/api/verse")).json()
        assert v["text"] and v["ref"] and v["source"] == "fallback"
