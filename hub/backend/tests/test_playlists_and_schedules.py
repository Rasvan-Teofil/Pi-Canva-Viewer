"""Tests für wiederverwendbare Playlists, Legacy-Migration, Content-Zeitpläne & Übersicht."""
import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import ContentSchedule
from app.scheduler import parse_days_set, schedule_matches
from tests.conftest import approve, make_png, register


def test_legacy_playlist_items_auto_migration(tmp_path):
    """Simuliert eine Bestands-DB (wie auf dem Space MacBook) und prüft verlustfreie Migration."""
    db_path = tmp_path / "db" / "hub.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Alte Tabellenstruktur ohne playlists / default_playlist_id anlegen
    con = sqlite3.connect(db_path)
    con.executescript("""
        CREATE TABLE devices (
            id TEXT PRIMARY KEY,
            name TEXT DEFAULT '',
            room TEXT,
            status TEXT DEFAULT 'pending',
            token_hash TEXT,
            ip TEXT,
            last_seen DATETIME,
            current_item_id INTEGER,
            config_version INTEGER DEFAULT 0,
            agent_version TEXT,
            nav_hide_s INTEGER DEFAULT 3,
            rotation_enabled BOOLEAN DEFAULT 1,
            screenshot_path TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE media_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            mime TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT UNIQUE NOT NULL,
            width INTEGER,
            height INTEGER,
            duration_s REAL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE playlist_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            position INTEGER DEFAULT 0,
            type TEXT NOT NULL,
            label TEXT DEFAULT '',
            media_id INTEGER REFERENCES media_assets(id) ON DELETE RESTRICT,
            url TEXT,
            duration_s INTEGER,
            options JSON DEFAULT '{}',
            enabled BOOLEAN DEFAULT 1
        );
        INSERT INTO devices (id, name, status, config_version) VALUES
            ('pi-1', 'Lead-Team Space', 'approved', 5),
            ('pi-2', 'Celebration Space', 'approved', 2);
        INSERT INTO playlist_items (device_id, position, type, label, url, duration_s, options, enabled) VALUES
            ('pi-1', 0, 'verse_board', 'Board', NULL, 45, '{"background_image": true}', 1),
            ('pi-1', 1, 'canva', 'Church-Loop', 'https://www.canva.com/design/ABC/view', 120, '{}', 1),
            ('pi-2', 0, 'verse_board', 'Board', NULL, 60, '{}', 1);
    """)
    con.commit()
    con.close()

    def open_app():
        s = Settings(data_dir=tmp_path, admin_token="", pairing_secret="", max_upload_mb=50, static_dir=None)
        for d in (s.db_path.parent, s.media_dir, s.screenshot_dir):
            d.mkdir(parents=True, exist_ok=True)
        return create_app(s)

    # Erster Start: Migration läuft
    with TestClient(open_app()) as c:
        pls = c.get("/api/playlists").json()
        assert len(pls) == 2
        by_name = {p["name"]: p for p in pls}
        assert "Lead-Team Space" in by_name and "Celebration Space" in by_name
        assert by_name["Lead-Team Space"]["item_count"] == 2
        assert by_name["Celebration Space"]["item_count"] == 1

        cfg1 = c.get("/api/devices/pi-1/config").json()
        assert len(cfg1["items"]) == 2
        assert cfg1["items"][0]["type"] == "verse_board"
        assert cfg1["items"][0]["options"] == {"background_image": True}
        assert cfg1["items"][0]["duration_s"] == 45
        assert cfg1["items"][1]["type"] == "canva"
        assert cfg1["items"][1]["label"] == "Church-Loop"

        cfg2 = c.get("/api/devices/pi-2/config").json()
        assert len(cfg2["items"]) == 1
        assert cfg2["items"][0]["type"] == "verse_board"
        assert cfg2["items"][0]["options"] == {}

        devs = {d["id"]: d for d in c.get("/api/devices").json()}
        assert devs["pi-1"]["default_playlist_name"] == "Lead-Team Space"
        assert devs["pi-1"]["active_playlist_name"] == "Lead-Team Space"
        assert devs["pi-1"]["effective_item_count"] == 2
        assert devs["pi-1"]["preview_item"]["type"] == "verse_board"

    # Zweiter Start: idempotent (keine doppelten Playlists)
    with TestClient(open_app()) as c:
        assert len(c.get("/api/playlists").json()) == 2


def test_reusable_playlist_crud_shared_push_and_delete(client):
    tok1 = register(client, "pi-1", "Lead-Team Space")
    tok2 = register(client, "pi-2", "Celebration Space")
    approve(client, "pi-1")
    approve(client, "pi-2")

    m = client.post("/api/media", files={"file": ("welcome.png", make_png(8, 6, 7), "image/png")}).json()

    # Playlist anlegen
    r = client.post("/api/playlists", json={
        "name": "Sonntag Lobby",
        "description": "Gottesdienst-Loop",
        "items": [
            {"type": "verse_board", "label": "Board", "duration_s": 30, "options": {"background_image": True}},
            {"type": "image", "label": "Welcome", "media_id": m["id"], "duration_s": 20},
        ],
    })
    assert r.status_code == 201, r.text
    pl = r.json()
    assert pl["name"] == "Sonntag Lobby" and pl["item_count"] == 2

    # Beide Pis per WebSocket verbinden
    with client.websocket_connect(f"/ws/device/pi-1?token={tok1}") as ws1,          client.websocket_connect(f"/ws/device/pi-2?token={tok2}") as ws2:
        ws1.receive_json(); ws1.receive_json()  # hello + initial config
        ws2.receive_json(); ws2.receive_json()

        # Playlist beiden Screens gleichzeitig zuweisen
        ar = client.post(f"/api/playlists/{pl['id']}/assign", json={"device_ids": ["pi-1", "pi-2"]})
        assert ar.status_code == 200
        assert len(ar.json()["assigned_devices"]) == 2
        assert set(ar.json()["pushed_devices"]) == {"pi-1", "pi-2"}

        u1 = ws1.receive_json()
        u2 = ws2.receive_json()
        assert u1["type"] == "config_updated" and len(u1["config"]["items"]) == 2
        assert u2["type"] == "config_updated" and len(u2["config"]["items"]) == 2

        # Medium ist in Benutzung -> 409
        assert client.delete(f"/api/media/{m['id']}").status_code == 409

        # Gemeinsame Playlist bearbeiten -> beide Pis bekommen Update + erhöhte config_version
        ur = client.put(f"/api/playlists/{pl['id']}", json={
            "name": "Sonntag Lobby",
            "description": "Aktualisiert",
            "items": [
                {"type": "verse_board", "label": "Board Neu", "duration_s": 40, "options": {"background_image": True}},
            ],
        })
        assert ur.status_code == 200
        assert set(ur.json()["pushed_devices"]) == {"pi-1", "pi-2"}

        u1b = ws1.receive_json()
        u2b = ws2.receive_json()
        assert u1b["version"] > u1["version"] and u1b["config"]["items"][0]["label"] == "Board Neu"
        assert u2b["version"] > u2["version"] and u2b["config"]["items"][0]["label"] == "Board Neu"

        # Duplizieren
        dr = client.post(f"/api/playlists/{pl['id']}/duplicate")
        assert dr.status_code == 201
        dup = dr.json()
        assert dup["name"] == "Sonntag Lobby (Kopie)" and dup["item_count"] == 1

        # Original löschen -> beide Pis bekommen leere Config
        delr = client.delete(f"/api/playlists/{pl['id']}")
        assert delr.status_code == 204
        u1c = ws1.receive_json()
        u2c = ws2.receive_json()
        assert u1c["config"]["items"] == []
        assert u2c["config"]["items"] == []

        devs = {d["id"]: d for d in client.get("/api/devices").json()}
        assert devs["pi-1"]["effective_item_count"] == 0
        assert devs["pi-1"]["default_playlist_id"] is None


def test_scheduler_matching_rules():
    tz = ZoneInfo("Europe/Berlin")
    assert parse_days_set("1-5") == {1, 2, 3, 4, 5}
    assert parse_days_set("7") == {7}
    assert parse_days_set("1,3,5") == {1, 3, 5}

    sunday_rule = ContentSchedule(device_id="pi-1", playlist_id=1, days="7", start_time="09:00", end_time="13:00", enabled=True)
    # Sonntag 2026-12-27 (isoweekday=7)
    assert schedule_matches(sunday_rule, datetime(2026, 12, 27, 9, 0, tzinfo=tz)) is True
    assert schedule_matches(sunday_rule, datetime(2026, 12, 27, 12, 59, tzinfo=tz)) is True
    assert schedule_matches(sunday_rule, datetime(2026, 12, 27, 13, 0, tzinfo=tz)) is False  # end exklusiv
    assert schedule_matches(sunday_rule, datetime(2026, 12, 27, 8, 59, tzinfo=tz)) is False
    # Montag 2026-12-28
    assert schedule_matches(sunday_rule, datetime(2026, 12, 28, 10, 0, tzinfo=tz)) is False

    # Über-Mitternacht-Fenster: Mi 22:00 bis Do 02:00
    night_rule = ContentSchedule(device_id="pi-1", playlist_id=1, days="3", start_time="22:00", end_time="02:00", enabled=True)
    assert schedule_matches(night_rule, datetime(2026, 12, 23, 23, 30, tzinfo=tz)) is True   # Mi 23:30
    assert schedule_matches(night_rule, datetime(2026, 12, 24, 1, 15, tzinfo=tz)) is True    # Do 01:15
    assert schedule_matches(night_rule, datetime(2026, 12, 24, 2, 0, tzinfo=tz)) is False    # Do 02:00

    # Deaktiviert
    off_rule = ContentSchedule(device_id="pi-1", playlist_id=1, days="1-7", start_time="00:00", end_time="23:59", enabled=False)
    assert schedule_matches(off_rule, datetime(2026, 12, 27, 10, 0, tzinfo=tz)) is False


@pytest.mark.anyio
async def test_content_schedule_priority_and_live_switch(client):
    tok = register(client, "pi-1", "Lead-Team Space")
    approve(client, "pi-1")

    pl_default = client.post("/api/playlists", json={
        "name": "Standard",
        "items": [{"type": "verse_board", "label": "Default Board", "duration_s": 30}],
    }).json()
    pl_low = client.post("/api/playlists", json={
        "name": "Wochentag",
        "items": [{"type": "web_embed", "label": "Low Prio", "url": "https://low.example", "duration_s": 30}],
    }).json()
    pl_high = client.post("/api/playlists", json={
        "name": "Youth Event",
        "items": [{"type": "canva", "label": "High Prio", "url": "https://canva.com/high", "duration_s": 30}],
    }).json()

    client.patch("/api/devices/pi-1", json={"default_playlist_id": pl_default["id"]})

    # Zwei überlappende Regeln für alle Tage 00:00-23:59 (start==end = ganztägig)
    r_low = client.post("/api/devices/pi-1/content-schedules", json={
        "playlist_id": pl_low["id"], "label": "Woche", "days": "1-7",
        "start_time": "00:00", "end_time": "00:00", "priority": 1, "enabled": True,
    })
    assert r_low.status_code == 201

    cfg = client.get("/api/devices/pi-1/config").json()
    assert cfg["items"][0]["label"] == "Low Prio"

    # Höhere Priorität gewinnt sofort
    r_high = client.post("/api/devices/pi-1/content-schedules", json={
        "playlist_id": pl_high["id"], "label": "Youth Night", "days": "1-7",
        "start_time": "00:00", "end_time": "00:00", "priority": 10, "enabled": True,
    })
    assert r_high.status_code == 201
    high_id = r_high.json()["id"]

    cfg = client.get("/api/devices/pi-1/config").json()
    assert cfg["items"][0]["label"] == "High Prio"
    dev = client.get("/api/devices/pi-1").json()
    assert dev["active_playlist_name"] == "Youth Event"
    assert dev["active_schedule_label"] == "Youth Night"
    assert dev["content_schedule_count"] == 2

    # High-Prio deaktivieren -> fällt auf Low-Prio zurück
    client.patch(f"/api/content-schedules/{high_id}", json={"enabled": False})
    assert client.get("/api/devices/pi-1/config").json()["items"][0]["label"] == "Low Prio"

    # Beide löschen -> fällt auf Standard-Playlist zurück
    client.delete(f"/api/content-schedules/{high_id}")
    client.delete(f"/api/content-schedules/{r_low.json()['id']}")
    assert client.get("/api/devices/pi-1/config").json()["items"][0]["label"] == "Default Board"
    dev = client.get("/api/devices/pi-1").json()
    assert dev["active_schedule_label"] is None
    assert dev["active_playlist_name"] == "Standard"

    # Zeitgesteuerter Wechsel über evaluate_all_schedules()
    r_sun = client.post("/api/devices/pi-1/content-schedules", json={
        "playlist_id": pl_high["id"], "label": "Sonntags-Loop", "days": "7",
        "start_time": "09:00", "end_time": "13:00", "priority": 5, "enabled": True,
    })
    assert r_sun.status_code == 201
    tz = ZoneInfo("Europe/Berlin")
    pushed_in = await client.app.state.evaluate_all_schedules(now=datetime(2026, 12, 27, 10, 0, tzinfo=tz))
    assert "pi-1" in pushed_in
    pushed_out = await client.app.state.evaluate_all_schedules(now=datetime(2026, 12, 27, 14, 0, tzinfo=tz))
    assert "pi-1" in pushed_out


def test_mcp_playlists_and_content_schedules(client):
    register(client, "pi-1", "Lead-Team Space")
    approve(client, "pi-1")
    pl = client.post("/api/playlists", json={
        "name": "Sonntag Lobby",
        "items": [{"type": "verse_board", "label": "Board", "duration_s": 30}],
    }).json()

    def call_mcp(name, **args):
        r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": name, "arguments": args}})
        assert r.status_code == 200
        return r.json()["result"]

    res = call_mcp("list_playlists")
    assert not res["isError"] and res["structuredContent"]["result"][0]["name"] == "Sonntag Lobby"

    res = call_mcp("assign_playlist", device_id_or_name="Lead-Team Space", playlist_id_or_name="Sonntag Lobby")
    assert not res["isError"] and res["structuredContent"]["playlist_id"] == pl["id"]

    res = call_mcp("set_content_schedule", device_id_or_name="Lead-Team Space", playlist_id_or_name="Sonntag Lobby",
                   days="7", start_time="09:00", end_time="13:00", label="Sonntag")
    assert not res["isError"] and res["structuredContent"]["label"] == "Sonntag"

    res = call_mcp("list_content_schedules", device_id_or_name="pi-1")
    assert not res["isError"] and len(res["structuredContent"]["result"]) == 1
