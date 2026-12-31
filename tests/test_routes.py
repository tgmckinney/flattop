"""Forces that follow a route around land."""

from datetime import timedelta

import pytest
from test_engine import AUTO, US

from flattop.engine import step
from flattop.geo import Pos, bearing_deg, distance_nm
from flattop.model import GameState, TaskForce
from flattop.orders import MoveOrder, OrderError, Orders
from flattop.scenario import check, load_scenario
from flattop.sea import clear, is_land, length_nm, nearest_water, route
from flattop.store import Store
from flattop.wind import heading

NORTH, SOUTH = Pos(lat=-9.0, lon=160.55), Pos(lat=-10.4, lon=160.2)  # of Guadalcanal
INLAND = Pos(lat=-9.6, lon=160.2)


def alone(pos: Pos = NORTH) -> tuple[GameState, TaskForce]:
    """TF 16 stopped at `pos`, with nobody else on the sea."""
    s = load_scenario("eastern_solomons")
    s.weather = []
    s.task_forces = [s.tf("TF16")]
    tf = s.tf("TF16")
    tf.pos, tf.waypoint, tf.speed_kn, tf.route = pos, None, 0, []
    return s, tf


def go(s: GameState, to: Pos | None, speed: float = 20, minutes: int = 0) -> GameState:
    orders = {US: Orders(moves=[MoveOrder(tf_id="TF16", waypoint=to, speed_kn=speed)])}
    return step(s, orders, minutes=minutes, resolver=AUTO).state


def test_a_force_goes_round_guadalcanal():
    s, _ = alone()
    s = go(s, SOUTH)
    length = length_nm(NORTH, s.tf("TF16").route)
    assert not clear(NORTH, SOUTH) and length > distance_nm(NORTH, SOUTH) and len(s.tf("TF16").route) > 1
    began, arrived = s.time, []
    while s.tf("TF16").waypoint:
        r = step(s, minutes=10, resolver=AUTO)
        s = r.state
        arrived += [e for e in r.events if e.kind == "waypoint"]
        assert not is_land(s.tf("TF16").pos)
        assert s.time - began < timedelta(days=1)
    assert distance_nm(s.tf("TF16").pos, SOUTH) < 0.01 and s.tf("TF16").route == [] and s.tf("TF16").speed_kn == 0
    assert (s.time - began).total_seconds() / 3600 == pytest.approx(length / 20, abs=1 / 6)
    assert len(arrived) == 1


def test_one_step_can_pass_a_turn():
    s, tf = alone(Pos(lat=-5, lon=165))
    turn, end = Pos(lat=-5, lon=165 + 1 / 60), Pos(lat=-6, lon=165 + 1 / 60)
    tf.route, tf.waypoint, tf.speed_kn = [turn, end], end, 30
    after = step(s, minutes=10, resolver=AUTO).state.tf("TF16")
    assert after.route == [end] and after.waypoint == end and after.speed_kn == 30
    assert distance_nm(tf.pos, turn) + distance_nm(turn, after.pos) == pytest.approx(5, abs=0.01)


def test_an_order_for_a_point_on_land_goes_to_the_nearest_water():
    s, _ = alone()
    tf = go(s, INLAND).tf("TF16")
    assert tf.waypoint == nearest_water(INLAND) == tf.route[-1]


def test_stop_clears_the_route():
    s, _ = alone()
    tf = go(go(s, SOUTH), None, 0).tf("TF16")
    assert tf.route == [] and tf.waypoint is None


def test_a_waypoint_with_no_route_gets_one():
    s, tf = alone()
    tf.waypoint, tf.speed_kn = SOUTH, 20
    after = step(s, minutes=10, resolver=AUTO).state.tf("TF16")
    assert len(after.route) > 1 and after.route[-1] == SOUTH
    assert distance_nm(tf.pos, after.pos) == pytest.approx(20 / 6, abs=0.1)


def test_a_changed_waypoint_does_not_keep_the_old_route():
    s, _ = alone()
    s = go(s, SOUTH)
    s.tf("TF16").waypoint = other = Pos(lat=-8.5, lon=160.6)
    assert step(s, minutes=0, resolver=AUTO).state.tf("TF16").route == list(route(NORTH, other)) != []


def test_a_force_on_land_sails_off_it_and_does_not_jump():
    s, tf = alone(INLAND)
    s = go(s, Pos(lat=-5, lon=165), 20, minutes=10)
    assert distance_nm(tf.pos, s.tf("TF16").pos) <= 20 / 6 + 0.01
    s = step(s, minutes=120, resolver=AUTO).state
    assert not is_land(s.tf("TF16").pos)


def test_the_course_is_the_course_of_the_present_leg():
    s, _ = alone()
    tf = go(s, SOUTH).tf("TF16")
    assert heading(tf) == bearing_deg(tf.pos, tf.route[0]) != bearing_deg(tf.pos, SOUTH)


def test_routes_stay_in_the_game_area():
    s, _ = alone(nearest_water(Pos(lat=-9.12, lon=160.15)))
    tf = go(s, Pos(lat=-7.05, lon=155.8)).tf("TF16")
    assert tf.route == list(route(tf.pos, Pos(lat=-7.05, lon=155.8), s.area)) and all(s.area.contains(p) for p in tf.route)


def test_an_old_save_shows_its_route_when_it_loads(tmp_path):
    from test_server import put_state

    from flattop.store import GameConfig
    db = str(tmp_path / "g.db")
    store = Store(db)
    _, seats = store.create(GameConfig(scenario="eastern_solomons", mode="solo"))
    token = seats["allied"]
    s, tf = alone()
    tf.waypoint, tf.speed_kn = SOUTH, 20
    put_state(db, token, s)
    state = store.seat(token)[2]
    assert len(state.tf("TF16").route) > 1


def test_a_landing_on_land_is_refused():
    s = load_scenario("eastern_solomons")
    check(s)
    s.tf("TAN").objective = INLAND
    with pytest.raises(ValueError, match="TAN: the objective is on land."):
        check(s)


def test_a_waypoint_off_the_chart_is_refused():
    s, _ = alone()
    with pytest.raises(OrderError, match="the waypoint is outside the chart"):
        go(s, Pos(lat=-15, lon=-149))


def test_an_old_save_with_a_waypoint_off_the_chart_still_runs():
    s, tf = alone()
    tf.waypoint, tf.speed_kn = Pos(lat=-15, lon=-149), 20
    s = step(s, minutes=120, resolver=AUTO).state
    assert not is_land(s.tf("TF16").pos) and s.tf("TF16").route
