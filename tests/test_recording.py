import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_server import new_game, pending_air_battle, put_state, submit

from flattop import recording
from flattop.bot import bot_orders
from flattop.engine import step
from flattop.model import GameState, Side
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.server import create_app
from flattop.store import Store
from flattop.view import view


@pytest.fixture
def db(tmp_path) -> str:
    return str(tmp_path / "t.db")


@pytest.fixture
def api(db) -> TestClient:
    return TestClient(create_app(db))


def moments(db: str) -> list[GameState]:
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        game_id = c.execute("SELECT id FROM games").fetchone()[0]
        return recording.read(c, game_id, limit=10_000)


def stored(db: str) -> GameState:
    with sqlite3.connect(db) as c:
        return GameState.model_validate_json(c.execute("SELECT state_json FROM games").fetchone()[0])


def test_the_callback_changes_nothing():
    plain = watched = load_scenario("eastern_solomons")
    ticks = []
    for _ in range(24):
        a = step(plain, {s: bot_orders(view(plain, s)) for s in Side}, minutes=60, resolver=AutoResolver())
        b = step(watched, {s: bot_orders(view(watched, s)) for s in Side}, minutes=60, resolver=AutoResolver(),
                 on_tick=lambda s: ticks.append(s.tick))
        assert a.events == b.events
        plain, watched = a.state, b.state
    assert plain.model_dump_json() == watched.model_dump_json()
    assert ticks == list(range(1, 24 * 6 + 1))


def test_pack_drops_the_log_and_keeps_the_rest():
    s = step(load_scenario("eastern_solomons"), minutes=180, resolver=AutoResolver()).state
    assert s.log
    assert recording.unpack(recording.pack(s)) == s.model_copy(update={"log": []})


def test_a_turn_saves_its_start_and_each_step(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    assert moments(db) == []
    submit(api, seat)
    assert [m.tick for m in moments(db)] == list(range(7))
    assert moments(db)[-1] == stored(db).model_copy(update={"log": []})


def test_a_solo_run_through_several_bot_turns_has_no_gap(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    submit(api, seat, advance="run")
    submit(api, seat, advance="run")
    end = stored(db).tick
    assert end > 6
    assert [m.tick for m in moments(db)] == list(range(end + 1))


def test_a_tabletop_result_replaces_its_moment(api, db):
    umpire, waiting = pending_air_battle(api, db)
    before = moments(db)
    e = waiting.pending[0]
    name = e.ships[0].name
    r = api.post(f"/api/seats/{umpire}/engagements/{e.id}", json={"ship_damage": {name: 1}})
    assert r.status_code == 200, r.text
    after = moments(db)
    assert [m.tick for m in after] == [m.tick for m in before]
    damage = lambda m: next(s.damage for t in m.task_forces for s in t.ships if s.name == name)
    assert (damage(before[-1]), damage(after[-1])) == (0, damage(stored(db)))
    assert damage(after[-1]) >= 1


def test_a_turn_that_fails_leaves_no_moment(db, monkeypatch):
    api = TestClient(create_app(db), raise_server_exceptions=False)
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]

    def fail(*_: object) -> None:
        raise RuntimeError("no room on the disk")

    monkeypatch.setattr(Store, "_save", staticmethod(fail))
    assert api.post(f"/api/seats/{seat}/orders", json={}).status_code == 500
    assert moments(db) == []


def test_a_game_from_before_starts_where_it_is(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    old = step(stored(db), minutes=300, resolver=AutoResolver()).state
    put_state(db, seat, old)
    submit(api, seat)
    assert [m.tick for m in moments(db)][:2] == [30, 31]


def test_at_gives_the_moment_or_the_next_one(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    submit(api, seat)
    start = moments(db)[0].time
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        game_id = c.execute("SELECT id FROM games").fetchone()[0]
        assert recording.at(c, game_id, start + timedelta(minutes=20)).tick == 2
        assert recording.at(c, game_id, start - timedelta(hours=5)).tick == 0
        assert recording.at(c, game_id, start + timedelta(days=9)) is None
        assert [m.tick for m in recording.read(c, game_id, after=2, limit=3)] == [3, 4, 5]
