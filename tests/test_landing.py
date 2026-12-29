"""Transports unload at an objective, what the enemy sees of it, and the points."""

from datetime import date, datetime, timedelta

import pytest
from test_engine import AUTO, JP, US

from flattop.engine import DEFAULT_INTERRUPTS, _at_work, _damage_tf, _rng, advance, step
from flattop.geo import destination
from flattop.landing import hours_left, unloading
from flattop.model import Front, GameState, Hit, HitReport
from flattop.orders import MoveOrder, Orders, SearchOrder
from flattop.report import battle_report
from flattop.scenario import load_scenario
from flattop.score import score
from flattop.view import view


def at_beach(hour: int = 20, day: int = 24, nm: float = 2) -> GameState:
    """Clear air. The transports are stopped `nm` from Guadalcanal; everybody else is far away and stopped."""
    s = load_scenario("eastern_solomons")
    s.time, s.weather = datetime(1942, 8, day, hour), []
    for b in s.airbases:
        b.air = {}
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
        if tf.id != "TAN":
            tf.pos = destination(s.tf("TAN").objective, 90 if tf.side is US else 0, 450)
    s.tf("TAN").pos = destination(s.tf("TAN").objective, 0, nm)
    return s


def run(s: GameState, minutes: int, orders: Orders | None = None, side=JP) -> GameState:
    return step(s, {side: orders} if orders else {}, minutes=minutes, resolver=AUTO).state


def loads(s: GameState) -> list[int]:
    return [x.loads for x in s.tf("TAN").ships if x.type == "AP"]


def kinds(s: GameState, prefix: str = "unload") -> list[str]:
    return [e.kind for e in s.log if e.kind.startswith(prefix)]


# --- the work -------------------------------------------------------------------------------------


def test_one_hour_to_anchor_then_a_load_each_hour():
    s = run(at_beach(), 60)
    assert loads(s) == [0, 0, 0] and not unloading(s.tf("TAN"), s.time)
    s = run(s, 10)
    assert unloading(s.tf("TAN"), s.time) and kinds(s) == ["unload_started"]
    s = run(s, 50)
    assert loads(s) == [0, 0, 0]
    s = run(s, 10)
    assert loads(s) == [1, 1, 1]
    assert hours_left(s.tf("TAN"), s.time) == 7
    s = run(s, 60)
    assert loads(s) == [2, 2, 2]


def test_eight_loads_and_then_it_stops():
    s = run(at_beach(), 9 * 60 + 10)
    assert loads(s) == [8, 8, 8] and kinds(s) == ["unload_started", "unload_done"]
    done = next(e for e in s.log if e.kind == "unload_done")
    assert done.visible_to == [JP] and "Reinforcement group" in done.text
    s = run(s, 180)
    assert loads(s) == [8, 8, 8] and len(kinds(s)) == 2 and not unloading(s.tf("TAN"), s.time)


@pytest.mark.parametrize("nm, lands", [(4.9, True), (5.5, False)])
def test_it_must_be_within_five_miles(nm, lands):
    assert bool(kinds(run(at_beach(nm=nm), 90))) is lands


def test_a_moving_force_does_not_unload():
    s = at_beach()
    tf = s.tf("TAN")
    tf.waypoint, tf.speed_kn = destination(tf.pos, 180, 3), 1
    assert not kinds(run(s, 90))


def test_leaving_keeps_the_loads_and_it_can_come_back():
    s = run(at_beach(), 3 * 60 + 40)
    assert loads(s) == [2, 2, 2]
    away = destination(s.tf("TAN").pos, 0, 10)
    s = run(s, 60, Orders(moves=[MoveOrder(tf_id="TAN", waypoint=away, speed_kn=10)]))
    assert loads(s) == [2, 2, 2] and s.tf("TAN").landing is None and kinds(s)[-1] == "unload_stopped"
    s = run(s, 60, Orders(moves=[MoveOrder(tf_id="TAN", waypoint=s.tf("TAN").objective, speed_kn=10)]))
    s = run(s, 110)
    assert loads(s) == [2, 2, 2]  # the part of an hour before it left is lost, and it anchors again
    s = run(s, 40)
    assert loads(s) == [3, 3, 3] and kinds(s) == ["unload_started", "unload_stopped", "unload_started"]


def test_a_surface_action_stops_the_work():
    s = run(at_beach(), 2 * 60 + 40)
    assert loads(s) == [1, 1, 1]
    s = s.model_copy(deep=True)
    s.tf("TAN").ships[0].radar_nm = 20
    s.tf("TF16").pos = destination(s.tf("TAN").pos, 90, 1)
    for _ in range(12):
        s = run(s, 10)
        if any(e.kind == "surface_action" for e in s.log):
            break
    assert kinds(s)[-1] == "unload_stopped" and s.tf("TAN").landing is None


def test_an_air_attack_does_not_stop_it_and_a_sunk_transport_lands_no_more():
    s = run(at_beach(), 2 * 60 + 40).model_copy(deep=True)
    tan = s.tf("TAN")
    boat = next(x for x in tan.ships if x.type == "AP")
    _damage_tf(s, tan, [HitReport(ship=boat.name, cause="bomb", points=2)], _rng(s), [], battle="E1")
    s = run(s, 60)
    assert loads(s) == [1, 2, 2] and boat.sunk


def test_the_owner_hears_when_the_last_transports_are_sunk():
    s = run(at_beach(), 2 * 60 + 40).model_copy(deep=True)
    for x in s.tf("TAN").ships:
        if x.type == "AP":
            x.damage = x.ratings.capacity
    s = run(s, 60)
    assert kinds(s) == ["unload_started", "unload_stopped"]


def test_its_owner_is_stopped_for_the_news():
    assert {"unload_started", "unload_stopped", "unload_done"} <= DEFAULT_INTERRUPTS
    s = advance(at_beach(), resolver=AUTO).state
    assert s.log[-1].kind == "unload_started"


def test_old_save_has_no_landing():
    old = at_beach().model_dump(mode="json")
    for tf in old["task_forces"]:
        tf.pop("landing")
        for x in tf["ships"]:
            x.pop("loads")
    old.pop("keep_score")
    old.pop("head_start")
    s = run(GameState.model_validate(old), 130)
    assert loads(s) == [1, 1, 1] and not s.keep_score


# --- what the enemy sees ---------------------------------------------------------------------------


def seen_by_base(s: GameState) -> list:
    return [e for e in s.log if e.visible_to == [US] and "Henderson Field" in e.text and e.kind == "sighting"]


def test_an_airbase_reports_ships_close_by_once_an_hour_by_day():
    s = run(at_beach(hour=9), 130)
    es = seen_by_base(s)
    assert [e.time.strftime("%H:%M") for e in es] == ["09:10", "10:10", "11:10"]
    assert "3 transports" in es[0].text
    c = next(c for c in view(s, US).contacts if c.id == es[0].refs["contact"])
    assert c.reported_at.strftime("%H:%M") == "11:10"


def test_night_and_cloud_hide_a_landing_from_the_airbase():
    assert not seen_by_base(run(at_beach(hour=20), 300))
    s = at_beach(hour=9)
    s.weather = [Front(id="W", name="Front", pos=s.tf("TAN").pos, at=s.time, radius_nm=30)]
    assert not seen_by_base(run(s, 130))
    assert not seen_by_base(run(at_beach(hour=9, nm=30), 130))


def test_the_airbase_report_does_not_tell_if_they_unload():
    works, waits = at_beach(hour=9), at_beach(hour=9)
    waits.tf("TAN").objective = None
    works, waits = run(works, 190), run(waits, 190)
    assert loads(works) == [2, 2, 2] and loads(waits) == [0, 0, 0]
    assert view(works, US).model_dump(exclude={"forecast"}) == view(waits, US).model_dump(exclude={"forecast"})


def _searched(minutes_there: int, cloud: bool = False) -> str:
    """What a flying boat reports, from a base 100 nm to the east. The search is repeated until it finds them."""
    for seed in range(20):
        s = at_beach(hour=7)
        s.seed = seed
        s.airbases = [b for b in s.airbases if b.id == "NDE"]
        s.airbases[0].air, s.airbases[0].pos = {"PBY": 9}, destination(s.tf("TAN").pos, 90, 100)
        s = run(s, minutes_there).model_copy(deep=True)
        if cloud:
            s.weather = [Front(id="W", name="Front", pos=s.tf("TAN").pos, at=s.time, radius_nm=30, search_factor=1)]
        s = run(s, 80, Orders(searches=[SearchOrder(source_id="NDE", aircraft="PBY", count=9, bearing_from=250, bearing_to=290)]), US)
        if text := " ".join(e.text for e in s.log if e.kind == "sighting" and US in e.visible_to):
            return text
    raise AssertionError("no search found them")


def test_scouts_say_that_transports_unload():
    text = _searched(120)
    assert "3 transports" in text and "Unloading." in text
    assert "Unloading." not in _searched(120, cloud=True)
    assert "Unloading." not in _searched(9 * 60 + 10)  # all ashore


def test_a_force_that_leaves_is_not_reported_as_unloading():
    s = run(at_beach(), 80).model_copy(deep=True)
    tan = s.tf("TAN")
    assert _at_work(s, tan) == " Unloading."
    tan.pos, tan.waypoint, tan.speed_kn = destination(tan.objective, 0, 5.7), destination(tan.objective, 0, 60), 32
    assert _at_work(s, tan) == ""


# --- points ----------------------------------------------------------------------------------------


def end_state() -> GameState:
    s = load_scenario("eastern_solomons")
    s.time, s.keep_score, s.head_start = s.end, True, {}
    return s


def ship(s: GameState, name: str):
    return next(x for t in s.task_forces for x in t.ships if x.name == name)


def sink(s: GameState, *names: str) -> None:
    for n in names:
        x = ship(s, n)
        x.hits, x.damage = [Hit(time=s.end, cause="torpedo", points=x.ratings.capacity)], x.ratings.capacity


def points(s: GameState):
    return score(s, s.start_air).sides


@pytest.mark.parametrize("name, value", [("Saratoga", 52), ("North Carolina", 40), ("Minneapolis", 16), ("Atlanta", 12), ("Dale", 6)])
def test_points_for_a_sunk_ship(name, value):
    s = end_state()
    sink(s, name)
    assert points(s)[JP].sunk == value and points(s)[US].total == 0


def test_points_for_a_light_carrier_and_her_planes():
    s = end_state()
    sink(s, "Ryujo")
    ship(s, "Ryujo").deck.below = {}
    assert (points(s)[US].sunk, points(s)[US].aircraft, points(s)[US].total) == (26, 11, 37)  # 33 planes


@pytest.mark.parametrize("landed, for_lander, for_enemy", [(0, 0, 24), (1, 3, 21), (4, 12, 12), (7, 21, 3), (8, 24, 2)])
def test_points_for_a_transport(landed, for_lander, for_enemy):
    s = end_state()
    ship(s, "Boston Maru").loads = landed
    assert (points(s)[JP].landing, points(s)[US].total) == (for_lander, 0)
    sink(s, "Boston Maru")
    assert (points(s)[JP].landing, points(s)[US].sunk) == (for_lander, for_enemy)


def test_points_for_time_out_of_action():
    s = end_state()
    e = ship(s, "Enterprise")
    e.hits, e.damage = [Hit(time=datetime(1942, 8, 24, 15), cause="bomb", points=1) for _ in range(3)], 3
    assert e.back_on == date(1942, 10, 16)
    r = battle_report(s, s.start_air)
    assert r.sides[US].carrier_weeks_lost == 8 and points(s)[JP].damaged == 16
    d = ship(s, "Dale")
    d.hits, d.damage = [Hit(time=s.end, cause="bomb", points=1)], 1
    assert points(s)[JP].damaged == 16  # 6 x 3 weeks / 26 is less than one point


def test_winner_and_draw():
    s = end_state()
    assert score(s, s.start_air).winner is None
    sink(s, "North Carolina")
    assert score(s, s.start_air).winner is None  # 40 is less than 50
    sink(s, "Atlanta")
    assert score(s, s.start_air).winner is JP
    sink(s, "Shokaku")
    assert points(s)[US].total == points(s)[JP].total == 52 and score(s, s.start_air).winner is None


def test_a_head_start_counts_in_the_total_but_not_as_a_battle():
    s = end_state()
    s.head_start = {US: 60}
    assert (points(s)[US].head_start, points(s)[US].total, points(s)[JP].total) == (60, 60, 0)
    assert score(s, s.start_air).winner is None  # nobody has earned 50
    for x in s.tf("TAN").ships:
        x.loads = 6 if x.type == "AP" else 0
    assert points(s)[JP].total == 54 and score(s, s.start_air).winner is US
    for x in s.tf("TAN").ships:
        x.loads = 8 if x.type == "AP" else 0
    assert points(s)[JP].total == 72 and score(s, s.start_air).winner is JP


def test_eastern_solomons_gives_the_allies_a_head_start():
    assert load_scenario("eastern_solomons").head_start == {US: 60}


def test_report_has_a_score_only_when_the_game_keeps_it():
    s = end_state()
    ship(s, "Boston Maru").loads = 5
    r = battle_report(s, s.start_air)
    assert r.score.sides[JP].landing == 15 and r.sides[JP].loads == 5 and r.sides[US].loads is None
    s.keep_score = False
    r = battle_report(s, s.start_air)
    assert r.score is None and r.sides[JP].loads == 5


def test_no_landing_points_reach_the_enemy():
    s = at_beach(hour=20)
    s.keep_score = True
    s = run(s, 300)
    mine, theirs = view(s, JP), view(s, US)
    assert mine.keep_score and [x.loads for x in mine.task_forces[-1].ships if x.type == "AP"] == [3, 3, 3]
    assert not any(t.landing for t in theirs.task_forces) and "unload" not in theirs.model_dump_json()
    assert s.end - s.time > timedelta(hours=1)
