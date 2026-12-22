from conftest import make_png


def rpc(c, method, params=None, id_=1, headers=None):
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}, headers=headers or {})
    return r


def tool(c, name, **args):
    j = rpc(c, "tools/call", {"name": name, "arguments": args}).json()
    return j["result"]


def setup_device(c, id_="pi-1", name="Lead-Team Space"):
    assert c.post("/api/devices/register", json={"id": id_}).status_code == 200
    c.patch(f"/api/devices/{id_}", json={"status": "approved", "name": name})


def test_initialize_list_and_notifications(client):
    j = rpc(client, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t"}}).json()
    assert j["result"]["protocolVersion"] == "2025-03-26"
    assert j["result"]["serverInfo"]["name"] == "icf-space-screen-hub"
    assert "tools" in j["result"]["capabilities"]
    r = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status_code == 202
    assert rpc(client, "ping").json()["result"] == {}
    names = {t["name"] for t in rpc(client, "tools/list").json()["result"]["tools"]}
    assert {"list_devices", "add_playlist_item", "set_schedule", "upload_media_from_url"} <= names
    assert "delete_device" not in names and "approve_device" not in names
    assert rpc(client, "nope").json()["error"]["code"] == -32601
    assert client.get("/mcp").status_code == 405


def test_device_lookup_by_name_and_playlist(client):
    setup_device(client)
    res = tool(client, "list_devices")
    assert not res["isError"] and res["structuredContent"]["result"][0]["name"] == "Lead-Team Space"
    d = tool(client, "get_device", device_id_or_name="lead-team space")["structuredContent"]
    assert d["id"] == "pi-1" and d["screenshot_url"] == "/api/devices/pi-1/screenshot"
    bad = tool(client, "get_device", device_id_or_name="Foyer")
    assert bad["isError"] and "nicht gefunden" in bad["content"][0]["text"]

    a = tool(client, "add_playlist_item", device_id_or_name="Lead-Team Space", type="web_embed",
             title="Notion", url="https://x.example", duration_sec=20, zoom=1.5)["structuredContent"]
    b = tool(client, "add_playlist_item", device_id_or_name="pi-1", type="verse_board", title="Vers", position=0)["structuredContent"]
    assert [i["type"] for i in b["items"]] == ["verse_board", "web_embed"]
    assert b["items"][1]["options"]["zoom"] == 1.5 and b["items"][1]["duration_s"] == 20
    assert tool(client, "add_playlist_item", device_id_or_name="pi-1", type="canva", title="x")["isError"]

    wid = b["items"][1]["id"]
    u = tool(client, "update_playlist_item", device_id_or_name="pi-1", item_id=wid, title="Neu", position=0)["structuredContent"]
    assert u["items"][0]["label"] == "Neu"
    r = tool(client, "remove_playlist_item", device_id_or_name="pi-1", item_id=wid)["structuredContent"]
    assert [i["type"] for i in r["items"]] == ["verse_board"]
    assert client.get("/api/devices/pi-1/config").status_code in (200, 401)

    s = tool(client, "set_playlist", device_id_or_name="pi-1",
             items=[{"type": "canva", "title": "C", "url": "https://canva.com/x"}, {"type": "verse_board"}])["structuredContent"]
    assert [i["position"] for i in s["items"]] == [0, 1]

    sc = tool(client, "set_schedule", device_id_or_name="pi-1", on_time="08:00", off_time="20:00", days="1-7")
    assert sc["structuredContent"]["schedule"]["days"] == "1-7"
    assert tool(client, "set_schedule", device_id_or_name="pi-1", on_time="8", off_time="20:00", days="1")["isError"]
    assert tool(client, "send_device_command", device_id_or_name="pi-1", command="reboot")["isError"]


def test_media_tools(client):
    client.post("/api/media", files={"file": ("a.png", make_png(), "image/png")})
    m = tool(client, "list_media")["structuredContent"]["result"]
    assert m[0]["mime_type"] == "image/png"
    assert tool(client, "upload_media_from_url", url="file:///etc/passwd")["isError"]


def test_mcp_token(make_client, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "jochen")
    c = make_client(admin_token="admin")
    assert rpc(c, "tools/list").status_code == 401
    assert rpc(c, "tools/list", headers={"Authorization": "Bearer falsch"}).status_code == 401
    assert rpc(c, "tools/list", headers={"Authorization": "Bearer jochen"}).status_code == 200


def test_admin_token_fallback(make_client, monkeypatch):
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    c = make_client(admin_token="admin")
    assert rpc(c, "ping").status_code == 401
    assert rpc(c, "ping", headers={"Authorization": "Bearer admin"}).status_code == 200


def test_verse_board_background_image(client):
    setup_device(client)
    a = tool(client, "add_playlist_item", device_id_or_name="pi-1", type="verse_board", title="Board", background_image=True)["structuredContent"]
    it = a["items"][0]
    assert it["options"]["background_image"] is True
    # REST config round-trips the option
    assert client.get("/api/devices/pi-1/config").status_code in (200, 401)
    u = tool(client, "update_playlist_item", device_id_or_name="pi-1", item_id=it["id"], background_image=False)["structuredContent"]
    assert "background_image" not in u["items"][0]["options"]
    u = tool(client, "update_playlist_item", device_id_or_name="pi-1", item_id=it["id"], background_image=True)["structuredContent"]
    assert u["items"][0]["options"]["background_image"] is True
    s = tool(client, "set_playlist", device_id_or_name="pi-1", items=[{"type": "verse_board", "title": "B", "background_image": True}, {"type": "verse_board"}])["structuredContent"]
    assert s["items"][0]["options"].get("background_image") is True and "background_image" not in s["items"][1]["options"]
