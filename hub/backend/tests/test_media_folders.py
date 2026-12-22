import sqlite3

from app.db import make_engine

from conftest import make_png


def test_folders_move_rename_delete(client):
    assert client.get("/api/media/folders").json() == []
    r = client.post("/api/media/folders", json={"name": "  Sonntag  "})
    assert r.status_code == 201 and r.json()["name"] == "Sonntag"
    assert client.post("/api/media/folders", json={"name": "Sonntag"}).status_code == 200  # idempotent
    assert client.post("/api/media/folders", json={"name": "a/b"}).status_code == 422
    assert client.post("/api/media/folders", json={"name": "  "}).status_code == 422

    m = client.post("/api/media", files={"file": ("a.png", make_png(seed=1), "image/png")}, data={"folder": "Events"}).json()
    assert m["folder"] == "Events"
    m2 = client.post("/api/media", files={"file": ("b.png", make_png(seed=2), "image/png")}).json()
    assert m2["folder"] == ""
    folders = {f["name"]: f["count"] for f in client.get("/api/media/folders").json()}
    assert folders == {"Events": 1, "Sonntag": 0}  # Upload legt Ordner automatisch an

    p = client.patch(f"/api/media/{m2['id']}", json={"folder": "Sonntag", "filename": "Neu.png"})
    assert p.status_code == 200 and p.json()["folder"] == "Sonntag" and p.json()["filename"] == "Neu.png"
    assert {x["id"]: x["folder"] for x in client.get("/api/media").json()}[m2["id"]] == "Sonntag"
    assert client.patch(f"/api/media/{m2['id']}", json={"folder": "x/y"}).status_code == 422
    assert client.patch("/api/media/9999", json={"folder": ""}).status_code == 404

    assert client.delete("/api/media/folders/Sonntag").status_code == 204
    assert client.delete("/api/media/folders/Sonntag").status_code == 404
    assert client.get(f"/api/media").json()[0]["folder"] in ("", "Events")
    got = {x["id"]: x["folder"] for x in client.get("/api/media").json()}
    assert got[m2["id"]] == "" and got[m["id"]] == "Events"


def test_folder_migration_on_existing_db(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE media_assets (id INTEGER PRIMARY KEY AUTOINCREMENT, filename VARCHAR, mime VARCHAR, size_bytes INTEGER, sha256 VARCHAR UNIQUE, width INTEGER, height INTEGER, duration_s FLOAT, created_at DATETIME)")
    con.execute("INSERT INTO media_assets (filename, mime, size_bytes, sha256) VALUES ('x.png','image/png',1,'abc')")
    con.commit(); con.close()
    for _ in range(2):  # idempotent
        engine, _s = make_engine(db)
        with engine.connect() as c:
            assert c.exec_driver_sql("SELECT folder FROM media_assets").fetchall() == [("",)]
        engine.dispose()
