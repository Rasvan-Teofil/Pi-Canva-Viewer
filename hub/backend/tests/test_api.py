from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

from conftest import approve, make_png, register


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok" and j["devices"] == 0 and j["version"]


def test_root_info_without_frontend(client):
    r = client.get("/")
    assert r.status_code == 200 and "/docs" in r.text
    assert client.get("/api/nope").status_code == 404


def test_device_location_inference_and_patch(client):
    from app.db import infer_location

    assert infer_location("lead-team-space", "Lead-Team Space") == "Space"
    assert infer_location("celebration-space", "Celebration Space") == "Space"
    assert infer_location("pilgrams-bistro", "Pilgrams-Bistro") == "Pilgrams"
    register(client, dev_id="pilgrams-bistro", name="Pilgrams-Bistro")
    d = approve(client, dev_id="pilgrams-bistro")
    assert d["location"] == "Pilgrams"
    r = client.patch("/api/devices/pilgrams-bistro", json={"location": "Space"})
    assert r.status_code == 200 and r.json()["location"] == "Space"
    assert client.patch("/api/devices/pilgrams-bistro", json={"location": "Andere"}).status_code == 422


def test_register_and_patch(client):
    tok = register(client)
    assert len(tok) > 20
    devs = client.get("/api/devices").json()
    assert len(devs) == 1
    d = devs[0]
    assert d["status"] == "pending" and d["online"] is False and d["playlist_count"] == 0
    d = approve(client)
    assert d["status"] == "approved"
    r = client.patch("/api/devices/pi-1", json={"name": "Foyer", "room": "Church Space", "nav_hide_s": 5, "rotation_enabled": False})
    j = r.json()
    assert j["name"] == "Foyer" and j["room"] == "Church Space" and j["nav_hide_s"] == 5 and j["rotation_enabled"] is False
    assert j["config_version"] == 1
    # re-register rotates token, keeps status
    tok2 = register(client)
    assert tok2 != tok
    assert client.get("/api/devices/pi-1").json()["status"] == "approved"
    assert client.get("/api/health").json()["devices"] == 1
    assert client.delete("/api/devices/pi-1").status_code == 204
    assert client.get("/api/devices/pi-1").status_code == 404


def test_pairing_secret(make_client):
    c = make_client(pairing_secret="s3cret")
    assert c.post("/api/devices/register", json={"id": "x"}).status_code == 403
    assert c.post("/api/devices/register", json={"id": "x", "pairing_secret": "bad"}).status_code == 403
    assert c.post("/api/devices/register", json={"id": "x", "pairing_secret": "s3cret"}).status_code == 200


def test_disabled_device_cannot_register(client):
    register(client)
    client.patch("/api/devices/pi-1", json={"status": "disabled"})
    assert client.post("/api/devices/register", json={"id": "pi-1"}).status_code == 403


def test_media_upload_dedup_download_delete(client):
    png = make_png()
    r = client.post("/api/media", files={"file": ("a.png", png, "image/png")})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["mime"] == "image/png" and m["width"] == 4 and m["height"] == 3 and not m["deduplicated"]
    r2 = client.post("/api/media", files={"file": ("copy.png", png, "image/png")})
    assert r2.status_code == 200 and r2.json()["deduplicated"] and r2.json()["id"] == m["id"]
    rv = client.post("/api/media", files={"file": ("v.txt", b"hello world", "text/plain")})
    assert rv.status_code == 415
    assert len(client.get("/api/media").json()) == 1
    # bad type
    assert client.post("/api/media", files={"file": ("x.txt", b"hello world", "text/plain")}).status_code == 415
    # download + etag + range
    f = client.get(f"/api/media/{m['id']}/file")
    assert f.status_code == 200 and f.content == png and f.headers["etag"] == f'"{m["sha256"]}"'
    assert client.get(f"/api/media/{m['id']}/file", headers={"If-None-Match": f'"{m["sha256"]}"'}).status_code == 304
    rg = client.get(f"/api/media/{m['id']}/file", headers={"Range": "bytes=0-9"})
    assert rg.status_code == 206 and rg.content == png[:10]
    assert client.delete(f"/api/media/{m['id']}").status_code == 204
    assert client.get(f"/api/media/{m['id']}/file").status_code == 404
    assert len(client.get("/api/media").json()) == 0


def test_upload_size_limit(make_client):
    c = make_client(max_upload_mb=0)
    assert c.post("/api/media", files={"file": ("a.png", make_png(), "image/png")}).status_code == 413


def test_config_put_get_pushes_ws(client):
    tok = register(client)
    approve(client)
    m = client.post("/api/media", files={"file": ("a.png", make_png(), "image/png")}).json()
    with client.websocket_connect(f"/ws/device/pi-1?token={tok}") as ws:
        assert ws.receive_json()["type"] == "hello"
        initial = ws.receive_json()
        assert initial["type"] == "config_updated" and initial["version"] == 0
        assert client.get("/api/devices/pi-1").json()["online"] is True
        cfg = {
            "items": [
                {"type": "image", "label": "Welcome", "media_id": m["id"], "duration_s": 10, "options": {"fit": "cover"}},
                {"type": "canva", "label": "Church-Loop", "url": "https://www.canva.com/design/x/view?embed"},
                {"type": "web_embed", "label": "Notion-Volunteers", "url": "https://icfhn.notion.site/x", "options": {"zoom": 1.6}},
                {"type": "verse_board", "label": "Vers"},
            ],
            "schedule": {"tv_on": "07:30", "tv_off": "21:00", "days": "1-5", "enabled": True},
            "nav_hide_s": 3,
        }
        r = client.put("/api/devices/pi-1/config", json=cfg)
        assert r.status_code == 200, r.text
        assert r.json()["version"] == 1 and r.json()["pushed"] is True
        ev = ws.receive_json()
        assert ev["type"] == "config_updated" and ev["version"] == 1
        items = ev["config"]["items"]
        assert [i["type"] for i in items] == ["image", "canva", "web_embed", "verse_board"]
        assert items[0]["media"]["sha256"] == m["sha256"]
        assert items[0]["media"]["url"] == f"/api/media/{m['id']}/file"
        assert ev["config"]["schedule"]["tv_off"] == "21:00"
        # device token can download media and read own config
        assert client.get(f"/api/media/{m['id']}/file", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
        ws.send_json({"type": "status", "config_version": 1, "current_item_id": items[1]["id"], "current_view": "Church-Loop", "tv": "on"})
        ws.send_json({"type": "heartbeat", "ts": "x", "uptime_s": 5})
        assert ws.receive_json()["type"] == "heartbeat_ack"
        d = client.get("/api/devices/pi-1").json()
        assert d["current_view"] == "Church-Loop" and d["current_item_id"] == items[1]["id"] and d["playlist_count"] == 4
    got = client.get("/api/devices/pi-1/config").json()
    assert got["version"] == 1 and len(got["items"]) == 4
    assert client.get("/api/devices/pi-1").json()["online"] is False
    # referenced media cannot be deleted
    assert client.delete(f"/api/media/{m['id']}").status_code == 409
    # validation
    assert client.put("/api/devices/pi-1/config", json={"items": [{"type": "image"}]}).status_code == 422
    assert client.put("/api/devices/pi-1/config", json={"schedule": {"tv_on": "25:00"}}).status_code == 422
    # replacing playlist frees media
    assert client.put("/api/devices/pi-1/config", json={"items": []}).json()["version"] == 2
    assert client.delete(f"/api/media/{m['id']}").status_code == 204


def test_ws_auth(client):
    register(client)
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/device/pi-1?token=wrong") as ws:
            ws.receive_json()


def test_ws_bearer_header_and_pending_gets_no_config(client):
    tok = register(client)
    with client.websocket_connect("/ws/device/pi-1", headers={"Authorization": f"Bearer {tok}"}) as ws:
        hello = ws.receive_json()
        assert hello["status"] == "pending"
        approve(client)  # approval pushes config
        assert ws.receive_json()["type"] == "config_updated"


def test_remote_spa_route(tmp_path):
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        pytest.skip("frontend dist not built")
    s = Settings(data_dir=tmp_path, admin_token="", pairing_secret="", max_upload_mb=200, static_dir=dist)
    for d in (s.db_path.parent, s.media_dir, s.screenshot_dir):
        d.mkdir(parents=True, exist_ok=True)
    with TestClient(create_app(s)) as tc:
        r = tc.get("/remote")
        assert r.status_code == 200 and "text/html" in (r.headers.get("content-type") or "")
        assert "root" in r.text


def test_command_goto_delta_and_canva(client):
    tok = register(client)
    approve(client)
    with client.websocket_connect(f"/ws/device/pi-1?token={tok}") as ws:
        ws.receive_json()
        ws.receive_json()
        r = client.post("/api/devices/pi-1/command", json={"action": "goto", "args": {"delta": -1}})
        assert r.status_code == 202
        cmd = ws.receive_json()
        assert cmd["action"] == "goto" and cmd["args"] == {"delta": -1}
        r2 = client.post("/api/devices/pi-1/command", json={"action": "canva_step", "args": {"delta": 1}})
        assert r2.status_code == 202
        assert ws.receive_json()["action"] == "canva_step"


def test_device_status_canva_fields(client):
    tok = register(client)
    approve(client)
    pl = client.post("/api/playlists", json={"name": "P", "items": [
        {"type": "canva", "label": "K", "url": "https://www.canva.com/design/A/B/view", "duration_s": 30, "enabled": True},
    ]}).json()
    client.patch("/api/devices/pi-1", json={"default_playlist_id": pl["id"]})
    with client.websocket_connect(f"/ws/device/pi-1?token={tok}") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "status", "current_view": "K", "current_item_id": pl["items"][0]["id"],
                      "canva_page": 2, "canva_pages": 5, "canva_autoplay": False})
    d = client.get("/api/devices/pi-1").json()
    assert d["canva_page"] == 2 and d["canva_pages"] == 5 and d["canva_autoplay"] is False
    assert d["current_item"]["type"] == "canva"


def test_command_roundtrip(client):
    tok = register(client)
    approve(client)
    assert client.post("/api/devices/pi-1/command", json={"action": "tv_on"}).status_code == 503
    with client.websocket_connect(f"/ws/device/pi-1?token={tok}") as ws:
        ws.receive_json(); ws.receive_json()
        r = client.post("/api/devices/pi-1/command", json={"action": "switch_view", "payload": {"item_id": 4}})
        assert r.status_code == 202
        cid = r.json()["id"]
        cmd = ws.receive_json()
        assert cmd == {"type": "command", "id": cid, "action": "goto", "args": {"item_id": 4}}
        ws.send_json({"type": "command_result", "id": cid, "ok": True, "result": "switched"})
        ws.send_json({"type": "heartbeat"})
        ws.receive_json()  # ack ensures result processed
        res = client.get(f"/api/devices/pi-1/command/{cid}").json()
        assert res["state"] == "ok" and res["result"] == "switched"
        assert client.post("/api/devices/pi-1/command", json={"action": "explode"}).status_code == 422


def test_command_pending_device_409(client):
    register(client)
    assert client.post("/api/devices/pi-1/command", json={"action": "reload"}).status_code == 409


def test_screenshot(client):
    tok = register(client)
    assert client.get("/api/devices/pi-1/screenshot").status_code == 404
    png = make_png(8, 8)
    assert client.post("/api/devices/pi-1/screenshot", files={"file": ("s.png", png, "image/png")}).status_code == 401
    r = client.post("/api/devices/pi-1/screenshot", files={"file": ("s.png", png, "image/png")}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.text
    g = client.get("/api/devices/pi-1/screenshot")
    assert g.status_code == 200 and g.content == png
    assert client.get("/api/devices/pi-1").json()["has_screenshot"] is True


def test_admin_token(make_client):
    c = make_client(admin_token="topsecret")
    h = {"Authorization": "Bearer topsecret"}
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/devices").status_code == 401
    assert c.get("/api/devices", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/api/devices", headers=h).status_code == 200
    assert c.get("/api/devices", headers={"X-Admin-Token": "topsecret"}).status_code == 200
    tok = register(c)
    assert c.post("/api/media", files={"file": ("a.png", make_png(), "image/png")}).status_code == 401
    m = c.post("/api/media", files={"file": ("a.png", make_png(), "image/png")}, headers=h).json()
    assert c.get(f"/api/media/{m['id']}/file").status_code == 401
    assert c.get(f"/api/media/{m['id']}/file", params={"token": tok}).status_code == 200
    assert c.get("/api/devices/pi-1/config").status_code == 401
    assert c.get("/api/devices/pi-1/config", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert c.put("/api/devices/pi-1/config", json={"items": []}).status_code == 401


def test_config_put_keeps_background_image_option(client):
    register(client)
    approve(client)
    cfg = {"items": [{"type": "verse_board", "label": "Board", "options": {"background_image": True}}]}
    assert client.put("/api/devices/pi-1/config", json=cfg).status_code == 200
    items = client.get("/api/devices/pi-1/config").json()["items"]
    assert items[0]["options"] == {"background_image": True}
    cfg["items"][0]["options"] = {}
    client.put("/api/devices/pi-1/config", json=cfg)
    assert client.get("/api/devices/pi-1/config").json()["items"][0]["options"] == {}
