"""Medien-Erkennung, Bild-Optimierung (synchron) und Video-Transcoding via ffmpeg (Hintergrund)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

MAX_W, MAX_H = 1920, 1080
THUMB_W = 640
ALLOWED_HINT = "Erlaubt: JPG, PNG, SVG, HEIF/HEIC, WebP, MP4, MOV, WebM, AVI"
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".avi"}
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs", b"mif1", b"msf1"}
FFMPEG_TIMEOUT_S = int(os.getenv("TRANSCODE_TIMEOUT_S", "3600"))


class MediaError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class TranscodeError(Exception):
    pass


# ---------- Erkennung ----------
def detect_kind(head: bytes, filename: str = "") -> tuple[str, str] | None:
    """-> (kind, mime) mit kind in image / svg / heif / video, oder None. Inhalt schlägt MIME-Header; Endung nur als Fallback."""
    ext = Path(filename or "").suffix.lower()
    if head.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image", "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "video", "video/avi"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in HEIF_BRANDS:
            return "heif", "image/heic"
        if brand == b"qt  ":
            return "video", "video/quicktime"
        return "video", "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video", "video/webm"
    if head[4:8] in (b"moov", b"mdat", b"wide", b"free", b"skip") and ext in (".mov", ".mp4"):
        return "video", "video/quicktime"
    if _looks_like_svg(head):
        return "svg", "image/svg+xml"
    if ext in VIDEO_EXTS:  # unbekannter Container mit Video-Endung: ffmpeg entscheidet
        return "video", "video/mp4"
    return None


def _looks_like_svg(head: bytes) -> bool:
    try:
        txt = head.decode("utf-8-sig", errors="ignore").lstrip()
    except Exception:
        return False
    if not txt.startswith("<"):
        return False
    return re.search(r"<svg[\s>]", txt[:4096], re.I) is not None


def svg_size(path: Path) -> tuple[int | None, int | None]:
    try:
        txt = path.open("rb").read(8192).decode("utf-8", errors="ignore")
        m = re.search(r"<svg\b[^>]*>", txt, re.I | re.S)
        if not m:
            return None, None
        tag = m.group(0)

        def num(attr: str) -> float | None:
            a = re.search(r"\b" + attr + r"\s*=\s*[\"']\s*([0-9.]+)\s*(px)?\s*[\"']", tag, re.I)
            return float(a.group(1)) if a else None

        w, h = num("width"), num("height")
        if w and h:
            return int(round(w)), int(round(h))
        vb = re.search(r"viewBox\s*=\s*[\"']\s*[-0-9.]+[ ,]+[-0-9.]+[ ,]+([0-9.]+)[ ,]+([0-9.]+)", tag, re.I)
        if vb:
            return int(round(float(vb.group(1)))), int(round(float(vb.group(2))))
    except Exception:
        pass
    return None, None


# ---------- Bilder ----------
@dataclass
class ImageResult:
    path: Path          # fertige Datei (entweder src selbst oder neue Temp-Datei)
    mime: str
    width: int | None
    height: int | None
    changed: bool       # True = neue Datei wurde geschrieben (src kann gelöscht werden)
    ext: str            # ".jpg" / ".png" / ".webp" / ".svg"


def _save_params(fmt: str, img) -> tuple[str, dict, str]:
    if fmt == "JPEG":
        return "JPEG", {"quality": 88, "optimize": True}, ".jpg"
    if fmt == "PNG":
        return "PNG", {"optimize": True}, ".png"
    return "WEBP", {"quality": 88, "method": 4}, ".webp"


def process_image(src: Path, kind: str, mime: str, out_dir: Path) -> ImageResult:
    """Dekodiert, dreht per EXIF, skaliert auf max. 1920x1080 (nur verkleinern). Unverändertes bleibt unangetastet."""
    if kind == "svg":
        w, h = svg_size(src)
        return ImageResult(src, "image/svg+xml", w, h, False, ".svg")
    from PIL import Image, ImageOps, UnidentifiedImageError

    if kind == "heif":
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except Exception as e:  # pragma: no cover
            raise MediaError(500, "HEIF-Unterstützung nicht verfügbar") from e
    try:
        with Image.open(src) as im:
            im.load()
            orig_fmt = im.format
            animated = bool(getattr(im, "is_animated", False)) and getattr(im, "n_frames", 1) > 1
            orientation = im.getexif().get(0x0112, 1) if kind != "heif" else 1
            icc = im.info.get("icc_profile")
            work = ImageOps.exif_transpose(im) if kind == "heif" or orientation not in (1, None, 0) else im
            work.load()
            w, h = work.size
            needs_resize = w > MAX_W or h > MAX_H
            if kind != "heif" and not needs_resize and orientation in (1, None, 0):
                return ImageResult(src, mime, w, h, False, {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[mime])
            if animated and kind != "heif":  # animiertes WebP/APNG nicht zerstören
                return ImageResult(src, mime, im.size[0], im.size[1], False, {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[mime])
            if needs_resize:
                work = work.copy()
                work.thumbnail((MAX_W, MAX_H), Image.LANCZOS)  # nie hochskalieren
            fmt = "WEBP" if kind == "heif" else (orig_fmt or "").upper()
            if fmt not in ("JPEG", "PNG", "WEBP"):
                fmt = "WEBP"
            has_alpha = work.mode in ("RGBA", "LA", "PA") or "transparency" in work.info
            if fmt == "JPEG" and has_alpha:
                fmt = "WEBP"
            if work.mode not in ("RGB", "RGBA"):
                work = work.convert("RGBA" if has_alpha else "RGB")
            pil_fmt, params, ext = _save_params(fmt, work)
            if icc:
                params["icc_profile"] = icc
            fd, tmp = tempfile.mkstemp(dir=out_dir, suffix=".part")
            os.close(fd)
            work.save(tmp, pil_fmt, **params)
            nw, nh = work.size
    except MediaError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise MediaError(422, "Bild konnte nicht gelesen werden") from e
    out_mime = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}[pil_fmt]
    return ImageResult(Path(tmp), out_mime, nw, nh, True, ext)


# ---------- Video ----------
VF = "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease,scale=trunc(iw/2)*2:trunc(ih/2)*2"


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT_S, stdin=subprocess.DEVNULL)


def _short_err(stderr: str) -> str:
    lines = [ln.strip() for ln in (stderr or "").strip().splitlines() if ln.strip()]
    msg = lines[-1] if lines else "ffmpeg fehlgeschlagen"
    return msg[:160]


def probe(path: Path) -> dict:
    p = _run(["ffprobe", "-v", "error", "-select_streams", "v:0",
              "-show_entries", "stream=codec_name,width,height,pix_fmt:format=duration", "-of", "json", str(path)])
    if p.returncode != 0:
        raise TranscodeError("Datei konnte nicht gelesen werden: " + _short_err(p.stderr))
    data = json.loads(p.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise TranscodeError("Keine Videospur gefunden")
    s = streams[0]
    try:
        dur = float((data.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        dur = None
    return {"codec": s.get("codec_name"), "width": s.get("width"), "height": s.get("height"), "pix_fmt": s.get("pix_fmt"), "duration": dur}


def transcode_video(src: Path, dst: Path, thumb: Path) -> dict:
    """Pi-freundliches H.264/yuv420p-MP4 (max. 1080p, faststart) + JPEG-Vorschaubild."""
    info = probe(src)  # früh scheitern bei Nicht-Video
    p = _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
              "-map", "0:v:0", "-map", "0:a:0?", "-vf", VF,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
              "-movflags", "+faststart", "-c:a", "aac", "-b:a", "128k", "-f", "mp4", str(dst)])
    if p.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        raise TranscodeError(_short_err(p.stderr))
    out = probe(dst)
    thumb.parent.mkdir(parents=True, exist_ok=True)
    make_thumb(dst, thumb)
    return {"width": out["width"], "height": out["height"], "duration": out["duration"] or info["duration"],
            "has_thumb": thumb.is_file() and thumb.stat().st_size > 0}


def make_thumb(video: Path, thumb: Path) -> None:
    for ss in ("1", "0"):  # bei Clips < 1 s Fallback auf das erste Bild
        thumb.unlink(missing_ok=True)
        _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", ss, "-i", str(video),
              "-frames:v", "1", "-vf", f"scale='min({THUMB_W},iw)':-2", "-q:v", "4", str(thumb)])
        if thumb.is_file() and thumb.stat().st_size > 0:
            return
    thumb.unlink(missing_ok=True)
