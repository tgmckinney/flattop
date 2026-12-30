"""What the preview says about a move, and what it must not say."""

from datetime import datetime, timedelta

import pytest
from test_routes import INLAND, NORTH, SOUTH, alone
from test_server import api, db, new_game, put_state  # noqa: F401 - fixtures

from flattop.engine import plot
from flattop.geo import Pos, distance_nm
from flattop.scenario import load_scenario
from flattop.sea import is_land, length_nm, nearest_water


def ask(api, token: str, to: Pos | None, speed: float = 20, tf: str = "TF16"):  # noqa: F811
    move = {"tf_id": tf, "waypoint": to and to.model_dump(), "speed_kn": speed}
    return api.post(f"/api/seats/{token}/preview", json={"moves": [move]})


@pytest.fixture
def seat(api, db) -> str:  # noqa: F811
    token = new_game(api)["allied"]
    put_state(db, token, alone()[0])
    return token


def test_preview_gives_the_route(api, seat):  # noqa: F811
    now = alone()[0].time
    r = ask(api, seat, SOUTH).json()["routes"]["TF16"]
    points = [Pos(**p) for p in r["points"]]
    assert len(points) > 1 and points[-1] == SOUTH
    assert r["distance_nm"] == pytest.approx(length_nm(NORTH, points), abs=0.06)
    assert r["hours"] == pytest.approx(r["distance_nm"] / 20, abs=0.1) and r["moved_nm"] == 0
    assert abs(datetime.fromisoformat(r["arrives"]) - now - timedelta(hours=r["hours"])) < timedelta(minutes=4)
    body = api.get(f"/api/seats/{seat}").json()["view"]["task_forces"][0]
    assert body["waypoint"] is None and body["route"] == []  # it changes nothing


def test_preview_of_a_point_on_land(api, seat):  # noqa: F811
    r = ask(api, seat, INLAND).json()["routes"]["TF16"]
    assert r["moved_nm"] == pytest.approx(distance_nm(INLAND, nearest_water(INLAND)), abs=0.06) and r["moved_nm"] > 0
    assert not is_land(Pos(**r["points"][-1]))


@pytest.mark.parametrize("speed", [0, 1e-300])
def test_preview_with_no_speed(api, seat, speed):  # noqa: F811
    r = ask(api, seat, SOUTH, speed).json()["routes"]["TF16"]
    assert r["hours"] is None and r["arrives"] is None and r["distance_nm"] > 0


def test_preview_of_a_stop_has_no_route(api, seat):  # noqa: F811
    assert ask(api, seat, None, 0).json()["routes"] == {}


def test_preview_refuses_an_enemy_force(api):  # noqa: F811
    r = ask(api, new_game(api)["allied"], SOUTH, tf="KB")
    assert r.status_code == 422 and "points" not in r.text


def test_no_player_response_holds_an_enemy_route(api, db):  # noqa: F811
    s = load_scenario("eastern_solomons")
    kb = s.tf("KB")
    kb.pos, kb.waypoint, kb.speed_kn = NORTH, SOUTH, 5
    plot(s)
    assert len(kb.route) > 1
    seats = new_game(api, mode="two_player")
    put_state(db, seats["allied"], s)
    secret = [str(v) for p in kb.route for v in (p.lat, p.lon)]
    secret = [v for v in secret if len(v) > 5]  # the middles of squares; a short number can occur by chance
    assert secret and any(v in api.get(f"/api/seats/{seats['japan']}").text for v in secret)
    us = f"/api/seats/{seats['allied']}"
    for r in (api.get(us), api.get(f"{us}/report"), api.post(f"{us}/preview", json={}), ask(api, seats["allied"], Pos(lat=-5, lon=165))):
        assert not any(v in r.text for v in secret)
