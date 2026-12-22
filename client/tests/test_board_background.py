"""YouVersion-Tagesbild: Board (?bg=1) und Player-Verdrahtung."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLAYER = Path(__file__).resolve().parents[1] / "player"
BOARD_JS = (PLAYER / "board" / "board.js").read_text(encoding="utf-8")
BOARD_CSS = (PLAYER / "board" / "board.css").read_text(encoding="utf-8")
BOARD_HTML = (PLAYER / "board" / "index.html").read_text(encoding="utf-8")
PLAYER_JS = (PLAYER / "player.js").read_text(encoding="utf-8")


def test_board_uses_youversion_bucket_and_bg_param():
    assert "https://votd-background-images-prod.storage.googleapis.com/" in BOARD_JS
    assert 'bgParam === "1" || bgParam === "votd"' in BOARD_JS
    assert "new Image()" in BOARD_JS  # preload before applying
    assert "loadBackground(day)" in BOARD_JS  # re-run on day change (midnight)


def test_board_css_keeps_black_default_and_scrim():
    assert re.search(r"html, body \{[^}]*background: #000", BOARD_CSS)
    assert ".has-bg .view-board { background: transparent; }" in BOARD_CSS
    assert "rgba(0, 0, 0, 0.62)" in BOARD_CSS and "rgba(0, 0, 0, 0.45)" in BOARD_CSS
    assert 'id="bg-photo"' in BOARD_HTML


def test_player_passes_bg_flag_only_when_enabled():
    assert '"/player/board/index.html?v=2" + (opt(it, "background_image", false) === true ? "&bg=1" : "")' in PLAYER_JS


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_day_of_year_function():
    m = re.search(r"function dayOfYear\(isoDate\) \{.*?\n  \}\n", BOARD_JS, re.S)
    assert m
    script = m.group(0) + "console.log(JSON.stringify(['2026-12-22','2026-01-01','2026-12-31','2028-12-31','2028-02-29'].map(dayOfYear)));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [356, 1, 365, 366, 60]


def test_cursor_hidden_everywhere():
    assert "html,body,*{cursor:none !important}" in (PLAYER / "player.css").read_text(encoding="utf-8")
    assert "html, body, * { cursor: none !important; }" in BOARD_CSS
    assert "classList.add(\"cursor\")" not in PLAYER_JS
