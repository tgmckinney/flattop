"""Wind: where it comes from, and what it does to a force that launches a strike."""

from collections import Counter
from datetime import datetime, timedelta
from itertools import pairwise

import pytest

from flattop import deck, engine, wind
from flattop.engine import step
from flattop.forecast import _one_side
from flattop.geo import Area, Pos, bearing_deg, destination, distance_nm
from flattop.model import Contact, GameState, Side, WindShift, add_planes
from flattop.openplay import list_phases, load_phase
from flattop.orders import DeckOrder, MoveOrder, OrderError, Orders, StrikeOrder
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.sea import is_land
from flattop.store import GameConfig, Mode, Store
from flattop.view import view
from flattop.weather import generate_weather

AUTO = AutoResolver()
US, JP = Side.ALLIED, Side.JAPAN
START, END = datetime(1942, 8, 23, 4), datetime(1942, 8, 26, 23, 50)


@pytest.fixture
def s0() -> GameState:
    return load_scenario("eastern_solomons")


def off(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


# --- where it comes from -----------------------------------------------------------------------


def test_the_same_seed_gives_the_same_wind():
    assert wind.generate_wind(START, END, 135, 7) == wind.generate_wind(START, END, 135, 7)


def test_the_wind_starts_as_usual_and_shifts_by_45_every_six_hours_at_most():
    checks = shifts = 0
    for seed in range(200):
        w = wind.generate_wind(START, END, 0, seed)
        assert (w[0].at, w[0].from_deg) == (START, 0)
        assert {off(x.from_deg, 0) for x in w} <= {0, 45}
        assert all(0 <= x.from_deg < 360 for x in w)
        assert all(x.at.hour % 6 == 0 and x.at.minute == 0 for x in w[1:])
        assert all(off(a.from_deg, b.from_deg) == 45 and a.at < b.at for a, b in pairwise(w))
        checks += 15  # 06:00 on the 23rd to 18:00 on the 26th
        shifts += len(w) - 1
    assert 0.4 < shifts / checks < 0.6


def test_the_wind_shifts_to_both_sides():
    sides = Counter(w[1].from_deg for seed in range(200) if len(w := wind.generate_wind(START, END, 135, seed)) > 1)
    assert set(sides) == {90, 180} and min(sides.values()) > 60


def test_wind_now(s0):
    assert wind.wind_from(s0) is None
    noon = s0.time.replace(hour=12, minute=0)
    s0.wind = [WindShift(at=s0.time, from_deg=135), WindShift(at=noon, from_deg=90)]
    for t, want in ((s0.time, 135), (noon - timedelta(minutes=10), 135), (noon, 90), (noon + timedelta(days=2), 90)):
        s0.time = t
        assert wind.wind_from(s0) == want


@pytest.mark.parametrize("hour,minute,want", [(4, 0, 6), (6, 0, 12), (11, 50, 12), (18, 10, 24)])
def test_when_the_wind_can_shift_next(hour, minute, want):
    day = datetime(1942, 8, 23)
    assert wind.next_check(day.replace(hour=hour, minute=minute)) == day + timedelta(hours=want)


# --- what each side is told --------------------------------------------------------------------


def shifting(s: GameState) -> GameState:
    s.usual_wind = 135
    s.wind = [WindShift(at=s.time, from_deg=135), WindShift(at=s.time + timedelta(hours=1), from_deg=90)]
    return s


def test_players_see_only_the_wind_of_now(s0):
    v = view(shifting(s0), US).model_dump(mode="json")
    assert v["wind"] == {"from_deg": 135, "next_change": wind.next_check(s0.time).isoformat()}
    assert "usual_wind" not in v


def test_a_game_with_no_wind_says_so(s0):
    assert view(s0, US).wind is None


def test_the_forecast_keeps_the_wind_of_now(s0):
    s = _one_side(shifting(s0), US)
    s.time += timedelta(hours=2)
    assert wind.wind_from(s) == 135
    assert len(s0.wind) == 2


# --- new games ---------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "games.db")


def game(store: Store, game_id: str) -> GameState:
    with store._tx() as c:
        return GameState.model_validate_json(c.execute("SELECT state_json FROM games WHERE id = ?", (game_id,)).fetchone()[0])


def test_each_new_game_has_its_own_wind_and_the_log_keeps_the_seed(store):
    seen = set()
    for _ in range(6):
        game_id, _seats = store.create(GameConfig(mode=Mode.SOLO))
        s = game(store, game_id)
        with store._tx() as c:
            log = c.execute("SELECT payload_json FROM actions WHERE game_id = ? AND kind = 'create'", (game_id,)).fetchone()[0]
        assert '"wind_seed"' in log
        seen.add(tuple((x.at, x.from_deg) for x in s.wind))
    assert len(seen) > 1


@pytest.mark.parametrize("phase", [p for p in list_phases()])
def test_open_play_has_a_wind(phase):
    from flattop.balance import open_start

    data = load_phase(phase)
    attacker = data.attackers[0]
    s = open_start(attacker, data.targets[attacker][0].key, 3, phase)
    assert s.wind[0].from_deg == data.usual_wind == s.usual_wind == 135


def test_generated_clouds_drift_with_the_usual_wind(s0):
    s0.usual_wind = 135
    fronts = [f for seed in range(20) for f in generate_weather(s0, seed)]
    assert all(off(f.drift_deg, 315) <= 40.5 for f in fronts)


# --- the turn and the run ----------------------------------------------------------------------

SEA = Pos(lat=-8.0, lon=164.5)
NINE = datetime(1942, 8, 24, 9)
SE = 135


@pytest.fixture
def alone(s0) -> GameState:
    """TF 16 by itself in open water at 09:00 on a clear day, stopped, with a wind from the southeast that stays."""
    s0.time, s0.weather, s0.airbases = NINE, [], []
    s0.task_forces = [s0.tf("TF16")]
    s0.wind = [WindShift(at=NINE, from_deg=SE)]
    tf = s0.task_forces[0]
    tf.pos, tf.waypoint, tf.speed_kn, tf.route = SEA, None, 0, []
    return s0


def carrier(s: GameState, name: str = "Enterprise"):
    return next(c for t in s.task_forces for c in t.ships if c.name == name)


def on_deck(s: GameState, n: int = 36, name: str = "Enterprise", id_: str = "A-K1", aim: Pos | None = None, when: str = "launch"):
    """A strike of `n` that came on deck just now, with a target 150 nm to the north."""
    air = {"SBD": n} if name in ("Enterprise", "Saratoga") else {"D3A": n}
    p = deck.start_strike(s, carrier(s, name), id_, air, when=when, aim=aim or destination(s.task_forces[0].pos, 0, 150))
    p.armed_at, p.up, p.ready_at = s.time, dict(air), s.time
    return p


def sail(s: GameState, course: float, speed: float = 20) -> None:
    tf = s.task_forces[0]
    tf.waypoint, tf.speed_kn = destination(tf.pos, course, 120), speed
    tf.route = [tf.waypoint]


def tick(s: GameState, n: int = 1, orders: Orders | None = None) -> tuple[GameState, list]:
    r = step(s, {US: orders} if orders else None, minutes=10 * n, resolver=AUTO)
    return r.state, r.events


def left_on_deck(s: GameState, name: str = "Enterprise") -> int:
    p = carrier(s, name).deck.strike
    return sum(p.up.values()) if p else 0


def track(s: GameState, n: int) -> list[tuple[int, Pos]]:
    """(planes on deck, place of the force) after each of `n` steps."""
    out = []
    for _ in range(n):
        s, _ = tick(s)
        out.append((left_on_deck(s), s.task_forces[0].pos))
    return out


def test_the_turn_takes_ten_minutes_and_the_run_is_17_miles(alone):
    on_deck(alone)
    t = track(alone, 5)
    assert [n for n, _ in t] == [36, 24, 12, 0, 0]
    for k in range(4):
        assert distance_nm(SEA, t[k][1]) == pytest.approx(25 * (k + 1) / 6, abs=.05)
        assert bearing_deg(SEA, t[k][1]) == pytest.approx(SE, abs=.2)
    assert t[4][1] == t[3][1], "a force that was stopped stays where the run ended"


def test_with_no_wind_nothing_moves_and_no_time_is_lost(alone):
    alone.wind = []
    on_deck(alone)
    assert track(alone, 3) == [(24, SEA), (12, SEA), (0, SEA)]


@pytest.mark.parametrize("course,turns", [(135, False), (91, False), (179, False), (89, True), (181, True), (315, True)])
def test_a_course_near_the_wind_needs_no_turn(alone, course, turns):
    sail(alone, course)
    on_deck(alone)
    (n, at), *_ = track(alone, 1)
    assert n == (36 if turns else 24)
    assert bearing_deg(SEA, at) == pytest.approx(SE, abs=.2), "the run is straight into the wind"


def test_exactly_45_degrees_is_near_the_wind(alone):
    tf = alone.task_forces[0]
    sail(alone, 90)
    assert not wind.needs_turn(tf, bearing_deg(tf.pos, tf.route[0]) + 45, NINE)
    assert wind.needs_turn(tf, bearing_deg(tf.pos, tf.route[0]) + 45.1, NINE)


def test_after_the_run_the_force_goes_to_its_waypoint(alone):
    sail(alone, 0, 20)
    goal = alone.task_forces[0].waypoint
    on_deck(alone, 12)
    s, _ = tick(alone, 2)
    tf = s.task_forces[0]
    here = tf.pos
    assert (tf.waypoint, tf.speed_kn) == (goal, 20) and distance_nm(SEA, here) == pytest.approx(25 / 3, abs=.05)
    s, _ = tick(s)
    assert distance_nm(here, s.task_forces[0].pos) == pytest.approx(20 / 6, abs=.05)
    assert distance_nm(here, goal) - distance_nm(s.task_forces[0].pos, goal) == pytest.approx(20 / 6, abs=.05)


@pytest.mark.parametrize("ordered,want", [(12, 25), (26, 26), (32, 27)])
def test_the_speed_of_the_run(alone, ordered, want):
    """TF 16 has North Carolina, rated at 27 knots."""
    sail(alone, 0, ordered)
    on_deck(alone)
    assert distance_nm(SEA, track(alone, 1)[0][1]) == pytest.approx(want / 6, abs=.05)


def test_a_new_course_waits_for_the_end_of_the_run(alone):
    on_deck(alone, 24)
    s, _ = tick(alone)
    goal = destination(SEA, 270, 100)
    s, _ = tick(s, orders=Orders(moves=[MoveOrder(tf_id="TF16", waypoint=goal, speed_kn=15)]))
    assert bearing_deg(SEA, s.task_forces[0].pos) == pytest.approx(SE, abs=.2) and left_on_deck(s) == 12
    s, _ = tick(s)
    here = s.task_forces[0].pos
    s, _ = tick(s)
    assert distance_nm(s.task_forces[0].pos, goal) < distance_nm(here, goal) and s.task_forces[0].waypoint is not None


def test_the_run_stops_at_land_and_the_launch_goes_on(alone):
    tf = alone.task_forces[0]
    coast = next(p for p in (destination(Pos(lat=-9.0, lon=159.8), 180, d) for d in range(60)) if is_land(p))  # north coast of Guadalcanal
    tf.pos = destination(coast, 0, 6)
    alone.wind[0].from_deg = 180
    on_deck(alone)
    t = track(alone, 5)
    assert not any(is_land(p) for _, p in t) and [n for n, _ in t] == [36, 24, 12, 0, 0]
    assert t[1][1] == t[2][1] == t[3][1] != tf.pos


def test_the_run_stops_at_the_edge_of_the_area(alone):
    alone.area = Area(south=SEA.lat - .1, north=0, west=150, east=175)
    on_deck(alone)
    s, events = tick(alone, 4)
    assert alone.area.contains(s.task_forces[0].pos) and left_on_deck(s) == 0
    assert s.task_forces[0].pos.lat == pytest.approx(SEA.lat - .1, abs=.01)
    assert not [e for e in events if e.kind == "left_area"]


def test_the_run_follows_a_wind_that_shifts_and_there_is_no_second_turn(alone):
    alone.wind.append(WindShift(at=NINE + timedelta(minutes=20), from_deg=45))
    on_deck(alone)
    t = track(alone, 4)
    assert [n for n, _ in t] == [36, 24, 12, 0]
    assert bearing_deg(t[1][1], t[2][1]) == pytest.approx(45, abs=.2)


def test_a_deck_that_closes_in_the_turn_ends_the_run(alone):
    sail(alone, 0)
    on_deck(alone)
    s, _ = tick(alone)
    ship = carrier(s)
    ship.damage = ship.ratings.deck_out_at
    total = sum(add_planes(ship.deck.aboard).values())
    here = s.task_forces[0].pos
    s, _ = tick(s)
    assert carrier(s).deck.strike.standing_down and sum(carrier(s).deck.aboard.values()) == total
    assert s.task_forces[0].pos.lat > here.lat, "back on its course to the north"


def test_a_turn_that_starts_by_day_ends_in_a_launch(alone):
    sunset = datetime.combine(NINE.date(), alone.daylight.sunset)
    alone.time = sunset.replace(minute=sunset.minute // 10 * 10) - timedelta(minutes=10)
    on_deck(alone)
    _s, events = tick(alone, 5)
    assert any(e.kind == "strike_launched" for e in events)


def test_nothing_changes_a_strike_that_has_turned(alone):
    on_deck(alone)
    s, _ = tick(alone)
    for action in ("clear", "stand_down", "launch_now"):
        with pytest.raises(OrderError, match="is launching"):
            tick(s, orders=Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action=action)]))


def test_launch_now_turns_too(alone):
    on_deck(alone, 12, when="deck")
    s, _ = tick(alone)
    assert s.task_forces[0].pos == SEA
    s, events = tick(s, orders=Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="launch_now")]))
    assert left_on_deck(s) == 12 and s.task_forces[0].pos != SEA and any(e.kind == "into_wind" for e in events)
    s, events = tick(s)
    assert any(e.kind == "strike_launched" for e in events)


def test_scouts_and_patrols_do_not_turn_the_force(alone):
    deck.queue_scouts(alone, carrier(alone), "SBD", 12, 0, 90, 200)
    carrier(alone).deck.want_patrol = 12
    s, _ = tick(alone, 2)
    assert s.task_forces[0].pos == SEA and s.searches


@pytest.fixture
def pair(s0) -> GameState:
    """Kido Butai, with two carriers, in open water."""
    s0.time, s0.weather, s0.airbases = NINE, [], []
    s0.task_forces = [s0.tf("KB")]
    s0.wind = [WindShift(at=NINE, from_deg=SE)]
    tf = s0.task_forces[0]
    tf.pos, tf.waypoint, tf.speed_kn, tf.route = SEA, None, 0, []
    return s0


def test_a_second_strike_during_or_right_after_a_run_needs_no_turn(pair):
    on_deck(pair, 24, "Shokaku", "J-K1")
    s, _ = tick(pair, 2)  # the turn, then 12 planes
    during = s.model_copy(deep=True)
    on_deck(during, 12, "Zuikaku", "J-K2")
    during, _ = tick(during)
    assert left_on_deck(during, "Zuikaku") == 0
    s, _ = tick(s)  # the last 12 planes
    late = s.model_copy(deep=True)
    on_deck(s, 12, "Zuikaku", "J-K2")
    s, events = tick(s)
    assert left_on_deck(s, "Zuikaku") == 0 and not [e for e in events if e.kind == "into_wind"]
    late, _ = tick(late)
    on_deck(late, 12, "Zuikaku", "J-K2")
    late, events = tick(late)
    assert left_on_deck(late, "Zuikaku") == 12 and [e for e in events if e.kind == "into_wind"]


def test_landings_first_counts_the_turn(alone):
    """36 planes need 60 minutes from below. Planes are due in 65: that is enough, but not with a turn."""
    ship = carrier(alone)
    ship.deck.landings_first = True
    deck.start_strike(alone, ship, "A-K1", {"SBD": 36}, aim=destination(SEA, 0, 150)).armed_at = NINE
    due = {"Enterprise": NINE + timedelta(minutes=65)}
    for turn, up in ((0, 12), (10, 0)):
        s = alone.model_copy(deep=True)
        s.time += timedelta(minutes=10)
        deck.work(s, s.task_forces[0], due=due, can_launch=lambda t, p: None, turn_minutes=turn)
        assert left_on_deck(s) == up, turn


def test_a_game_saved_in_a_turn_goes_on_as_if_it_had_not_been(alone):
    sail(alone, 0)
    on_deck(alone)
    for n in range(1, 5):
        s, _ = tick(alone, n)
        again = GameState.model_validate_json(s.model_dump_json())
        assert tick(again, 5 - n)[0].task_forces == tick(alone, 5)[0].task_forces


# --- reach, the target and what others see -----------------------------------------------------


def test_reach_is_measured_from_the_launch_place(alone):
    """SBD: strike radius `r`. The run of 36 planes takes the force 16.7 nm to the southeast."""
    r = alone.aircraft_types["SBD"].strike_radius_nm
    toward, away = destination(SEA, SE, r + 10), destination(SEA, SE + 180, r - 10)
    for aim, goes in ((toward, True), (away, False)):
        s = alone.model_copy(deep=True)
        on_deck(s, aim=aim)
        s, _ = tick(s)
        assert carrier(s).deck.strike.launching is goes
        fresh = alone.model_copy(deep=True)
        order = Orders(strikes=[StrikeOrder(source_id="TF16", parts={"Enterprise": {"SBD": 36}}, aim=aim)])
        if goes:
            tick(fresh, orders=order)
        else:
            with pytest.raises(OrderError, match="strike radius"):
                tick(fresh, orders=order)


def test_launch_place(alone):
    tf = alone.task_forces[0]
    place, minutes = wind.launch_place(alone, tf, 30)
    assert minutes == 40 and distance_nm(SEA, place) == pytest.approx(16.67, abs=.05)
    sail(alone, SE)
    place, minutes = wind.launch_place(alone, tf, 30)
    assert minutes == 30 and distance_nm(SEA, place) == pytest.approx(12.5, abs=.05)
    alone.wind = []
    assert wind.launch_place(alone, tf, 30) == (SEA, 30)


def contact(s: GameState, pos: Pos) -> Contact:
    c = Contact(id="A-C1", side=US, target_id="KB", reported_at=s.time, reported_pos=pos, reported_course=0, reported_speed_kn=0,
                error_nm=5, description="2 carriers")
    s.contacts = [c]
    return c


def test_a_report_during_the_turn_still_counts(alone):
    contact(alone, destination(SEA, 0, 150))
    p = on_deck(alone, 12)
    p.contact_id, p.aim = "A-C1", None
    s, _ = tick(alone)
    moved = destination(SEA, 0, 120)
    s.contacts[0].reported_pos, s.contacts[0].reported_at = moved, s.time
    s, _ = tick(s)
    assert distance_nm(s.strikes[0].aim, moved) < 1


def test_a_sighting_in_a_run_reports_the_run(alone):
    sail(alone, 0, 12)
    on_deck(alone)
    s, _ = tick(alone)
    tf = s.task_forces[0]
    assert engine._motion(s, tf) == (SE, 25)
    s, _ = tick(s, 4)
    assert engine._motion(s, s.task_forces[0])[1] == 12 and off(engine._motion(s, s.task_forces[0])[0], 0) < 20


def test_the_log_says_why_the_force_moves_once_and_to_its_own_side(alone):
    on_deck(alone)
    _s, events = tick(alone, 5)
    told = [e for e in events if e.kind == "into_wind"]
    assert [e.text for e in told] == ["TF 16 (Enterprise) turns into the wind (SE) to launch strike A-K1."]
    assert told[0].visible_to == [US]
    assert "into_wind" not in engine.DEFAULT_INTERRUPTS
    sail(alone, SE)
    _, events = tick(alone, 5)
    assert [e.text for e in events if e.kind == "into_wind"] == ["TF 16 (Enterprise) runs into the wind (SE) to launch strike A-K1."]


def test_the_schedule_shows_the_turn(alone):
    on_deck(alone)
    s, _ = tick(alone, 2)
    assert [(b.kind, b.planes) for b in carrier(s).deck.recent if b.lane == "strike"] == [("turn", 36), ("launch", 12)]


def test_airbases_do_not_care(s0):
    s0.usual_wind, s0.wind = SE, [WindShift(at=s0.time, from_deg=SE)]
    calm = s0.model_copy(deep=True, update={"wind": []})
    a, b = (step(s, minutes=120, resolver=AUTO).state for s in (s0, calm))
    assert a.airbases == b.airbases


# --- found in the review -----------------------------------------------------------------------


def test_a_deck_that_closes_as_the_launch_starts_does_not_move_the_target(pair, monkeypatch):
    """Gunfire closes the deck of one carrier after the crews have started. Her part does not count for the time."""
    sail(pair, SE)
    c = contact(pair, destination(SEA, 0, 120))
    c.side, c.reported_course, c.reported_speed_kn = JP, 0, 20
    for name in ("Shokaku", "Zuikaku"):
        p = on_deck(pair, 12, name, "J-K1")
        p.contact_id, p.aim = c.id, None
    move = engine._move

    def hit(state, hours, out):
        move(state, hours, out)
        ship = carrier(state, "Shokaku")
        ship.damage = ship.ratings.deck_out_at

    monkeypatch.setattr(engine, "_move", hit)
    s, _ = tick(pair)
    assert s.strikes[0].parts == {"Zuikaku": {"D3A": 12}} and distance_nm(s.strikes[0].aim, c.reported_pos) < 30
    assert carrier(s, "Shokaku").deck.strike.standing_down


def test_launch_now_counts_only_the_planes_on_deck(alone):
    """12 of 36 are up: a run of 20 minutes, not 40."""
    r = alone.aircraft_types["SBD"].strike_radius_nm
    order = Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="launch_now")])
    for course, nm, goes in ((SE + 180, r - 10, True), (SE, r + 12, False)):
        s = alone.model_copy(deep=True)
        p = on_deck(s, when="deck", aim=destination(SEA, course, nm))
        p.up, p.ready_at = {"SBD": 12}, None
        if goes:
            assert left_on_deck(tick(s, orders=order)[0]) == 12
        else:
            with pytest.raises(OrderError, match="out of reach"):
                tick(s, orders=order)


def test_a_new_target_is_checked_for_the_whole_strike(pair):
    r = pair.aircraft_types["D3A"].strike_radius_nm
    on_deck(pair, 27, "Shokaku", "J-K1", when="deck")
    on_deck(pair, 6, "Zuikaku", "J-K1", when="deck")
    aim = destination(SEA, SE + 180, r - 12)  # in reach after 20 minutes of run, not after 40
    for name in ("Shokaku", "Zuikaku"):
        with pytest.raises(OrderError, match="strike radius"):
            step(pair, {JP: Orders(decks=[DeckOrder(tf_id="KB", ship=name, action="retarget", aim=aim, when="deck")])}, minutes=10, resolver=AUTO)


def test_a_step_uses_the_wind_at_its_start(alone):
    """The page says that the wind can change at 12:00, so it must not change at 11:50."""
    alone.time = NINE.replace(hour=11, minute=50)
    alone.wind = [WindShift(at=NINE, from_deg=SE), WindShift(at=NINE.replace(hour=12), from_deg=0)]
    sail(alone, SE)
    on_deck(alone, 24)
    t = track(alone, 2)
    assert [n for n, _ in t] == [12, 0]
    assert bearing_deg(SEA, t[0][1]) == pytest.approx(SE, abs=.2) and bearing_deg(t[0][1], t[1][1]) % 360 == pytest.approx(0, abs=.2)
