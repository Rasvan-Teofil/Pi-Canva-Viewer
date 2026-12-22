import functools
import http.server
import io
import json
import subprocess
import threading
import time

import pytest
from PIL import Image
from conftest import approve, make_png, register
from test_mcp import tool

import pillow_heif
from app.db import make_engine

pillow_heif.register_heif_opener()


def buf(img, fmt, **kw):
    b = io.BytesIO()
    img.save(b, fmt, **kw)
    return b.getvalue()


def ffmpeg_clip(path, args, dur="1"):
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", *args, "-t", dur, str(path)], check=True)
    return path.read_bytes()


def avi_clip(tmp_path, name="c.avi", size="320x240", dur="1"):
    return ffmpeg_clip(tmp_path / name, ["-f", "lavfi", "-i", f"testsrc=size={size}:rate=15"], dur)


def wait_ready(client, mid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        m = next(x for x in client.get("/api/media").json() if x["id"] == mid)
        if m["status"] != "processing":
            return m
        time.sleep(0.25)
    raise AssertionError("Transcode dauert zu lange")


def probe(data, tmp_path):
    p = tmp_path / "probe.mp4"
    p.write_bytes(data)
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,pix_fmt,width,height", "-of", "json", str(p)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"]


# ---------- Bilder ----------
def test_heic_converted_to_webp(client):
    img = Image.new("RGB", (3000, 2000), (200, 30, 30))
    heic = buf(img, "HEIF", quality=80)
    r = client.post("/api/media", files={"file": ("IMG_0001.HEIC", heic, "application/octet-stream")})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "ready" and m["mime"] == "image/webp" and m["filename"] == "IMG_0001.webp"
    assert m["width"] <= 1920 and m["height"] <= 1080 and (m["width"], m["height"]) == (1620, 1080)
    f = client.get(f"/api/media/{m['id']}/file")
    assert f.status_code == 200 and f.headers["content-type"] == "image/webp"
    out = Image.open(io.BytesIO(f.content))
    assert out.format == "WEBP" and out.size == (m["width"], m["height"])
    # derselbe Inhalt nochmal -> Dedup
    r2 = client.post("/api/media", files={"file": ("again.heif", heic, "image/heif")})
    assert r2.status_code == 200 and r2.json()["deduplicated"] and r2.json()["id"] == m["id"]


def test_heic_orientation_not_applied_twice(client):
    # libheif/pillow-heif wenden Rotation (irot) beim Dekodieren selbst an; wir drehen nicht ein zweites Mal
    img = Image.new("RGB", (400, 200), (0, 200, 0))
    exif = Image.Exif()
    exif[0x0112] = 6  # 90° drehen
    heic = buf(img, "HEIF", exif=exif)
    m = client.post("/api/media", files={"file": ("r.heic", heic, "")}).json()
    assert m["status"] == "ready" and (m["width"], m["height"]) == (400, 200)


def test_oversized_png_jpg_downscaled(client):
    big = Image.new("RGBA", (3840, 2160), (10, 20, 30, 128))
    m = client.post("/api/media", files={"file": ("big.png", buf(big, "PNG"), "image/png")}).json()
    assert m["mime"] == "image/png" and (m["width"], m["height"]) == (1920, 1080) and m["status"] == "ready"
    out = Image.open(io.BytesIO(client.get(f"/api/media/{m['id']}/file").content))
    assert out.mode == "RGBA" and out.getpixel((5, 5))[3] == 128  # Alpha bleibt erhalten
    bigj = Image.new("RGB", (4000, 3000), (90, 90, 90))
    j = client.post("/api/media", files={"file": ("big.jpg", buf(bigj, "JPEG"), "image/jpeg")}).json()
    assert j["mime"] == "image/jpeg" and j["width"] <= 1920 and j["height"] <= 1080
    assert abs(j["width"] / j["height"] - 4 / 3) < 0.01
    bigw = Image.new("RGB", (2500, 500), (1, 2, 3))
    w = client.post("/api/media", files={"file": ("big.webp", buf(bigw, "WEBP"), "image/webp")}).json()
    assert w["mime"] == "image/webp" and (w["width"], w["height"]) == (1920, 384)


def test_small_images_untouched_and_exif_jpeg_rotated(client):
    small = buf(Image.new("RGB", (800, 600), (1, 2, 3)), "JPEG", quality=90)
    m = client.post("/api/media", files={"file": ("s.jpg", small, "image/jpeg")}).json()
    assert client.get(f"/api/media/{m['id']}/file").content == small  # nicht neu kodiert
    exif = Image.Exif()
    exif[0x0112] = 8
    rot = buf(Image.new("RGB", (600, 300), (5, 5, 5)), "JPEG", exif=exif)
    r = client.post("/api/media", files={"file": ("rot.jpg", rot, "image/jpeg")}).json()
    assert (r["width"], r["height"]) == (300, 600)
    out = Image.open(io.BytesIO(client.get(f"/api/media/{r['id']}/file").content))
    assert out.size == (300, 600)


def test_svg_passthrough(client):
    svg = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="400" viewBox="0 0 12 4"><script>alert(1)</script><rect width="12" height="4"/></svg>'
    r = client.post("/api/media", files={"file": ("logo.svg", svg, "application/octet-stream")})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["mime"] == "image/svg+xml" and (m["width"], m["height"]) == (1200, 400) and m["status"] == "ready"
    f = client.get(f"/api/media/{m['id']}/file")
    assert f.content == svg and f.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in f.headers["content-security-policy"]
    assert client.post("/api/media", files={"file": ("x.svg", b"<html>hi</html>", "image/svg+xml")}).status_code == 415
    assert client.post("/api/media", files={"file": ("x.jpg", b"not an image at all", "image/jpeg")}).status_code == 415
    bad = b"\xff\xd8\xff\xe0" + b"garbage" * 50
    assert client.post("/api/media", files={"file": ("bad.jpg", bad, "image/jpeg")}).status_code == 422


# ---------- Video ----------
def test_avi_transcoded_with_thumb(client, tmp_path):
    avi = avi_clip(tmp_path, size="641x359")  # ungerade Maße
    r = client.post("/api/media", files={"file": ("Clip.AVI", avi, "application/octet-stream")}, data={"folder": "Videos"})
    assert r.status_code == 201, r.text
    m0 = r.json()
    assert m0["status"] == "processing" and m0["mime"] == "video/mp4" and m0["filename"] == "Clip.mp4"
    assert client.get(f"/api/media/{m0['id']}/file").status_code == 409
    assert client.get(f"/api/media/{m0['id']}/thumb").status_code == 404
    m = wait_ready(client, m0["id"])
    assert m["status"] == "ready" and m["mime"] == "video/mp4" and m["error_message"] is None
    assert m["sha256"] != m0["sha256"] and m["folder"] == "Videos"
    assert m["width"] % 2 == 0 and m["height"] % 2 == 0 and m["duration_s"] and m["has_thumb"]
    f = client.get(f"/api/media/{m['id']}/file")
    assert f.status_code == 200 and f.headers["content-type"] == "video/mp4" and f.headers["etag"] == f'"{m["sha256"]}"'
    import hashlib
    assert hashlib.sha256(f.content).hexdigest() == m["sha256"] and len(f.content) == m["size_bytes"]
    streams = probe(f.content, tmp_path)
    v = next(s for s in streams if s["codec_type"] == "video")
    assert v["codec_name"] == "h264" and v["pix_fmt"] == "yuv420p" and v["width"] <= 1920 and v["height"] <= 1080
    assert not any(s["codec_type"] == "audio" for s in streams)  # Quelle hatte keinen Ton
    th = client.get(m["thumb_url"])
    assert th.status_code == 200 and th.headers["content-type"] == "image/jpeg" and "max-age" in th.headers["cache-control"]
    assert Image.open(io.BytesIO(th.content)).size[0] <= 640
    # Playlist akzeptiert fertiges Video
    register(client)
    approve(client)
    cfg = {"items": [{"type": "video", "media_id": m["id"]}]}
    assert client.put("/api/devices/pi-1/config", json=cfg).status_code == 200
    # Löschen räumt Datei + Thumb auf
    client.put("/api/devices/pi-1/config", json={"items": []})
    media_dir = client.app.state.settings.media_dir
    assert client.delete(f"/api/media/{m['id']}").status_code == 204
    assert not list(media_dir.glob("*.mp4")) and not list((media_dir / "thumbs").glob("*")) and not list((media_dir / ".incoming").glob("*"))


def test_mov_with_audio_short_clip_and_dedup(client, tmp_path):
    mov = ffmpeg_clip(tmp_path / "a.mov", ["-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25", "-f", "lavfi", "-i", "sine=frequency=440",
                                          "-c:v", "libx264", "-pix_fmt", "yuv444p", "-c:a", "pcm_s16le"], dur="0.4")
    r = client.post("/api/media", files={"file": ("a.mov", mov, "video/quicktime")})
    m0 = r.json()
    r2 = client.post("/api/media", files={"file": ("a-copy.mov", mov, "video/quicktime")})
    assert r2.status_code == 200 and r2.json()["deduplicated"] and r2.json()["id"] == m0["id"]  # während der Konvertierung
    m = wait_ready(client, m0["id"])
    assert m["status"] == "ready" and m["has_thumb"]  # Clip < 1 s -> Thumb-Fallback auf 0 s
    f = client.get(f"/api/media/{m['id']}/file").content
    streams = probe(f, tmp_path)
    assert next(s for s in streams if s["codec_type"] == "video")["pix_fmt"] == "yuv420p"
    assert any(s["codec_type"] == "audio" and s["codec_name"] == "aac" for s in streams)
    # Nochmal dasselbe Original nach der Konvertierung -> identisches Ergebnis-SHA: sauberer Fehler statt Crash
    r3 = client.post("/api/media", files={"file": ("a2.mov", mov, "video/quicktime")})
    assert r3.status_code == 201  # Original-SHA ist nicht mehr in der DB
    m3 = wait_ready(client, r3.json()["id"])
    assert m3["status"] == "error" and "Identisch" in m3["error_message"]
    assert client.get("/api/health").status_code == 200
    assert client.delete(f"/api/media/{m3['id']}").status_code == 204
    assert client.get(f"/api/media/{m['id']}/file").status_code == 200  # Original-Medium unberührt


def test_webm_and_mp4_converted_and_big_scaled(client, tmp_path):
    webm = ffmpeg_clip(tmp_path / "w.webm", ["-f", "lavfi", "-i", "testsrc=size=2560x1440:rate=10", "-c:v", "libvpx", "-b:v", "500k"])
    m0 = client.post("/api/media", files={"file": ("w.webm", webm, "video/webm")}).json()
    m = wait_ready(client, m0["id"])
    assert m["status"] == "ready" and (m["width"], m["height"]) == (1920, 1080) and m["mime"] == "video/mp4"
    mp4 = ffmpeg_clip(tmp_path / "p.mp4", ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10", "-c:v", "libx264"])
    m1 = wait_ready(client, client.post("/api/media", files={"file": ("p.mp4", mp4, "video/mp4")}).json()["id"])
    assert m1["status"] == "ready" and (m1["width"], m1["height"]) == (160, 120)


def test_broken_video_marks_error_and_blocks_playlist(client):
    fake = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + bytes(range(256)) * 16
    r = client.post("/api/media", files={"file": ("kaputt.mp4", fake, "video/mp4")})
    assert r.status_code == 201 and r.json()["status"] == "processing"
    m = wait_ready(client, r.json()["id"])
    assert m["status"] == "error" and m["error_message"] and len(m["error_message"]) <= 200
    assert client.get(f"/api/media/{m['id']}/file").status_code in (404, 409)
    register(client)
    approve(client)
    assert client.put("/api/devices/pi-1/config", json={"items": [{"type": "video", "media_id": m["id"]}]}).status_code == 409
    assert client.get("/api/health").status_code == 200
    assert client.delete(f"/api/media/{m['id']}").status_code == 204


def test_processing_blocks_playlist(client, tmp_path):
    register(client)
    approve(client)
    avi = avi_clip(tmp_path, dur="2")
    m0 = client.post("/api/media", files={"file": ("x.avi", avi, "video/x-msvideo")}).json()
    r = client.put("/api/devices/pi-1/config", json={"items": [{"type": "video", "media_id": m0["id"]}]})
    # entweder noch in Arbeit (409) oder schon fertig (200) – nie 5xx
    assert r.status_code in (200, 409)
    wait_ready(client, m0["id"])
    assert client.put("/api/devices/pi-1/config", json={"items": [{"type": "video", "media_id": m0["id"]}]}).status_code == 200


# ---------- Migration ----------
def test_transcode_columns_migration(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE media_assets (id INTEGER PRIMARY KEY AUTOINCREMENT, filename VARCHAR, mime VARCHAR, size_bytes INTEGER, sha256 VARCHAR UNIQUE, width INTEGER, height INTEGER, duration_s FLOAT, folder TEXT NOT NULL DEFAULT '', created_at DATETIME)")
    con.execute("INSERT INTO media_assets (filename, mime, size_bytes, sha256) VALUES ('x.mp4','video/mp4',1,'abc')")
    con.commit(); con.close()
    for _ in range(2):  # idempotent
        engine, _s = make_engine(db)
        with engine.connect() as c:
            assert c.exec_driver_sql("SELECT status, error_message, thumb_path FROM media_assets").fetchall() == [("ready", None, None)]
        engine.dispose()


# ---------- MCP ----------
@pytest.fixture
def file_server(tmp_path):
    root = tmp_path / "srv"
    root.mkdir()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield root, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_mcp_upload_from_url_uses_pipeline(client, tmp_path, file_server):
    root, base = file_server
    (root / "foto.heic").write_bytes(buf(Image.new("RGB", (2400, 1600), (9, 9, 9)), "HEIF"))
    (root / "clip.avi").write_bytes(avi_clip(tmp_path))
    r = tool(client, "upload_media_from_url", url=base + "/foto.heic")
    assert not r.get("isError"), r
    sc = r["structuredContent"]
    assert sc["mime_type"] == "image/webp" and sc["status"] == "ready"
    v = tool(client, "upload_media_from_url", url=base + "/clip.avi")
    assert not v.get("isError"), v
    sv = v["structuredContent"]
    assert sv["status"] == "ready" and sv["mime_type"] == "video/mp4"  # MCP wartet auf die Konvertierung
    ms = {m["id"]: m for m in client.get("/api/media").json()}
    assert ms[sv["media_id"]]["has_thumb"] and ms[sc["media_id"]]["width"] <= 1920
    lm = tool(client, "list_media")["structuredContent"]["result"]
    assert {x["status"] for x in lm} == {"ready"}
