"""The game area, the place list, and places in reports."""

from datetime import timedelta

import pytest
from test_deck import report
from test_engine import AUTO, JP, US, staged

from flattop.engine import DEFAULT_INTERRUPTS, advance, step
from flattop.geo import Area, Pos, bearing_deg, destination, distance_nm, fmt_pos
from flattop.model import GameState
from flattop.orders import Orders, SearchOrder
from flattop.places import near, places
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


# --- the place list -----------------------------------------------------------------------------


def test_place_list_is_sound():
    ps = places()
    assert 100 <= len(ps) <= 150 and len({p.id for p in ps}) == len({p.name for p in ps}) == len(ps)
    theatre = Area(south=-50, north=60, west=95, east=-150)
    for p in ps:
        assert theatre.contains(p.pos) and p.kinds and p.source, p.id
        assert p.kinds == ["water"] or "water" not in p.kinds, p.id
        assert p.modern != p.name
    for name in ("Port Moresby", "Rabaul", "Shortland", "Truk", "Tulagi", "Nouméa", "Midway", "Pearl Harbor"):
        assert next(p for p in ps if p.name == name).rank == 1


@pytest.mark.parametrize("name", list_scenarios())
def test_each_scenario_base_is_a_place(name):
    by_name = {p.name: p for p in places()}
    for b in load_scenario(name).airbases:
        assert distance_nm(by_name[b.name].pos, b.pos) <= 10, b.name


def test_near():
    tulagi = next(p.pos for p in places() if p.name == "Tulagi")
    assert near(destination(tulagi, 45, 3)) == "near Tulagi"
    assert near(destination(tulagi, 45, 61)) == "60 nm north-east of Tulagi"
    assert near(Pos(lat=30, lon=-150)) is None  # more than 200 nm from every place
    lunga = next(p for p in places() if p.name == "Lunga Point")
    assert lunga.rank == 3 and "Lunga" not in near(lunga.pos)
    malaita = next(p for p in places() if p.name == "Malaita")
    assert "Malaita" not in near(malaita.pos)  # 90 nm long: a distance from its middle would mislead
    coral = next(p for p in places() if p.name == "Coral Sea")
    assert "Coral Sea" not in (near(coral.pos) or "")


def _search_game() -> GameState:
    s = load_scenario("eastern_solomons")
    s.weather = []
    s = staged(s)
    s.searches = []
    return s


def test_sighting_names_a_place_from_the_reported_position():
    s = _search_game()
    kb = s.tf("KB")
    brg = bearing_deg(s.tf("TF16").pos, kb.pos)
    o = Orders(searches=[SearchOrder(source_id="TF16", ship="Enterprise", aircraft="SBD", count=8,
                                     bearing_from=(brg - 20) % 360, bearing_to=(brg + 20) % 360)])
    s = step(s, {US: o}, minutes=240, resolver=AUTO).state
    c = next(c for c in s.contacts if c.side is US and c.target_id == "KB")
    e = next(e for e in s.log if e.kind == "sighting" and US in e.visible_to and e.refs["contact"] == c.id)
    assert f"at {fmt_pos(c.reported_pos)}, {near(c.reported_pos)}, course" in e.text


def test_contacts_have_the_words_for_where_they_are_now():
    s = _search_game()
    report(s, "KB")
    v = next(iter(view(s, US).contacts))
    assert v.near == near(v.estimated_pos)
