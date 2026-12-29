"""The game area, the place list, and places in reports."""

from datetime import timedelta

import pytest
from test_engine import AUTO, JP, US

from flattop.engine import DEFAULT_INTERRUPTS, advance, step
from flattop.geo import Area, Pos, destination
from flattop.model import GameState
from flattop.scenario import list_scenarios, load_scenario
from flattop.view import view

DATE_LINE = Area(south=-20, north=20, west=170, east=-170)


def test_area_across_the_date_line():
    a = DATE_LINE
    assert a.width == 20
    assert all(a.contains(Pos(lat=0, lon=x)) for x in (170, 175, 180, -180, -175, -170))
    assert not any(a.contains(Pos(lat=0, lon=x)) for x in (160, 0, -160))
    assert a.centre == Pos(lat=0, lon=180)
    assert a.clamp(Pos(lat=0, lon=160)) == Pos(lat=0, lon=170)
    assert a.clamp(Pos(lat=0, lon=-160)) == Pos(lat=0, lon=-170)
    assert a.shrunk(1) == Area(south=-19, north=19, west=171, east=-171)


def test_area_clamps_latitude():
    a = Area(south=-18, north=0, west=146, east=170)
    assert a.clamp(Pos(lat=5, lon=150)) == Pos(lat=0, lon=150)
    assert a.clamp(Pos(lat=-30, lon=140)) == Pos(lat=-18, lon=146)
    inside = Pos(lat=-9, lon=160)
    assert a.contains(inside) and a.clamp(inside) == inside
    assert not a.contains(Pos(lat=1, lon=160))


@pytest.mark.parametrize("bad", [{"south": 5, "north": 5}, {"west": 150, "east": 150}, {"west": 200}, {"north": 91}])
def test_area_refuses_nonsense(bad):
    with pytest.raises(ValueError):
        Area(**{"south": -10, "north": 0, "west": 140, "east": 160} | bad)


def _northbound() -> GameState:
    """TF 16 is 10 nm south of the north edge and heads out at 20 knots. Everybody else is stopped."""
    s = load_scenario("eastern_solomons")
    s.weather = []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    tf = s.tf("TF16")
    tf.pos = Pos(lat=-10 / 60, lon=165)
    tf.waypoint, tf.speed_kn = destination(tf.pos, 0, 200), 20
    return s


def _left(s: GameState) -> list:
    return [e for e in s.log if e.kind == "left_area"]


def test_a_force_that_leaves_is_told_once():
    s = step(_northbound(), minutes=180, resolver=AUTO).state
    assert [(e.visible_to, e.refs["tf"]) for e in _left(s)] == [([US], "TF16")] and "TF 16" in _left(s)[0].text
    assert not [e for e in view(s, JP).log if e.kind == "left_area"]
    s = s.model_copy(deep=True)
    s.tf("TF16").waypoint = Pos(lat=-1, lon=165)
    s = step(s, minutes=360, resolver=AUTO).state
    assert s.area.contains(s.tf("TF16").pos) and len(_left(s)) == 1  # nothing to say on the way in


def test_leaving_does_not_stop_a_run():
    s = _northbound()
    s = advance(s, resolver=AUTO).state
    assert "left_area" not in DEFAULT_INTERRUPTS and s.log[-1].kind != "left_area" and _left(s)


def test_an_old_game_has_no_area_and_no_message():
    s = GameState.model_validate({k: v for k, v in _northbound().model_dump().items() if k != "area"})
    assert s.area is None and view(s, US).area is None
    s = step(s, minutes=180, resolver=AUTO).state
    assert not _left(s) and s.tf("TF16").pos.lat > 0


@pytest.mark.parametrize("name", list_scenarios())
def test_scenario_area_holds_everything_it_places(name):
    s = load_scenario(name)
    assert s.area
    points = [u.pos for u in [*s.task_forces, *s.airbases]] + [t.objective for t in s.task_forces if t.objective]
    points += [t.waypoint for t in s.task_forces if t.waypoint]
    assert all(s.area.contains(p) for p in points)


def test_both_sides_see_the_area():
    s = load_scenario("eastern_solomons")
    assert view(s, US).area == view(s, JP).area == s.area == Area(south=-18, north=0, west=146, east=170)
    assert s.end - s.time > timedelta(days=2)
