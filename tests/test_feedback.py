import os
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from test_server import new_game

from flattop import feedback, store
from flattop.server import create_app

GOOD = {"text": "The log hides Ndeni.", "layout": "tabs", "width": 1280, "height": 720}


@pytest.fixture
def db(tmp_path) -> str:
    return str(tmp_path / "t.db")


@pytest.fixture
def api(db) -> TestClient:
    return TestClient(create_app(db))


def rows(db: str) -> list[dict]:
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in feedback.recent(c)]


def send(api: TestClient, seat: str, **changes):
    return api.post(f"/api/seats/{seat}/feedback", json={**GOOD, **changes})


def test_feedback_is_kept_with_what_the_page_was(api, db):
    seats = new_game(api, mode="two_player")
    assert send(api, seats["japan"], text="  First \n").status_code == 204
    assert send(api, seats["allied"], layout="situation").status_code == 204
    new, old = rows(db)
    assert (old["text"], old["layout"], old["width"], old["height"], old["role"], old["phase"]) == ("First", "tabs", 1280, 720, "japan", 1)
    assert (new["role"], new["layout"]) == ("allied", "situation")


def test_the_seat_token_is_not_kept(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    send(api, seat)
    assert seat not in str(rows(db))


@pytest.mark.parametrize("bad", [{"text": ""}, {"text": "  \n "}, {"text": "x" * 1001}, {"layout": "side"}, {"width": 0}, {"height": 20_001}])
def test_a_wrong_message_is_refused(api, db, bad):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    assert send(api, seat, **bad).status_code == 422
    assert send(api, seat, text="x" * 1000).status_code == 204
    assert len(rows(db)) == 1


def test_a_seat_can_send_20_a_day(api, monkeypatch):
    seats = new_game(api, mode="two_player")
    monkeypatch.setattr(store, "_now", lambda: "2026-12-30T10:00:00+00:00")
    assert [send(api, seats["allied"]).status_code for _ in range(20)] == [204] * 20
    r = send(api, seats["allied"])
    assert (r.status_code, r.json()["detail"]) == (429, "You sent 20 messages in the last 24 hours. Try again tomorrow.")
    assert send(api, seats["japan"]).status_code == 204
    monkeypatch.setattr(store, "_now", lambda: "2026-12-31T11:00:00+00:00")
    assert send(api, seats["allied"]).status_code == 204


def test_an_unknown_seat_cannot_send(api):
    assert send(api, "nobody").status_code == 404


def printed(db: str) -> str:
    return subprocess.run([sys.executable, "-m", "flattop.feedback"], env={**os.environ, "FLATTOP_DB": db}, capture_output=True, text=True, check=True).stdout


def test_the_command_prints_the_newest_first(api, db):
    assert printed(db) == "No feedback.\n"
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    send(api, seat, text="Old one")
    send(api, seat, text="New \x1b[31mone\nsecond line")
    out = printed(db)
    assert out.index("New") < out.index("Old one") and "tabs, 1280 × 720" in out and "second line" in out
    assert "\x1b" not in out  # a message cannot send commands to the terminal
