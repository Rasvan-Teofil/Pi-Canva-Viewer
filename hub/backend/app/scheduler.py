"""Content-Zeitplan-Auswertung: bestimmt die aktive Playlist eines Screens nach Wochentag & Uhrzeit."""
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ContentSchedule, Device, Playlist


def parse_days_set(days_str: str) -> set[int]:
    """Parst ISO-Wochentage (Mo=1..So=7) wie '1-5', '7', '1,3,5'."""
    out: set[int] = set()
    for part in (days_str or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            a, b = int(a_s), int(b_s)
            if a <= b:
                out.update(range(a, b + 1))
            else:
                out.update(range(a, 8))
                out.update(range(1, b + 1))
        else:
            out.add(int(part))
    return out


def parse_hhmm(hhmm: str) -> int:
    h, m = hhmm.split(":", 1)
    return int(h) * 60 + int(m)


def schedule_matches(cs: ContentSchedule, now_local: datetime) -> bool:
    """Prüft, ob ein Content-Zeitplan zum gegebenen lokalen Zeitpunkt aktiv ist."""
    if not cs.enabled:
        return False
    days = parse_days_set(cs.days)
    if not days:
        return False
    wd = now_local.isoweekday()  # 1=Mo..7=So
    cur = now_local.hour * 60 + now_local.minute
    start = parse_hhmm(cs.start_time)
    end = parse_hhmm(cs.end_time)
    if start < end:
        return wd in days and start <= cur < end
    if start > end:
        # Über-Mitternacht-Fenster (z. B. 22:00 - 02:00)
        prev_wd = 7 if wd == 1 else wd - 1
        return (wd in days and cur >= start) or (prev_wd in days and cur < end)
    # start == end -> ganztägig an den gewählten Tagen
    return wd in days


def to_local(tz_name: str, now: datetime | None = None) -> datetime:
    tz = ZoneInfo(tz_name or "Europe/Berlin")
    if now is None:
        return datetime.now(tz)
    if now.tzinfo is None:
        return now.replace(tzinfo=tz)
    return now.astimezone(tz)


def resolve_effective_playlist(
    db: Session,
    device: Device,
    tz_name: str = "Europe/Berlin",
    now: datetime | None = None,
) -> tuple[Playlist | None, ContentSchedule | None]:
    """Gibt (effektive Playlist, aktiver ContentSchedule oder None) für ein Gerät zurück."""
    now_local = to_local(tz_name, now)
    rules = db.scalars(
        select(ContentSchedule)
        .where(ContentSchedule.device_id == device.id, ContentSchedule.enabled.is_(True))
        .order_by(ContentSchedule.priority.desc(), ContentSchedule.id.asc())
    ).all()
    for cs in rules:
        if schedule_matches(cs, now_local):
            pl = db.get(Playlist, cs.playlist_id)
            if pl is not None:
                return pl, cs
    if device.default_playlist_id is not None:
        pl = db.get(Playlist, device.default_playlist_id)
        if pl is not None:
            return pl, None
    return None, None
