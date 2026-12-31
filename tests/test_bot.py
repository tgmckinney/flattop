import sqlite3
from datetime import datetime

import pytest
from test_deck import report
from test_engine import AUTO, JP, US, staged

from flattop.balance import play
from flattop.bot import bot_orders
from flattop.engine import DEFAULT_INTERRUPTS, apply_orders, step
from flattop.geo import Pos, bearing_deg, destination, distance_nm
from flattop.model import GameState, Returning, Side, WindShift
from flattop.orders import Orders
from flattop.scenario import load_scenario
from flattop.sea import clear, is_land, nearest_water, reach
from flattop.store import GameConfig, Store, _keep_valid
from flattop.view import view


def play_japan(s: GameState, hours: int) -> tuple[GameState, list]:
    events = []
    for _ in range(hours):
        o = bot_orders(view(s, JP))
        apply_orders(s.model_copy(deep=True), JP, o, [])  # every bot order must be legal
        r = step(s, {JP: o}, minutes=60, resolver=AUTO)
        events += r.events
        s = r.state
    return s, events


def test_bot_finds_and_strikes():
    s, events = play_japan(staged(load_scenario("eastern_solomons")), 6)
    kinds = [e.kind for e in events if JP in e.visible_to]
    assert "sighting" in kinds and "strike_launched" in kinds
    assert kinds.index("sighting") < kinds.index("strike_launched")
    assert any(e.kind == "attack" and US in e.visible_to for e in events), "US carriers should come under attack"
    assert any(c.deck.want_patrol for c in s.tf("KB").carriers)


def test_bot_is_blind_to_enemy_truth():
    s = staged(load_scenario("eastern_solomons"))
    moved = s.model_copy(deep=True)
    moved.tf("TF16").pos = destination(moved.tf("TF16").pos, 90, 80)  # unseen, so it must not matter
    assert view(s, JP) == view(moved, JP)
    assert bot_orders(view(s, JP)) == bot_orders(view(moved, JP))


def test_bot_does_not_restrike_a_spent_report():
    s, events = play_japan(staged(load_scenario("eastern_solomons")), 10)
    launches = [(e.time, e.refs["contact"]) for e in events if e.kind == "strike_launched" and JP in e.visible_to]
    reported = {c.id: [] for c in s.contacts if c.side is JP}
    for e in events:
        if e.kind == "sighting" and JP in e.visible_to:
            reported[e.refs["contact"]].append(e.time)
    for i, (t, cid) in enumerate(launches):
        earlier = [t0 for t0, c in launches[:i] if c == cid and t0 < t]  # same-phase launches from two carriers are fine
        if earlier:
            assert any(max(earlier) < r <= t for r in reported[cid]), f"{cid} struck again at {t} without a new report"


def test_solo_game_runs_the_bot(tmp_path):
    db = tmp_path / "t.db"
    store = Store(db)
    _, seats = store.create(GameConfig(mode="solo", solo_side="allied"))
    with sqlite3.connect(db) as c:
        c.execute("UPDATE games SET state_json = ?", (staged(load_scenario("eastern_solomons")).model_dump_json(),))
    for _ in range(4):
        store.submit(seats["allied"], Orders(), "phase")
    _, _, state, status = store.seat(seats["allied"])
    assert status.phase == 5
    assert any(e.kind == "attack" and US in e.visible_to for e in state.log)
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM actions WHERE kind = 'bot' AND role = 'japan'").fetchone()[0] >= 4


def test_solo_run_bot_acts_without_leaking_its_timing(tmp_path):
    """One 'run' submission: the bot re-plans on its private events, but the player's clock only
    stops on something the player can see."""
    db = tmp_path / "t.db"
    store = Store(db)
    _, seats = store.create(GameConfig(mode="solo", solo_side="allied"))
    with sqlite3.connect(db) as c:
        c.execute("UPDATE games SET state_json = ?", (staged(load_scenario("eastern_solomons")).model_dump_json(),))
    seen_attack = False
    for _ in range(6):  # each run returns at the next allied-visible interrupt
        store.submit(seats["allied"], Orders(), "run")
        _, _, s, _ = store.seat(seats["allied"])
        last_tick = [e for e in s.log if e.time == s.time]
        assert any(US in e.visible_to and e.kind in DEFAULT_INTERRUPTS for e in last_tick) or s.time >= s.end, \
            f"clock stopped at {s.time} with nothing the player can see"
        seen_attack |= any(e.kind == "attack" and US in e.visible_to for e in s.log)
    assert seen_attack, "the bot should strike during a run"
    with sqlite3.connect(db) as c:
        bot = c.execute("SELECT count(*) FROM actions WHERE kind = 'bot'").fetchone()[0]
    assert bot > 6, "the bot should re-plan mid-run, not only at submissions"


def _with_carrier_contact(s: GameState) -> GameState:
    from flattop.model import Contact

    tf16 = s.tf("TF16")
    s.contacts.append(Contact(id="J-C1", side=JP, target_id="TF16", reported_at=s.time, reported_pos=tf16.pos,
                              reported_course=0, reported_speed_kn=0, error_nm=5, description="1 carrier, 9 warships"))
    return s


def _kb_move(s: GameState):
    return next(m for m in bot_orders(view(s, JP)).moves if m.tf_id == "KB")


def test_bot_closes_on_a_carrier_out_of_range():
    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=400))
    m = _kb_move(s)
    tf16 = s.tf("TF16").pos
    assert m.speed_kn > 20
    assert distance_nm(m.waypoint, tf16) == pytest.approx(0.8 * 250, abs=5)  # stand off at 80% of D3A/B5N radius


def test_bot_holds_when_in_range_and_retires_when_decks_are_out():
    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=150))
    assert not [m for m in bot_orders(view(s, JP)).moves if m.tf_id == "KB"]
    for ship in s.tf("KB").ships:
        if ship.type == "CV":
            ship.damage = 2  # flight decks out
    m = _kb_move(s)
    kb, tf16 = s.tf("KB").pos, s.tf("TF16").pos
    assert distance_nm(m.waypoint, tf16) > distance_nm(kb, tf16) + 250, "should run away from the enemy carrier"


def test_snooper_warns_the_found_side_and_steers_bot_searches():
    from flattop.orders import SearchOrder

    s = staged(load_scenario("eastern_solomons"))
    us = {US: Orders(searches=[SearchOrder(source_id="TF16", ship="Enterprise", aircraft="SBD", count=8, bearing_from=320, bearing_to=40)])}
    snoops = []
    for seed in range(1, 6):  # the spot roll is random; across a few seeds it must happen
        s2 = s.model_copy(update={"seed": seed}, deep=True)
        r = step(s2, us, minutes=150, resolver=AUTO)
        snoops += [(r.state, e) for e in r.events if e.kind == "snooper"]
    assert snoops, "Kido Butai should spot at least one US scout"
    state, e = snoops[0]
    assert e.visible_to == [JP] and "from the south" in e.text
    assert e in view(state, JP).log and e not in view(state, US).log
    axis = float(e.refs["bearing"])
    jp = view(state, JP).model_copy(update={"contacts": []})  # no contacts of its own: the snooper is all it has
    searches = bot_orders(jp).searches
    assert searches
    for o in searches:
        mid = (o.bearing_from + ((o.bearing_to - o.bearing_from) % 360) / 2) % 360
        assert abs((mid - axis + 180) % 360 - 180) <= 1


# --- weather ------------------------------------------------------------------------------------

def _front(s: GameState, centre, radius_nm=60, **kw):
    from flattop.model import Front

    return Front(id="WX", name="Test front", pos=centre, at=s.time, radius_nm=radius_nm, **kw)


def test_threatened_bot_hides_under_nearby_cloud_within_strike_range():
    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=150))
    s.weather = [_front(s, destination(s.tf("KB").pos, 270, 100))]
    m = _kb_move(s)
    assert distance_nm(m.waypoint, s.weather[0].pos) < 1
    assert distance_nm(m.waypoint, s.tf("TF16").pos) <= 250 * 0.95, "must stay in strike range of the target"
    s.weather = [_front(s, destination(s.tf("KB").pos, 0, 150))]  # cloud out of range of the target: stay put
    assert not [m for m in bot_orders(view(s, JP)).moves if m.tf_id == "KB"]


def test_unthreatened_bot_ignores_cloud():
    s = staged(load_scenario("eastern_solomons"))
    s.tf("TAN").objective = None  # no landing to cover
    s.weather = [_front(s, destination(s.tf("KB").pos, 270, 100))]
    assert not [m for m in bot_orders(view(s, JP)).moves if m.tf_id == "KB"]


def test_hidden_bot_keeps_pace_with_a_drifting_front():
    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=150))
    s.weather = [_front(s, s.tf("KB").pos, drift_deg=90, drift_kn=10)]
    m = _kb_move(s)
    assert distance_nm(m.waypoint, destination(s.tf("KB").pos, 90, 30)) < 1 and m.speed_kn == pytest.approx(10, abs=0.2)


def test_crippled_bot_retires_into_cloud_on_the_way_out():
    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=150))
    for ship in s.tf("KB").ships:
        if ship.type == "CV":
            ship.damage = 2
    away = destination(s.tf("KB").pos, 0, 120)  # north: away from TF 16
    s.weather = [_front(s, away), _front(s, destination(s.tf("KB").pos, 180, 60))]  # the nearer one is toward the enemy
    s.weather[1].id = "WY"
    assert distance_nm(_kb_move(s).waypoint, away) < 1


def test_bot_does_not_strike_an_old_report_under_cloud_and_searches_it_again():
    from datetime import timedelta

    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=150))
    c = s.contacts[0]
    c.reported_at = s.time - timedelta(minutes=60)
    s.weather = [_front(s, c.reported_pos)]
    o = bot_orders(view(s, JP))
    assert not o.strikes
    assert any(abs(_mid(x) - 180) <= 1 for x in o.searches if x.source_id == "KB"), \
        "should search back toward the lost contact (due south)"
    s.weather = []
    assert bot_orders(view(s, JP)).strikes, "in clear weather the same report is struck"


def _mid(x) -> float:
    return (x.bearing_from + ((x.bearing_to - x.bearing_from) % 360) / 2) % 360


def test_bot_searches_toward_cloud_with_no_other_lead():
    s = staged(load_scenario("eastern_solomons"))
    kb = s.tf("KB").pos
    s.weather = [_front(s, destination(kb, 60, 150))]
    o = bot_orders(view(s, JP))
    x = next(x for x in o.searches if x.source_id == "KB")
    assert abs(_mid(x) - 60) <= 1.5


# --- landings ----------------------------------------------------------------------------------


def _landing(hours_there: float, carrier_nm: float | None = None) -> GameState:
    """Day. The transports have been at the beach for some hours. Allied carriers are reported `carrier_nm` away."""
    s = staged(load_scenario("eastern_solomons"))
    tan = s.tf("TAN")
    s.weather, s.airbases = [], [b for b in s.airbases if b.id == "SHO"]
    tan.pos = tan.objective
    for i, t in enumerate(("TF11", "TF16", "KB", "RYU")):
        s.tf(t).pos = destination(tan.pos, 90 if i < 2 else 0, 600)
    s = step(s, minutes=round(60 * hours_there), resolver=AUTO).state.model_copy(deep=True)
    if carrier_nm:
        s.tf("TF16").pos = destination(tan.pos, 90, carrier_nm)
        s = _contact(s, JP, "TF16", "1 carrier, 9 warships")
    return s


def test_a_landing_is_left_when_carriers_come_but_not_near_its_end():
    early, late = _landing(3, 150), _landing(8.5, 150)
    m = _move_of(early, JP, "TAN")
    assert m.speed_kn == 10 and distance_nm(m.waypoint, early.tf("TF16").pos) > 250
    assert _move_of(late, JP, "TAN") is None and _move_of(_landing(3), JP, "TAN") is None


def test_an_empty_landing_force_goes_home():
    s = _landing(10)
    assert all(x.loads == 8 for x in s.tf("TAN").ships if x.type == "AP")
    m = _move_of(s, JP, "TAN")
    assert distance_nm(m.waypoint, s.airbases[0].pos) < 1
    s.tf("TAN").pos = s.airbases[0].pos
    assert _move_of(s, JP, "TAN") is None


def test_carriers_cover_a_landing():
    s = _landing(1)
    kb, goal = s.tf("KB"), s.tf("TAN").objective
    kb.pos = destination(goal, 20, 380)
    m = _move_of(s, JP, "KB")
    assert distance_nm(m.waypoint, goal) == pytest.approx(200, abs=1) and distance_nm(m.waypoint, kb.pos) < 185
    kb.pos, kb.waypoint, kb.speed_kn = destination(goal, 20, 200), goal, 20
    m = _move_of(s, JP, "KB")
    assert m.waypoint is None and m.speed_kn == 0  # in place: it does not sail on to the beach
    kb.waypoint, kb.speed_kn = None, 0
    assert _move_of(s, JP, "KB") is None
    s.tf("TAN").pos = destination(goal, 0, 300)  # more than a day away at 10 knots
    s.tf("TAN").landing = None
    kb.pos = destination(goal, 20, 300)
    assert _move_of(s, JP, "KB") is None


def test_carriers_close_on_transports_when_no_carrier_is_known():
    s = _landing(1)
    tf16 = s.tf("TF16")
    tf16.pos = destination(s.tf("TAN").pos, 90, 350)
    s = _contact(s, US, "TAN", "5 warships, 3 transports")
    m = _move_of(s, US, "TF16")
    assert distance_nm(m.waypoint, s.tf("TAN").pos) == pytest.approx(160, abs=3)  # 0.8 of the strike radius
    s.contacts[0].description = "5 warships"
    assert _move_of(s, US, "TF16") is None


def test_no_cover_while_an_enemy_carrier_is_known():
    s = _landing(1)
    kb = s.tf("KB")
    kb.pos = destination(s.tf("TAN").objective, 20, 330)
    for c in kb.carriers:  # the whole strike is away
        c.deck.below = {k: n for k, n in c.deck.below.items() if k == "A6M"}
    s.tf("TF16").pos = destination(kb.pos, 200, 165)
    assert _move_of(s, JP, "KB") is not None
    assert _move_of(_contact(s, JP, "TF16", "1 carrier, 9 warships"), JP, "KB") is None


def _no_escorts(s: GameState) -> GameState:
    tan = s.tf("TAN")
    tan.ships = [x for x in tan.ships if x.type == "AP"]
    return s


def test_transports_with_no_escorts_still_land_and_go_home():
    s = _no_escorts(_landing(0))
    s.tf("TAN").pos = destination(s.tf("TAN").objective, 0, 60)
    assert distance_nm(_move_of(s, JP, "TAN").waypoint, s.tf("TAN").objective) < 1
    s = _no_escorts(_landing(10))
    assert distance_nm(_move_of(s, JP, "TAN").waypoint, s.airbases[0].pos) < 1


def test_no_cover_for_a_landing_that_is_given_up():
    s = _landing(1)
    s.tf("KB").pos = destination(s.tf("TAN").objective, 20, 380)
    for x in s.tf("TAN").ships[:-1]:
        x.damage = 1
    assert _move_of(s, JP, "KB") is None


def test_transports_at_the_beach_stop_there():
    s = _landing(0)
    tan = s.tf("TAN")
    tan.waypoint, tan.speed_kn = destination(tan.pos, 0, 60), 5
    m = _move_of(s, JP, "TAN")
    assert m.waypoint is None and m.speed_kn == 0


# --- the edge of the game area -------------------------------------------------------------------


def _edge(kb: Pos, tf16: Pos) -> GameState:
    """A clear night. Kido Butai is at `kb`, and has a fresh report of ships at `tf16`."""
    s = _night()
    s.tf("KB").pos, s.tf("TF16").pos = kb, tf16
    return _contact(s, JP, "TF16", "9 warships")


def test_retreat_turns_along_the_edge():
    kb = Pos(lat=-0.3, lon=160)
    s = _edge(kb, destination(kb, 170, 40))  # the enemy is south and a little east
    m = _move_of(s, JP, "KB")
    assert s.area.contains(m.waypoint) and m.speed_kn > 0
    assert m.waypoint.lon < 159 and m.waypoint.lat > -0.5  # west, along the north edge
    assert distance_nm(m.waypoint, s.tf("TF16").pos) > 80


def test_retreat_in_the_open_is_still_straight_away():
    kb = Pos(lat=-9, lon=160)
    m = _move_of(_edge(kb, destination(kb, 170, 40)), JP, "KB")
    assert distance_nm(m.waypoint, destination(kb, 350, 100)) < 2


def test_cornered_group_stops():
    kb = Pos(lat=-0.15, lon=169.85)
    m = _move_of(_edge(kb, destination(kb, 225, 40)), JP, "KB")  # each way along the edge passes the enemy
    assert m.waypoint is None and m.speed_kn == 0


# --- land ----------------------------------------------------------------------------------------


def test_runs_along_the_coast_when_land_is_behind():
    kb = nearest_water(Pos(lat=-9.95, lon=160))  # just south of Guadalcanal
    enemy = destination(kb, 170, 40)
    s = _edge(kb, enemy)
    assert not clear(kb, destination(kb, 350, 100))
    m = _move_of(s, JP, "KB")
    assert m.speed_kn > 0 and clear(kb, m.waypoint) and s.area.contains(m.waypoint)
    assert abs((bearing_deg(kb, m.waypoint) - 350 + 180) % 360 - 180) <= 90
    assert distance_nm(m.waypoint, enemy) > 80


def test_stops_only_with_no_way_out(monkeypatch):
    kb = nearest_water(Pos(lat=-9.95, lon=160))
    s = _edge(kb, destination(kb, 170, 40))
    monkeypatch.setattr("flattop.sea.reach", lambda a, b: a)
    m = _move_of(s, JP, "KB")
    assert m.waypoint is None and m.speed_kn == 0


def test_a_force_on_land_near_a_threat_gets_off_it():
    kb = Pos(lat=-9.6, lon=160.2)  # inland, from a game saved before ships went around land
    s = _edge(kb, destination(kb, 170, 40))
    assert is_land(kb)
    for _ in range(12):
        s = step(s, {JP: bot_orders(view(s, JP))}, minutes=10, resolver=AUTO).state
    assert not is_land(s.tf("KB").pos)


def test_a_short_run_with_land_behind_still_finds_a_way_out():
    from flattop.bot import _run_from

    offshore = Pos(lat=-10.2, lon=160)
    kb = destination(reach(offshore, destination(offshore, 350, 60)), 170, 3)  # 3 nm south of Guadalcanal
    enemy = destination(kb, 170, 250)
    s = _edge(kb, enemy)
    goal = destination(kb, 350, 9)
    assert not clear(kb, goal)
    m = _run_from(s.tf("KB"), enemy, goal, view(s, JP), 20)
    assert m.waypoint is not None and m.speed_kn == 20 and clear(kb, m.waypoint)


def test_transports_that_are_home_stay_there():
    """The base is on land, so they stop at the water nearest to it."""
    s = _no_escorts(_landing(10))
    tan, base = s.tf("TAN"), next(b for b in s.airbases if b.side is JP)
    base.pos = Pos(lat=-6.2, lon=155.3)  # inland on Bougainville
    tan.pos, tan.waypoint, tan.speed_kn, tan.route = nearest_water(base.pos), None, 0, []
    assert is_land(base.pos)
    assert _move_of(s, JP, "TAN") is None
    tan.waypoint, tan.speed_kn = Pos(lat=-5, lon=165), 10
    m = _move_of(s, JP, "TAN")
    assert m.waypoint is None and m.speed_kn == 0


def test_pursuit_stops_at_the_edge():
    s = _warships_only(_night(), 100)
    tan, tf16 = s.tf("TAN"), s.tf("TF16")
    tan.pos, tf16.pos = Pos(lat=-0.5, lon=160), Pos(lat=1, lon=160)
    s.contacts = []
    m = _move_of(_contact(s, JP, "TF16", "1 carrier, 9 warships"), JP, "TAN")
    assert m.waypoint.lat == pytest.approx(-0.1) and m.waypoint.lon == pytest.approx(160, abs=0.1)


def test_no_shelter_outside_the_area():
    s = staged(load_scenario("eastern_solomons"))
    s.tf("KB").pos = Pos(lat=-0.5, lon=160)
    s.tf("TF16").pos = destination(s.tf("KB").pos, 180, 200)
    s = _contact(s, JP, "TF16", "1 carrier, 9 warships")
    s.weather = [_front(s, Pos(lat=0.6, lon=160))]
    assert _move_of(s, JP, "KB") is None
    s.weather = [_front(s, Pos(lat=0.2, lon=160))]  # over the group, but its middle is outside
    assert _move_of(s, JP, "KB") is None
    s.weather = [_front(s, Pos(lat=-0.6, lon=160.5))]
    assert _move_of(s, JP, "KB") is not None


@pytest.mark.parametrize("seed", range(3))
def test_bot_forces_stay_inside(seed):
    s = load_scenario("eastern_solomons")
    s.seed = 1000 + seed
    while s.time < s.end:
        s = step(s, {side: bot_orders(view(s, side, with_forecast=False)) for side in Side}, minutes=30, resolver=AUTO).state
        assert all(s.area.contains(t.pos) for t in s.task_forces)


# --- bot v3: surface groups and night approach -------------------------------------------------


def _night(hours_after_dusk: int = 2) -> GameState:
    """Clear night on day one, every group stopped, TF 11 and RYU far away."""
    from flattop.engine import advance

    s = advance(load_scenario("eastern_solomons"), resolver=AUTO, stop_on=frozenset({"dusk"})).state
    s = step(s, minutes=60 * hours_after_dusk, resolver=AUTO).state.model_copy(deep=True)
    s.weather = []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    s.tf("TF11").pos = destination(s.tf("TF16").pos, 180, 500)
    s.tf("RYU").pos = destination(s.tf("TF16").pos, 0, 600)
    return s


def _contact(s: GameState, side, target: str, desc: str) -> GameState:
    from flattop.model import Contact

    t = s.tf(target)
    s.contacts.append(Contact(id=f"{side.value[0].upper()}-C9", side=side, target_id=target, reported_at=s.time,
                              reported_pos=t.pos, reported_course=0, reported_speed_kn=0, error_nm=2, description=desc))
    return s


def _move_of(s: GameState, side, tf_id: str):
    return next((m for m in bot_orders(view(s, side)).moves if m.tf_id == tf_id), None)


def _warships_only(s: GameState, dist_nm: float) -> GameState:
    tan = s.tf("TAN")
    tan.ships = [sh for sh in tan.ships if sh.type != "AP"]
    tan.pos = destination(s.tf("TF16").pos, 0, dist_nm)
    return _contact(s, JP, "TF16", "1 carrier, 9 warships")


def test_surface_group_intercepts_at_night_what_it_can_reach_before_dawn():
    s = _warships_only(_night(), 120)
    m = _move_of(s, JP, "TAN")
    assert m.speed_kn == 30 and distance_nm(m.waypoint, s.tf("TF16").pos) < 5
    far = _warships_only(_night(), 400)  # 400 nm at 30 kn is past dawn
    assert _move_of(far, JP, "TAN") is None


def test_transport_group_runs_for_its_objective_at_night():
    s = _night()
    tan = s.tf("TAN")
    assert tan.objective is not None
    m = _move_of(s, JP, "TAN")
    assert m.waypoint == tan.objective and m.speed_kn == 10


def test_transport_group_turns_away_from_carriers_by_day_and_resumes_when_clear():
    s = staged(load_scenario("eastern_solomons"))
    s.tf("TAN").pos = destination(s.tf("TF16").pos, 0, 150)
    assert _move_of(s, JP, "TAN").waypoint == s.tf("TAN").objective  # no contact: keep the mission
    s = _contact(s, JP, "TF16", "1 carrier, 9 warships")
    m = _move_of(s, JP, "TAN")
    assert distance_nm(m.waypoint, s.tf("TF16").pos) == pytest.approx(250 + 30, abs=3)


def test_crippled_surface_group_retires():
    s = _warships_only(_night(), 120)
    for sh in s.tf("TAN").ships[:3]:
        sh.damage = 1
    m = _move_of(s, JP, "TAN")
    tan, tf16 = s.tf("TAN").pos, s.tf("TF16").pos
    assert distance_nm(m.waypoint, tf16) > distance_nm(tan, tf16) + 250


def test_carrier_group_avoids_enemy_ships_at_night():
    s = _night()
    s.tf("KB").pos = destination(s.tf("TF16").pos, 0, 40)
    s = _contact(s, JP, "TF16", "1 carrier, 9 warships")
    m = _move_of(s, JP, "KB")
    kb, tf16 = s.tf("KB").pos, s.tf("TF16").pos
    assert distance_nm(m.waypoint, tf16) > distance_nm(kb, tf16) + 90


def test_surface_bot_is_blind_to_enemy_truth():
    s = _warships_only(_night(), 120)
    moved = s.model_copy(deep=True)
    moved.tf("TF11").pos = destination(moved.tf("TF11").pos, 90, 80)  # unseen
    assert bot_orders(view(s, JP)) == bot_orders(view(moved, JP))


# --- flight decks ---------------------------------------------------------------------------------


def turn(s: GameState, side: Side = JP) -> tuple[GameState, Orders]:
    """Give the bot's orders without passing time. Every one must be legal."""
    o = bot_orders(view(s, side))
    s = s.model_copy(deep=True)
    apply_orders(s, side, o, [])
    return s, o


def preps(s: GameState, tf: str = "KB") -> list:
    return [c.deck.strike for c in s.tf(tf).carriers if c.deck.strike]


def before_dawn() -> GameState:
    s = load_scenario("eastern_solomons")
    s.time, s.weather, s.searches = datetime(1942, 8, 24, 4, 0), [], []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    s.tf("KB").pos = destination(s.tf("TF16").pos, 0, 150)
    return s


def test_bot_arms_one_deckload_before_dawn_and_waits_below():
    s, _ = turn(before_dawn())
    (p,) = preps(s)
    assert p.when == "below" and p.contact_id is None and 24 <= sum(p.aircraft.values()) <= 36
    assert p.aircraft["A6M"] >= 4 and p.aircraft["D3A"] > 0 and p.aircraft["B5N"] > 0
    s, o = turn(s)
    assert len(preps(s)) == 1 and not o.strikes, "one is enough"


def test_bot_launches_the_armed_strike_on_a_fresh_carrier_report():
    s, _ = turn(before_dawn())
    armed = preps(s)[0]
    s.time = datetime(1942, 8, 24, 7, 0)
    cid = report(s, "TF16", side=JP, id_="J-C9")
    s, _ = turn(s)
    now = {p.id: p for p in preps(s)}
    assert now[armed.id].when == "launch" and now[armed.id].contact_id == cid
    assert len(now) == 2 and all(p.contact_id == cid for p in now.values()), "the other carrier arms for the same target"
    r = step(s, minutes=60, resolver=AUTO)
    assert next(e.refs["strike"] for e in r.events if e.kind == "strike_launched" and e.visible_to == [JP]) == armed.id


def test_bot_leaves_the_armed_strike_below_when_the_target_is_too_far():
    s, _ = turn(before_dawn())
    s.time = datetime(1942, 8, 24, 7, 0)
    report(s, "TF16", side=JP, id_="J-C9")
    s.contacts[-1].reported_pos = destination(s.tf("KB").pos, 180, 400)
    s, _ = turn(s)
    assert [p.when for p in preps(s)] == ["below"]


def test_bot_takes_a_strike_below_when_its_report_is_too_old():
    s, _ = turn(before_dawn())
    s.time = datetime(1942, 8, 24, 7, 0)
    report(s, "TF16", side=JP, id_="J-C9")
    s, _ = turn(s)
    s.time = datetime(1942, 8, 24, 11, 0)
    s, _ = turn(s)
    assert {p.when for p in preps(s)} == {"below"}


def test_bot_searches_with_floatplanes_first():
    s = before_dawn()
    s.time = datetime(1942, 8, 24, 7, 0)
    _, o = turn(s)
    assert [(x.aircraft, x.ship) for x in o.searches if x.source_id == "KB"] == [("E13A", None)]
    s.tf("KB").air = {}
    s, o = turn(s)
    kb = [x for x in o.searches if x.source_id == "KB"]
    assert len(kb) == 1 and kb[0].aircraft in ("B5N", "D3A") and kb[0].ship in ("Shokaku", "Zuikaku")
    _, o = turn(s)
    assert not [x for x in o.searches if x.source_id == "KB"], "scouts that wait for the deck count as a search"


def test_bot_sends_the_last_scout_when_a_base_has_only_one():
    s = before_dawn()
    s.time, s.contacts = datetime(1942, 8, 24, 7, 0), []
    base = next(b for b in s.airbases if "SBD" in b.air)
    base.air = {"SBD": 1}
    _, o = turn(s, US)
    assert [x.count for x in o.searches if x.source_id == base.id] == [1]


def test_bot_uses_landings_first_until_it_knows_of_a_carrier():
    s = before_dawn()
    s.time = datetime(1942, 8, 24, 7, 0)
    s, _ = turn(s)
    assert all(c.deck.landings_first for c in s.tf("KB").carriers)
    _, o = turn(s)
    assert not o.decks, "it does not repeat itself"
    report(s, "TF16", side=JP, id_="J-C9")
    s, _ = turn(s)
    assert not any(c.deck.landings_first for c in s.tf("KB").carriers)


def test_bot_lets_planes_land_when_it_is_warned():
    s = before_dawn()
    s.time = datetime(1942, 8, 24, 7, 0)
    report(s, "TF16", side=JP, id_="J-C9")
    s, _ = turn(s)
    s.tf("KB").carriers[0].deck.warned = ["J-K0"]
    s, _ = turn(s)
    assert [c.deck.landings_first for c in s.tf("KB").carriers] == [True, False]
    s.tf("KB").carriers[0].deck.warned = []
    s.tf("KB").carriers[0].deck.returning = [Returning(aircraft={"D3A": 9}, label="Strike J-K0", kind="strike")]
    s, _ = turn(s)
    assert s.tf("KB").carriers[0].deck.landings_first, "until they are down"
    s.tf("KB").carriers[0].deck.returning = []
    s, _ = turn(s)
    assert not s.tf("KB").carriers[0].deck.landings_first


@pytest.mark.parametrize("seed", range(6))
def test_bot_orders_are_always_legal(seed):
    s = load_scenario("eastern_solomons")
    s.seed = seed
    while s.time < s.end:
        orders = {side: bot_orders(view(s, side, with_forecast=False)) for side in Side}
        for side, o in orders.items():
            assert _keep_valid(s, side, o) == o
        s = step(s, orders, minutes=30, resolver=AUTO).state


def test_balance_counts_one_game():
    c = play(1000)
    assert c["strikes ordered"] >= c["strikes that attacked"] >= 0 and c["attacks on carrier groups"] >= c["caught a strike"]
    assert play(1000) == c


# --- wind --------------------------------------------------------------------------------------


def _in_wind(from_deg: float | None, nm: float) -> GameState:
    """Kido Butai with a fresh report of a stopped carrier `nm` to the south."""
    s = _with_carrier_contact(staged(load_scenario("eastern_solomons"), dist_nm=nm))
    kb = s.tf("KB")
    s.contacts[0].reported_pos = destination(kb.pos, 180, nm)
    kb.waypoint, kb.speed_kn, kb.route = None, 0, []
    s.wind = [] if from_deg is None else [WindShift(at=s.time, from_deg=from_deg)]
    return s


@pytest.mark.parametrize("from_deg,nm,strikes", [(None, 232, True), (0, 232, False), (None, 245, False), (180, 245, True)])
def test_the_bot_counts_the_run_into_the_wind(from_deg, nm, strikes):
    """It strikes to 95% of 250 nm, so to 237. A full launch takes the force some 17 nm into the wind."""
    o = bot_orders(view(_in_wind(from_deg, nm), JP))
    assert bool([k for k in o.strikes if k.source_id == "KB"]) is strikes


def test_the_bot_closes_when_the_wind_puts_a_target_out_of_reach():
    """In range now, but not after the launch: it must not wait there for ever."""
    m = _kb_move(_in_wind(0, 232))
    assert m.waypoint is not None and m.speed_kn > 20


@pytest.mark.parametrize("course,nm,strikes", [(0, 280, True), (0, 300, False), (180, 175, True), (180, 191, False)])
def test_the_bot_counts_how_far_the_target_goes_in_the_launch(course, nm, strikes):
    """A target that comes closer at 25 knots is in reach to 289 nm, not 272. One that opens the range: to 183, not 200.

    The crew of Kido Butai asks the same question, so what the bot orders can go."""
    from flattop.engine import strike_block

    s = _in_wind(270, nm)
    s.contacts[0].reported_course, s.contacts[0].reported_speed_kn = course, 25
    o = bot_orders(view(s, JP))
    sent = [k for k in o.strikes if k.source_id == "KB"]
    if sent:
        r = step(s, {JP: Orders(strikes=sent)}, minutes=0, resolver=AUTO).state
        assert strike_block(r, r.tf("KB"), r.tf("KB").carriers[0].deck.strike) is None
    assert bool(sent) is strikes
