"""The plan of a strike for the strike card: it must be what the engine then does."""

from datetime import datetime, timedelta
from importlib.resources import files

import pytest

from flattop import engine
from flattop.engine import step
from flattop.geo import Pos, destination, distance_nm
from flattop.model import Contact, Front, GameState, Side, StrikeMission, WindShift
from flattop.orders import DeckOrder, MoveOrder, Orders, StrikeOrder
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.strikeplan import CardAnswer, CardQuery, Launcher, StrikePlan, answer

AUTO = AutoResolver()
US, JP = Side.ALLIED, Side.JAPAN
NINE = datetime(1942, 8, 24, 9)
SEA = Pos(lat=-9.5, lon=165.5)
"""Open water, far from land."""


@pytest.fixture
def s() -> GameState:
    """09:00, a southeast wind, TF 16 stopped in open water, TF 11 far away, one contact."""
    s = load_scenario("eastern_solomons")
    s.time, s.weather, s.contacts, s.searches = NINE, [], [], []
    s.wind = [WindShift(at=NINE, from_deg=135)]
    s.task_forces = [t for t in s.task_forces if t.id in ("TF16", "TF11", "KB")]
    for t in s.task_forces:
        t.waypoint, t.route, t.speed_kn = None, [], 0
        for c in t.carriers:
            c.deck.want_patrol, c.deck.patrols = 0, []
    s.tf("TF16").pos, s.tf("TF11").pos, s.tf("KB").pos = SEA, destination(SEA, 180, 60), destination(SEA, 0, 700)
    s.contacts = [Contact(id="A-C9", side=US, target_id="KB", reported_at=NINE, reported_pos=destination(SEA, 0, 130),
                          reported_course=180, reported_speed_kn=20, error_nm=8, description="2 carriers")]
    return s


def order(n: int = 24, *, when: str = "launch", aim: Pos | None = None, source: str = "TF16", **parts) -> StrikeOrder:
    return StrikeOrder(source_id=source, parts=parts or {"Enterprise": {"SBD": n}}, when=when, aim=aim, contact_id=None if aim else "A-C9")


def plan(s: GameState, o: StrikeOrder | None = None, **q) -> StrikePlan:
    p = answer(s, US, CardQuery(order=o, **q)).plan
    assert p is not None
    return p


def launchers(s: GameState, contact: str | None = "A-C9", side: Side = US) -> dict[str, Launcher]:
    return {x.ship or x.unit_id: x for x in answer(s, side, CardQuery(contact_id=contact)).launchers}


def play(s: GameState, o: StrikeOrder, minutes: int) -> GameState:
    return step(s, {US: Orders(strikes=[o])}, minutes=minutes, resolver=AUTO).state


# --- it is what the engine does ------------------------------------------------------------------


@pytest.mark.parametrize("windy", [True, False])
@pytest.mark.parametrize("n", [12, 24, 36])
@pytest.mark.parametrize("course", [0, 180, None])
def test_the_plan_is_what_the_engine_does(s, course, n, windy):
    if not windy:
        s.wind = []
    aim = destination(SEA, 20, 120) if course is None else None
    if course is not None:
        s.contacts[0].reported_course = course
        s.contacts[0].reported_pos = destination(SEA, 0, 90)
    o = order(n, aim=aim)
    p = plan(s, o)
    assert p.error is None and p.waits is None and p.in_reach
    left = play(s, o, int((p.away_at - NINE).total_seconds() // 60))
    m = left.strikes[0]
    assert m.launched_at == p.away_at and m.arrive_at == p.arrive_at
    assert distance_nm(m.aim, p.aim) < .1 and distance_nm(left.tf("TF16").pos, p.launch_from) < .1
    assert p.distance_nm == pytest.approx(distance_nm(left.tf("TF16").pos, m.aim), abs=1)
    assert [x.kind for x in p.legs] == ["arm", "up", *(["turn"] if windy else []), "launch", "fly"]
    assert p.legs[0].start == NINE and p.legs[-1].end == p.arrive_at
    assert all(a.end == b.start for a, b in zip(p.legs, p.legs[1:], strict=False))
    assert p.ready_at == next(x.end for x in p.legs if x.kind == "up")


def test_the_strike_attacks_when_the_plan_says(s):
    s.tf("KB").pos = destination(SEA, 0, 100)
    s.contacts[0].reported_pos, s.contacts[0].reported_speed_kn = s.tf("KB").pos, 0
    o = order(12)
    p = plan(s, o)
    log = play(s, o, 180).log
    assert next(e.time for e in log if e.kind == "attack") == p.arrive_at


def test_an_airfield_leaves_at_once(s):
    b = next(b for b in s.airbases if b.side is US and b.air.get("B17"))
    b.pos = destination(SEA, 180, 200)
    o = StrikeOrder(source_id=b.id, aircraft={"B17": 5}, contact_id="A-C9")
    p = plan(s, o)
    m = play(s, o, 0).strikes[0]
    assert (p.away_at, p.arrive_at, p.aim) == (NINE, m.arrive_at, m.aim) and [x.kind for x in p.legs] == ["fly"]


@pytest.mark.parametrize("off,goes", [(-6, True), (6, False)])
def test_in_reach_is_what_launches(s, off, goes):
    s.contacts[0].reported_speed_kn = 0
    r = s.aircraft_types["SBD"].strike_radius_nm
    s.contacts[0].reported_pos = destination(SEA, 135, r + 17 + off)  # 24 planes: the run is 30 minutes, 12.5 nm
    s.contacts[0].reported_pos = destination(plan(s, order(24, aim=destination(SEA, 135, 100))).launch_from, 135, r + off)
    p = plan(s, order(24))
    assert p.in_reach is goes and (p.away_at is not None) is goes
    assert p.waits == (None if goes else "The target is out of reach.")
    assert bool(play(s, order(24), 120).strikes) is goes
    held = play(s, order(24, when="deck"), 60).tf("TF16").carriers[0].deck.strike
    assert sum(held.up.values()) == 24, "a hold on deck does not look at the reach"


def test_a_hold_has_no_arrival(s):
    low, up = plan(s, order(36, when="below")), plan(s, order(36, when="deck"))
    assert (low.ready_at, low.away_at, low.arrive_at, low.minutes_to_leave) == (NINE + timedelta(minutes=30), None, None, 70)
    assert (up.ready_at, up.away_at, up.arrive_at, up.minutes_to_leave) == (NINE + timedelta(minutes=60), None, None, 40)
    assert low.waits is None and up.waits is None and low.chance and low.distance_nm


def test_a_strike_that_waits_for_landings_says_so(s):
    c = s.tf("TF16").carriers[0]
    c.deck.landings_first = True
    c.deck.below["TBF"] -= 12
    s.strikes = [StrikeMission(id="A-K8", side=US, source_id="TF16", aircraft={"TBF": 12}, parts={"Enterprise": {"TBF": 12}}, aim=SEA,
                               launched_at=NINE - timedelta(hours=2), arrive_at=NINE - timedelta(hours=1), phase="inbound",
                               return_at=NINE + timedelta(minutes=50))]
    p = plan(s, order(36))
    assert p.away_at is None and p.waits in ("It waits for planes to land.", "It waits for room on deck.")
    assert p.distance_nm and p.arrive_at is None


def test_no_target_has_no_aim(s):
    p = plan(s, StrikeOrder(source_id="TF16", parts={"Enterprise": {"SBD": 12}}, when="below"))
    assert p.aim is None and p.distance_nm is None and p.in_reach is None and p.chance is None and p.ready_at


# --- the report ----------------------------------------------------------------------------------


def test_the_report_at_arrival(s):
    p = plan(s, order(12))
    age = (p.arrive_at - NINE).total_seconds() / 3600
    assert p.report_age_minutes == round(age * 60) and p.uncertainty_nm == pytest.approx(8 + 12 * age, abs=.1)
    grown = 12 * age
    for error, chance in ((30 - grown - .1, "good"), (30 - grown + .1, "fair"), (48 - grown - .1, "fair"), (48 - grown + .1, "poor")):
        s.contacts[0].error_nm = error
        assert plan(s, order(12)).chance == chance


def test_a_point_has_no_chance(s):
    p = plan(s, order(12, aim=destination(SEA, 0, 100)))
    assert p.chance is None and p.uncertainty_nm is None and p.find_nm == 30


def test_night_and_cloud(s):
    aim = destination(SEA, 0, 100)
    o = order(12, aim=aim)
    front = Front(id="WX", name="w", pos=aim, at=NINE, radius_nm=40, acquire_nm=10)
    s.weather = [front]
    assert (plan(s, o).find_nm, plan(s, o).cloud_nm) == (10, None)
    front.pos = destination(aim, 0, 60)  # 20 nm from the aim point: it touches the circle only
    assert (plan(s, o).find_nm, plan(s, o).cloud_nm) == (30, 10)
    front.pos = destination(aim, 0, 120)
    assert (plan(s, o).find_nm, plan(s, o).cloud_nm) == (30, None)
    s.weather = []
    s.time = s.wind[0].at = NINE.replace(hour=16, minute=30)
    assert plan(s, order(12, aim=destination(SEA, 0, 180))).find_nm == 8, "it arrives after dusk"


def test_a_front_that_nobody_has_seen_yet_is_not_in_the_plan(s):
    aim = destination(SEA, 0, 100)
    s.weather = [Front(id="WX", name="w", pos=aim, at=NINE, radius_nm=40, acquire_nm=10, start=NINE + timedelta(minutes=30))]
    assert (plan(s, order(12, aim=aim)).find_nm, plan(s, order(12, aim=aim)).cloud_nm) == (30, None)


# --- who launches ----------------------------------------------------------------------------------


def test_launchers(s):
    got = launchers(s)
    e = got["Enterprise"]
    assert next(iter(got)) == "Enterprise" and e.unit_id == "TF16" and e.in_reach and e.why_not is None and e.limit == 36
    assert e.load == {"SBD": 36} and e.ready == {"F4F": 29, "SBD": 36, "TBF": 15}
    assert "Shokaku" not in got and "Truk" not in got
    s.tf("TF16").carriers[0].deck.below["SBD"] = 20
    assert launchers(s)["Enterprise"].load == {"SBD": 20, "TBF": 15}
    assert e.distance_nm == pytest.approx(plan(s.model_copy(deep=True), order(20)).distance_nm, abs=12)


def test_the_row_of_a_moving_force_counts_its_way(s):
    tf = s.tf("TF16")
    tf.waypoint, tf.speed_kn = destination(SEA, 180, 100), 25
    tf.route = [tf.waypoint]
    assert launchers(s)["Enterprise"].distance_nm == pytest.approx(plan(s, order(36)).distance_nm, abs=1)


def test_launchers_that_cannot_go_say_why(s):
    s2 = play(s, order(12), 0)
    x = launchers(s2)["Enterprise"]
    assert x.strike_id == "A-K1" and x.why_not == "She has a strike in preparation."
    c = s.tf("TF11").carriers[0]
    c.damage = c.ratings.deck_out_at
    assert launchers(s)["Saratoga"].why_not == "Her flight deck is closed."
    b = next(b for b in s.airbases if b.side is US and b.air.get("B17"))
    assert launchers(s)[b.id].why_not is None and launchers(s)[b.id].load == {"B17": b.air["B17"]}
    s.time = NINE.replace(hour=3)
    s.wind[0].at = s.time
    assert launchers(s)[b.id].why_not == "Airfields launch strikes in daylight only."
    assert launchers(s)["Enterprise"].why_not is None


def test_no_target_gives_rows_without_a_distance(s):
    x = launchers(s, None)["Enterprise"]
    assert x.distance_nm is None and x.in_reach is None and x.load


# --- a strike that exists --------------------------------------------------------------------------


def test_the_plan_of_a_strike_in_preparation(s):
    first = plan(s, order(24))
    later = play(s, order(24), 40)
    p = plan(later, strike_id="A-K1")
    assert (p.away_at, p.arrive_at) == (first.away_at, first.arrive_at) and p.strike_id == "A-K1"
    assert [(x.kind, x.start, x.end) for x in p.legs] == [(x.kind, x.start, x.end) for x in first.legs]


def test_the_plan_counts_a_new_order_for_it(s):
    later = play(s, order(24), 40)
    engine.apply_orders(later, US, Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="retarget", when="below")]), [])
    p = plan(later, strike_id="A-K1")
    assert p.away_at is None and p.minutes_to_leave == 20 + 10 + 20


def test_two_carriers_make_one_plan(s):
    s.contacts[0].side = JP
    s.contacts[0].reported_pos = destination(s.tf("KB").pos, 0, 120)
    o = order(source="KB", Shokaku={"D3A": 24}, Zuikaku={"D3A": 12})
    p = answer(s, JP, CardQuery(order=o)).plan
    m = step(s, {JP: Orders(strikes=[o])}, minutes=int((p.away_at - NINE).total_seconds() // 60), resolver=AUTO).state.strikes[0]
    assert (m.arrive_at, sum(m.aircraft.values())) == (p.arrive_at, 36)


@pytest.mark.parametrize("off,inside", [(20, True), (40, False)])
def test_a_strike_in_the_air_has_the_newest_report(s, off, inside):
    p0 = plan(s, order(12))
    air = play(s, order(12), int((p0.away_at - NINE).total_seconds() // 60) + 10)
    assert plan(air, strike_id="A-K1").newest is None, "nothing new"
    m, c = air.strikes[0], air.contacts[0]
    c.reported_at, c.reported_speed_kn, c.reported_pos = air.time, 0, destination(m.aim, 90, off)
    p = plan(air, strike_id="A-K1")
    assert p.newest.off_nm == pytest.approx(off, abs=.1) and p.newest.inside is inside and p.newest.reported_at == air.time
    assert p.home_at == engine.strike_home_at(m) and p.aim == m.aim and p.arrive_at == m.arrive_at


def test_a_strike_that_is_gone_has_no_plan(s):
    assert answer(s, US, CardQuery(strike_id="A-K7")).plan is None
    away = step(s, {US: Orders(strikes=[order(12)])}, minutes=60, resolver=AUTO).state
    assert answer(away, JP, CardQuery(strike_id="A-K1")).plan is None, "it is the enemy's"


# --- errors, secrets -------------------------------------------------------------------------------


@pytest.mark.parametrize("o,why", [
    (order(37), "37 aircraft requested, 36 fit on deck"),
    (order(12, aim=destination(SEA, 0, 400)), "strike radius 200 nm"),
    (order(Enterprise={"TBF": 30}), "only 15 TBF available"),
    (order(source="TF99", Enterprise={"SBD": 1}), "TF99"),
])
def test_the_reason_of_a_refusal(s, o, why):
    before = s.model_dump_json()
    p = plan(s, o)
    assert why in p.error and p.away_at is None
    assert s.model_dump_json() == before


def test_a_refused_point_still_has_its_distance(s):
    p = plan(s, order(12, aim=destination(SEA, 0, 400)))
    assert p.distance_nm > 390 and p.in_reach is False


def test_the_card_knows_no_secrets(s):
    def all_of(x: GameState) -> list[CardAnswer]:
        return [answer(x, US, CardQuery(order=order(24), contact_id="A-C9")), answer(x, US, CardQuery(contact_id="A-C9"))]

    want = all_of(s)
    kb = s.tf("KB")
    kb.pos, kb.speed_kn, kb.waypoint = destination(SEA, 0, 100), 25, SEA
    kb.route = [SEA]
    kb.carriers[0].damage = 3
    s.wind.append(WindShift(at=NINE + timedelta(minutes=30), from_deg=0))
    assert all_of(s) == want
    assert "KB" not in "".join(a.model_dump_json() for a in want)


def test_a_move_in_the_draft_counts(s):
    here = plan(s, order(24))
    engine.apply_orders(s, US, Orders(moves=[MoveOrder(tf_id="TF16", waypoint=destination(SEA, 135, 100), speed_kn=20)]), [])
    assert plan(s, order(24)).away_at == here.away_at - timedelta(minutes=10), "the course is into the wind: no turn"


@pytest.mark.parametrize("age,chance", [(100, "good"), (110, "fair"), (190, "fair"), (200, "poor")])
def test_the_ages_in_the_guide(s, age, chance):
    """The guide says: a report exact to 10 nm is good up to 1 h 40 min, and fair up to 3 h 10 min."""
    c = s.contacts[0]
    c.reported_speed_kn, c.error_nm = 0, 10
    c.reported_at -= timedelta(minutes=age - plan(s, order()).report_age_minutes)
    p = plan(s, order())
    assert (p.report_age_minutes, p.chance) == (age, chance)
    text = files("flattop.web").joinpath("guide.html").read_text(encoding="utf-8")
    assert "up to 1 h 40 min" in text and "up to 3 h 10 min" in text
