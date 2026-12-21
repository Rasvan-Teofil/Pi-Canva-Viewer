"""HDMI-CEC control and crontab schedule sync.  CLI: python -m agent.cec tv_on|tv_off"""
import asyncio
import logging
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("cec")
TAG = "# space-screen-cec"
CLIENT_DIR = Path(__file__).resolve().parent.parent


async def _run(*cmd: str, stdin: str | None = None) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.PIPE if stdin else None,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(p.communicate(stdin.encode() if stdin else None), 20)
    return p.returncode, out.decode(errors="replace").strip()


async def tv_power(on: bool) -> dict:
    """Returns {"ok": bool, "tool": str|None, "detail": str}. Never raises."""
    attempts = []
    if shutil.which("cec-ctl"):
        attempts.append(("cec-ctl", ["cec-ctl", "--tv", "--image-view-on" if on else "--standby"], None))
    if shutil.which("cec-client"):
        attempts.append(("cec-client", ["cec-client", "-s", "-d", "1"], ("on 0" if on else "standby 0") + "\n"))
    if not attempts:
        log.warning("no CEC tool (cec-ctl/cec-client) found; tv_%s skipped", "on" if on else "off")
        return {"ok": False, "tool": None, "detail": "no CEC tool installed"}
    detail = ""
    for tool, cmd, stdin in attempts:
        try:
            rc, detail = await _run(*cmd, stdin=stdin)
        except Exception as e:
            rc, detail = 1, str(e)
        if rc == 0:
            return {"ok": True, "tool": tool, "detail": detail[-200:]}
        log.warning("%s failed (%s): %s", tool, rc, detail[-200:])
    return {"ok": False, "tool": attempts[-1][0], "detail": detail[-200:]}


def cron_lines(schedule: dict | None, python: str = sys.executable, client_dir: Path = CLIENT_DIR) -> list[str]:
    if not schedule or not schedule.get("enabled", True):
        return []
    lines = []
    for key in ("tv_on", "tv_off"):
        hh, mm = schedule[key].split(":")
        lines.append(f"{int(mm)} {int(hh)} * * {schedule.get('days') or '*'} "
                     f"cd {client_dir} && {python} -m agent.cec {key} {TAG}")
    return lines


def merge_crontab(current: str, lines: list[str]) -> str:
    kept = [l for l in current.splitlines() if TAG not in l]
    return "\n".join(kept + lines).strip("\n") + "\n" if kept or lines else ""


def sync_crontab(schedule: dict | None, **kw) -> bool:
    """Replace managed lines in the user crontab; leaves other entries untouched."""
    if not shutil.which("crontab"):
        log.warning("crontab not available; schedule not installed")
        return False
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    current = r.stdout if r.returncode == 0 else ""
    new = merge_crontab(current, cron_lines(schedule, **kw))
    if new == (current.strip("\n") + "\n" if current.strip() else ""):
        return True
    return subprocess.run(["crontab", "-"], input=new, text=True).returncode == 0


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ("tv_on", "tv_off"):
        sys.exit("usage: python -m agent.cec tv_on|tv_off")
    logging.basicConfig(level=logging.INFO)
    res = asyncio.run(tv_power(action == "tv_on"))
    print(res)
    sys.exit(0 if res["ok"] else 1)
