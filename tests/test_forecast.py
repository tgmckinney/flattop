"""The deck forecast: the same crew work, run ahead without an enemy."""

import time
from datetime import datetime, timedelta

import pytest
from test_deck import AUTO, JP, US, arm, inbound, park, planes, report, ship, strike

from flattop import deck
from flattop.engine import due_home, step
from flattop.forecast import forecast
from flattop.geo import destination
from flattop.model import GameState, WindShift
from flattop.orders import DeckOrder, Orders
from flattop.resolve import TabletopResolver
from flattop.scenario import load_scenario
from flattop.view import view


@pytest.fixture
def alone() -> GameState:
    """24 August, 09:00, clear. TF 16 has a report of a group 100 nm north that is not there."""
    s = load_scenario("eastern_solomons")
    s.time, s.weather = datetime(1942, 8, 24, 9, 0), []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
        if tf.side is JP:
            tf.pos = destination(s.tf("TF16").pos, 0, 2000)
    report(s, "KB")
    s.contacts[-1].reported_pos = destination(s.tf("TF16").pos, 0, 100)
    return s


def at(s: GameState, minutes: int) -> datetime:
    return s.time + timedelta(minutes=minutes)


def test_forecast_matches_what_happens(alone):
    s = alone
    inbound(s, {"Enterprise": {"SBD": 8}})
    s.strikes[-1].return_at = at(s, 20)
    o = Orders(strikes=strike({"Enterprise": planes(36)}, contact_id="A-C9").strikes,
               cap=[{"unit_id": "TF16", "ship": "Enterprise", "fighters": 8}])
    s = step(s, {US: o}, minutes=0, resolver=AUTO).state
    f = forecast(s, US)["Enterprise"]
    real, ready, events, blocks = s, None, [], []
    for _ in range(12):
        r = step(real, minutes=10, resolver=AUTO)
        real, events = r.state, events + r.events
        d = ship(real, "Enterprise").deck
        ready = ready or (d.strike.ready_at if d.strike else None)
        blocks.append([(b.lane, b.kind) for b in d.recent if b.end == real.time])
    assert f.ready_at == ready is not None
    assert f.away_at == next(e.time for e in events if e.kind == "strike_launched")
    for i, now in enumerate(blocks):
        t = at(s, 10 * i + 5)
        assert sorted(now) == sorted((b.lane, b.kind) for b in f.blocks if b.start < t < b.end), t


def test_forecast_blocks_of_one_strike(alone):
    s = step(alone, {US: strike({"Enterprise": planes(36)}, contact_id="A-C9")}, minutes=0, resolver=AUTO).state
    f = forecast(s, US)["Enterprise"]
    got = [(b.kind, int((b.start - s.time).total_seconds() // 60), int((b.end - s.time).total_seconds() // 60), b.planes)
           for b in f.blocks if b.lane == "strike"]
    assert got == [("arm", 0, 30, 36), ("up", 30, 60, 36), ("launch", 60, 90, 36), ("flying", 90, 120, 36)]
    assert not f.conflicts


def test_forecast_does_not_change_the_state(alone):
    arm(alone, "Enterprise", planes(36))
    before = alone.model_dump_json()
    forecast(alone, US)
    assert alone.model_dump_json() == before


def test_forecast_knows_nothing_of_the_enemy():
    s = load_scenario("eastern_solomons")
    s.time = datetime(1942, 8, 24, 9, 0)
    report(s, "KB")
    arm(s, "Enterprise", planes(24)).contact_id = "A-C9"
    inbound(s, {"Saratoga": {"SBD": 8}}, "TF11")
    far, gone = s.model_copy(deep=True), s.model_copy(deep=True)
    for tf in far.task_forces:
        if tf.side is JP:
            tf.pos = destination(s.tf("TF16").pos, 0, 10)
    gone.task_forces = [t for t in gone.task_forces if t.side is US]
    gone.airbases = [b for b in gone.airbases if b.side is US]
    assert forecast(s, US) == forecast(far, US) == forecast(gone, US)


def test_forecast_says_what_goes_wrong(alone):
    s = alone
    for u in [*s.airbases, s.tf("TF11")]:
        u.pos = destination(s.tf("TF16").pos, 180, 900)
    park(s, "Enterprise", up=planes(24))
    inbound(s, {"Enterprise": {"TBF": 6}})
    f = forecast(s, US)["Enterprise"]
    text = " ".join(f.conflicts)
    assert "Strike A-K5" in text and "6 aircraft" in text and "closed" in text and "ditch" in text
    assert not forecast(s, US)["Saratoga"].conflicts


def warnings(events) -> list:
    return [e for e in events if e.kind == "deck_warning"]


def test_warning_30_minutes_before_planes_are_due_to_a_closed_deck(alone):
    s = alone
    park(s, "Enterprise", up=planes(24))
    inbound(s, {"Enterprise": {"TBF": 6}})
    s.strikes[-1].return_at = at(s, 70)
    r = step(s, minutes=120, resolver=AUTO)
    w = warnings(r.events)
    assert [e.time for e in w] == [at(s, 40)] and w[0].visible_to == [US]
    assert "Enterprise" in w[0].text and "Strike A-K5" in w[0].text and "6 aircraft" in w[0].text


def test_no_warning_when_the_deck_will_be_open(alone):
    s = alone
    arm(s, "Enterprise", planes(12)).contact_id = "A-C9"  # away after 50 minutes
    inbound(s, {"Enterprise": {"TBF": 6}})
    s.strikes[-1].return_at = at(s, 70)
    assert not warnings(step(s, minutes=100, resolver=AUTO).events)


def test_warning_before_a_patrol_loses_its_deck(alone):
    s = alone
    d = ship(s, "Enterprise").deck
    d.want_patrol = 8
    s = step(s, minutes=10, resolver=AUTO).state
    park(s, "Enterprise", up={"SBD": 24})
    r = step(s, minutes=200, resolver=AUTO)
    w = warnings(r.events)
    assert len(w) == 1 and "patrol" in w[0].text.lower() and w[0].time == at(s, 150)


def test_recent_work_covers_30_minutes(alone):
    s = step(alone, {US: strike({"Enterprise": planes(36)}, contact_id="A-C9")}, minutes=60, resolver=AUTO).state
    recent = ship(s, "Enterprise").deck.recent
    assert min(b.start for b in recent) == s.time - timedelta(minutes=30)
    assert [(b.kind, b.planes) for b in recent if b.lane == "strike"] == [("up", 36)]


def test_view_with_forecast_is_fast(alone):
    arm(alone, "Enterprise", planes(36))
    t = time.perf_counter()
    v = view(alone, US)
    assert time.perf_counter() - t < 0.5 and set(v.forecast) == {"Enterprise", "Saratoga"}


def test_forecast_covers_a_deck_out_of_action(alone):
    ship(alone, "Enterprise").damage = 2
    f = forecast(alone, US)["Enterprise"]
    assert f.ready_at is None and not [b for b in f.blocks if b.kind == "open"]
    assert deck.rate(ship(alone, "Enterprise")) == 0


def test_forecast_of_a_strike_that_waits_for_an_order(alone):
    o = strike({"Enterprise": planes(12)}, contact_id="A-C9", when="deck")
    s = step(alone, {US: o}, minutes=0, resolver=AUTO).state
    f = forecast(s, US)["Enterprise"]
    assert f.ready_at == at(s, 40) and f.away_at is None
    s = step(s, minutes=60, resolver=AUTO).state
    go = Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="launch_now")])
    s = step(s, {US: go}, minutes=0, resolver=AUTO).state
    assert forecast(s, US)["Enterprise"].away_at == at(s, 10)


def test_forecast_moves_the_group_into_reach(alone):
    tf = alone.tf("TF16")
    alone.contacts[-1].reported_pos = destination(tf.pos, 0, 215)  # an SBD reaches 200
    arm(alone, "Enterprise", {"SBD": 12}).contact_id = "A-C9"
    assert forecast(alone, US)["Enterprise"].away_at is None
    tf.waypoint, tf.speed_kn = destination(tf.pos, 0, 100), 25
    assert forecast(alone, US)["Enterprise"].away_at is not None


def test_forecast_brings_an_outbound_strike_home(alone):
    s = alone
    inbound(s, {"Enterprise": {"SBD": 12}})
    m = s.strikes[-1]
    m.phase, m.return_at, m.aim = "outbound", None, destination(s.tf("TF16").pos, 0, 70)
    m.launched_at, m.arrive_at = at(s, -20), at(s, 10)
    f = forecast(s, US)["Enterprise"]
    assert [b.planes for b in f.blocks if b.kind == "land"] == [12]
    assert deck_due(s) == at(s, 40), "30 minutes out, so 30 minutes back"


def deck_due(s: GameState) -> datetime:
    return due_home(s, s.tf("TF16"))["Enterprise"]


def test_forecast_while_a_battle_waits_for_its_result(alone):
    s = alone
    s.tf("KB").pos = destination(s.tf("TF16").pos, 0, 70)
    inbound(s, {"Enterprise": {"SBD": 12}})
    m = s.strikes[-1]
    m.phase, m.return_at, m.aim = "outbound", None, s.tf("KB").pos
    s = step(s, minutes=10, resolver=TabletopResolver()).state
    assert s.pending
    assert [b.planes for b in forecast(s, US)["Enterprise"].blocks if b.kind == "land"] == [12]


# --- wind --------------------------------------------------------------------------------------


@pytest.fixture
def windy(alone) -> GameState:
    """A strike of 24 for Enterprise, just ordered, on a course to the north with a southeast wind."""
    alone.wind = [WindShift(at=alone.time, from_deg=135)]
    tf = alone.tf("TF16")
    tf.waypoint, tf.speed_kn = destination(tf.pos, 0, 100), 15
    tf.route = [tf.waypoint]
    ship = next(c for c in tf.carriers if c.name == "Enterprise")
    deck.start_strike(alone, ship, "A-K1", {"SBD": 24}, aim=destination(tf.pos, 0, 120))
    return alone


def test_the_forecast_holds_the_turn_and_the_run(windy):
    f = forecast(windy, US)["Enterprise"]
    s, places = windy, [windy.tf("TF16").pos]
    for _ in range(8):  # 30 to arm, 20 to bring up, 10 to turn, 20 to launch
        s = step(s, minutes=10, resolver=AUTO).state
        places.append(s.tf("TF16").pos)
    assert f.away_at == s.time and s.strikes
    assert [b.kind for b in f.blocks if b.lane == "strike"][:5] == ["arm", "up", "turn", "launch", "flying"]
    assert f.run == [places[5], places[8]]


def test_no_run_in_the_forecast_without_a_strike_or_a_wind(windy):
    calm = windy.model_copy(deep=True, update={"wind": []})
    assert forecast(calm, US)["Enterprise"].run == []
    windy.tf("TF16").carriers[0].deck.strike = None
    assert forecast(windy, US)["Enterprise"].run == []


def test_the_forecast_does_not_give_away_a_shift_of_the_wind(windy):
    told = windy.model_copy(deep=True)
    told.wind.append(WindShift(at=windy.time + timedelta(minutes=30), from_deg=0))
    assert forecast(told, US) == forecast(windy, US)
