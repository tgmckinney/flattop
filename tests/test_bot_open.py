"""The computer player in open play."""

import hashlib
import json
from datetime import timedelta
from pathlib import Path

import pytest
from test_engine import AUTO, JP, US

from flattop.balance import open_start
from flattop.bot import (
    _night_deckload,
    _open_station,
    _search_axis,
    bot_orders,
    likely_targets,
    waiting_point,
)
from flattop.bot_open import own_side, turn
from flattop.engine import step
from flattop.geo import Pos, bearing_deg, destination, distance_nm, in_sector
from flattop.model import GameState, Side
from flattop.openplay import Choice, build, load_phase
from flattop.scenario import load_scenario
from flattop.sea import is_land
from flattop.view import ContactView, view

AUGUST = load_phase("august_1942")
MAY = load_phase("may_1942")
OPEN_ORDERS = json.loads((Path(__file__).parent / "open_orders.json").read_text())


def game(attacker=JP, target="milne_bay", seed=4, extras=(), clear_sky=True, phase=AUGUST) -> GameState:
    s = build(phase, attacker, {x: Choice(extras=list(extras), objective=target if x is attacker else None) for x in (US, JP)}, seed)
    if clear_sky:
        s.weather = []
    return s


def alone(s: GameState, side) -> GameState:
    """Only one side is at sea and in the air."""
    s.task_forces = [t for t in s.task_forces if t.side is side]
    s.airbases = [b for b in s.airbases if b.side is side]
    return s


def run(s: GameState, side, hours: int):
    for _ in range(hours):
        s = step(s, {side: bot_orders(view(s, side))}, minutes=60, resolver=AUTO).state
        yield s


def transports(s, pos, course, hours=0.0, speed=10.0, text="4 warships, 3 transports"):
    return ContactView(id="A-C1", reported_at=s.time - timedelta(hours=hours), age_minutes=round(hours * 60), reported_pos=pos, estimated_pos=pos,
                       uncertainty_nm=5, reported_course=course, reported_speed_kn=speed, description=text)


def keys(v):
    return {t.key for t in likely_targets(v)}


def test_a_course_shared_by_two_targets_leaves_both_open():
    s = game()
    v = view(s, US)
    v.contacts = [transports(s, Pos(lat=-6.5, lon=152.6), 205)]
    assert keys(v) == {"milne_bay", "port_moresby"}


def test_a_course_down_the_slot_names_guadalcanal():
    s = game()
    v = view(s, US)
    v.contacts = [transports(s, Pos(lat=-7.0, lon=156.5), 125)]
    assert keys(v) == {"guadalcanal"}


def test_transports_at_the_beach_settle_it():
    s = game()
    v = view(s, US)
    v.contacts = [transports(s, Pos(lat=-9.7, lon=147.2), 100, speed=0)]
    assert keys(v) == {"port_moresby"}


def test_no_report_or_an_old_one_leaves_all_three():
    s = game()
    v = view(s, US)
    assert len(keys(v)) == 3
    v.contacts = [transports(s, Pos(lat=-7.0, lon=156.5), 125, hours=13)]
    assert len(keys(v)) == 3
    v.contacts = [transports(s, Pos(lat=-7.0, lon=156.5), 125, text="2 carriers, 4 warships")]
    assert len(keys(v)) == 3


def test_the_newest_report_counts():
    s = game()
    v = view(s, US)
    v.contacts = [transports(s, Pos(lat=-7.0, lon=156.5), 125, hours=5), transports(s, Pos(lat=-8.5, lon=152.0), 205, hours=1)]
    assert "guadalcanal" not in keys(v)


@pytest.mark.parametrize("attacker", [JP, US])
def test_defending_carriers_go_to_the_waiting_point_and_stop(attacker):
    side = attacker.enemy
    s = alone(game(attacker, AUGUST.targets[attacker][0].key), side)
    *_, s = run(s, side, 30)
    v = view(s, side)
    p = waiting_point(v, v.targets)
    assert min(distance_nm(p, t.pos) for t in v.targets) >= 150
    middle = sum(t.pos.lat for t in v.targets) / 3
    assert p.lat > middle if side is JP else p.lat < middle  # Japan comes from the north, the Allies from the south
    for t in (t for t in s.task_forces if t.carriers):
        assert distance_nm(t.pos, p) <= 40 and not (t.waypoint and t.speed_kn), t.id


def test_defending_searches_cover_all_three_targets_in_a_day():
    s = alone(game(), US)
    bases = {b.id: b.pos for b in s.airbases}
    seen = set()
    for h in range(6):
        s.time = s.time.replace(hour=7 + h)
        for q in bot_orders(view(s, US)).searches:
            if q.source_id in bases:
                seen |= {t.key for t in s.open.targets if in_sector(bearing_deg(bases[q.source_id], t.pos), q.bearing_from, q.bearing_to)}
    assert seen == {"guadalcanal", "milne_bay", "port_moresby"}


def test_defending_searches_take_turns_in_any_weather():
    s = alone(game(clear_sky=False), US)
    v = view(s, US)
    base = next(b for b in v.airbases if b.id == "NDE")  # not on a target
    axes = set()
    for h in range(3):
        v.time = v.time.replace(hour=7 + h)
        axes.add(round(_search_axis(base, v, 600), 3))
    assert axes == {round(bearing_deg(base.pos, t.pos), 3) for t in v.targets}


@pytest.mark.parametrize("attacker", [JP, US])
def test_attacking_carriers_keep_on_the_enemys_side_of_the_landing_force(attacker):
    v = view(game(attacker, AUGUST.targets[attacker][2].key), attacker)
    land = next(t for t in v.task_forces if t.objective)
    cv = next(t for t in v.task_forces if t.carriers)
    goal = _open_station(cv, v).waypoint
    assert distance_nm(goal, land.pos) == pytest.approx(150, abs=1)
    assert goal.lat < land.pos.lat if attacker is JP else goal.lat > land.pos.lat


def test_bought_ships_sail_ahead_of_the_landing_and_go_home_after():
    s = alone(game(target="port_moresby", extras=["battleships"]), JP)
    states = list(run(s, JP, 34))
    assert all(10 <= distance_nm(x.tf("BB").pos, x.tf("LANDJ").pos) <= 35 for x in states[27:])
    s = states[-1]
    for x in s.tf("LANDJ").ships:
        x.damage = 99
    *_, s = run(s, JP, 20)
    assert min(distance_nm(s.tf("BB").pos, b.pos) for b in s.airbases) <= 12
    assert not [m for m in bot_orders(view(s, JP)).moves if m.tf_id == "BB"]


def test_bought_ships_guard_the_beach_while_transports_unload():
    s = alone(game(target="milne_bay", extras=["chokai"]), JP)
    s = next(x for x in run(s, JP, 55) if any(b.loads == 2 for b in x.tf("LANDJ").ships))
    assert distance_nm(s.tf("CHO").pos, s.tf("LANDJ").objective) <= 25


def test_bought_ships_do_not_run_to_the_beach_without_the_landing_force():
    s = alone(game(target="port_moresby", extras=["battleships"]), JP)
    land, bb = s.tf("LANDJ"), s.tf("BB")
    bb.pos = land.objective  # the landing force was driven off, and is far away
    m = next(m for m in bot_orders(view(s, JP)).moves if m.tf_id == "BB")
    assert distance_nm(m.waypoint, land.pos) < distance_nm(bb.pos, land.pos) - 100


def test_bought_defenders_leave_the_carriers_for_the_likely_target():
    s = alone(game(US, "buna", extras=["battleships"]), JP)
    *_, s = run(s, JP, 24)
    bb = s.tf("BB")
    assert min(distance_nm(bb.pos, t.pos) for t in s.task_forces if t.carriers) <= 80  # they sail 20 miles between orders
    v = view(s, JP)
    v.contacts = [transports(s, Pos(lat=-9.5, lon=152.5), 290, hours=4)]
    goal = likely_targets(v)[0]
    m = next(m for m in bot_orders(v).moves if m.tf_id == "BB")
    assert goal.key == "buna" and distance_nm(m.waypoint, goal.pos) < 1 and 0 < m.speed_kn <= 30


@pytest.mark.parametrize("attacker", [JP, US])
def test_the_bot_never_reads_the_true_target(attacker):
    side, seen = attacker.enemy, set()
    for t in AUGUST.targets[attacker]:
        s = game(attacker, t.key, extras=["battleships", "wasp"])
        s.task_forces = [x for x in s.task_forces if x.side is side or x.objective]
        orders = []
        for x in s.task_forces:
            if x.objective:
                x.pos = Pos(lat=-20.5, lon=169.5) if attacker is US else Pos(lat=-0.5, lon=143.5)  # out of sight
        for _ in range(12):
            orders.append(bot_orders(view(s, side)).model_dump_json())
            s = step(s, {side: bot_orders(view(s, side))}, minutes=60, resolver=AUTO).state
        assert not [c for c in s.contacts if c.side is side]
        seen.add("".join(orders))
    assert len(seen) == 1


def mark(orders) -> str:
    """4 characters of a hash of the orders of both sides."""
    text = json.dumps([json.loads(orders[x].model_dump_json(), parse_float=lambda n: round(float(n), 4) + 0.0) for x in (US, JP)])
    return hashlib.sha256(text.encode()).hexdigest()[:4]


def test_eastern_solomons_orders_are_as_before():
    """The file has 4 characters of a hash for each step, made by the bot from before open play.

    A few steps can differ: the last digits of a sine depend on the computer, and can decide between two equal routes.
    """
    before = json.loads((Path(__file__).parent / "eastern_solomons_orders.json").read_text())
    for seed, marks in before.items():
        s = load_scenario("eastern_solomons")
        s.seed = int(seed)
        same = []
        for i in range(0, len(marks), 4):
            orders = {side: bot_orders(view(s, side, with_forecast=False)) for side in (US, JP)}
            same.append(mark(orders) == marks[i:i + 4])
            s = step(s, orders, minutes=0, resolver=AUTO).state
            s = step(s, minutes=s.tick_minutes, resolver=AUTO).state
        assert s.time == s.end and sum(same) / len(same) >= 0.97, f"seed {seed}: {same.count(False)} of {len(same)} steps differ"


def hourly_marks(key: str, attacker, target: str) -> list[str]:
    """A whole game with fresh orders each hour, with no wind: the record is older."""
    s, marks = open_start(attacker, target, 1000, key, wind=False), []
    while s.time < s.end:
        orders = {side: bot_orders(view(s, side, with_forecast=False)) for side in (US, JP)}
        marks.append(mark(orders))
        s = step(s, orders, minutes=60, resolver=AUTO).state
    return marks


@pytest.mark.parametrize("pair", OPEN_ORDERS)
def test_open_play_orders_are_as_recorded(pair):
    """A change to a phase file or to the bot changes the record on purpose. Any other change must not."""
    key, attacker, target = pair.split()
    got = hourly_marks(key, Side(attacker), target)
    want = [OPEN_ORDERS[pair][i:i + 4] for i in range(0, len(OPEN_ORDERS[pair]), 4)]
    assert len(got) == len(want) and sum(a == b for a, b in zip(got, want, strict=True)) >= 0.97 * len(want)


def test_an_old_report_does_not_hold_the_searches_of_a_defender():
    s = alone(game(), US)
    v = view(s, US)
    v.time = v.time.replace(hour=9)
    v.contacts = [transports(s, Pos(lat=-8.5, lon=152.0), 205, hours=5), transports(s, Pos(lat=-3.0, lon=161.0), 0, hours=6, text="2 carriers")]
    base = v.airbases[0]
    axes = set()
    for h in range(2):
        v.time = v.time.replace(hour=9 + h)
        axes.add(round(_search_axis(base, v, 600), 3))
    assert axes == {round(bearing_deg(base.pos, t.pos), 3) for t in v.targets if t.key != "guadalcanal"}
    v.contacts.append(transports(s, Pos(lat=-6.0, lon=157.0), 125, hours=1))
    assert _search_axis(base, v, 600) == pytest.approx(bearing_deg(base.pos, v.contacts[-1].estimated_pos))


def test_an_attacker_searches_beyond_its_objective():
    s = alone(game(US, "shortland"), US)
    v = view(s, US)
    v.time = v.time.replace(hour=9)
    v.contacts = [transports(s, Pos(lat=-3.0, lon=161.0), 0, hours=9, text="2 carriers")]
    goal = s.tf("LANDA").objective
    for u in (v.airbases[0], next(t for t in v.task_forces if t.carriers)):
        assert _search_axis(u, v, 600) == pytest.approx(bearing_deg(u.pos, goal))
    v.contacts[0].age_minutes = 60
    assert _search_axis(v.airbases[0], v, 600) == pytest.approx(bearing_deg(v.airbases[0].pos, Pos(lat=-3.0, lon=161.0)))


@pytest.mark.parametrize(("attacker", "force", "speed"), [(US, "LANDA", 15), (JP, "LANDJ", 10)])
def test_the_bot_keeps_a_landing_force_at_the_speed_of_its_transports(attacker, force, speed):
    s = game(attacker, "buna" if attacker is US else "milne_bay")
    s.tf(force).speed_kn = 5
    moves = [m for m in bot_orders(view(s, attacker)).moves if m.tf_id == force]
    assert [m.speed_kn for m in moves] == [speed]


def test_a_base_on_a_target_searches_the_side_that_the_enemy_comes_from():
    v = view(alone(game(target="tulagi", phase=MAY), US), US)
    tulagi = next(b for b in v.airbases if b.id == "TUL")
    v.targets = [t for t in v.targets if t.key == "tulagi"]  # its turn is at every hour
    axes = []
    for h in range(3):
        v.time = v.time.replace(hour=7 + h)
        axes.append(_search_axis(tulagi, v, 600))
    assert len({round(a) for a in axes}) == 3
    assert all(turn(a, own_side(v) + 180) <= 61 for a in axes)


def test_a_defender_searches_for_the_convoy_before_other_ships():
    v = view(alone(game(), US), US)
    v.time = v.time.replace(hour=9)
    base = v.airbases[0]
    near, convoy = destination(base.pos, 90, 200), Pos(lat=-7.0, lon=156.5)
    carriers = transports(v, near, 0, hours=1, text="2 carriers, 7 warships")
    v.contacts = [carriers, transports(v, convoy, 125, hours=1)]
    assert _search_axis(base, v, 600) == pytest.approx(bearing_deg(base.pos, convoy))


def test_a_defender_that_knows_only_carriers_searches_on():
    v = view(alone(game(), US), US)
    v.time, v.is_day = v.time.replace(hour=9), True
    far = transports(v, Pos(lat=-1.0, lon=168.0), 0, hours=0.5, text="2 carriers, 7 warships")
    v.contacts = [far]
    assert "NDE" in {q.source_id for q in bot_orders(v).searches}
    v.contacts = [far, transports(v, Pos(lat=-1.5, lon=144.0), 180, hours=0.5).model_copy(update={"id": "A-C2"})]
    assert not bot_orders(v).searches


@pytest.mark.parametrize("side", [US, JP])
def test_defending_carriers_go_for_the_convoy_and_attacking_ones_for_carriers(side):
    v = view(alone(game(JP), side), side)
    v.time = v.time.replace(hour=9)
    tf = next(t for t in v.task_forces if t.carriers)
    north, east = destination(tf.pos, 0, 330), destination(tf.pos, 90, 300)
    if side is JP:
        north = destination(tf.pos, 180, 330)
    v.contacts = [transports(v, east, 0, speed=0, text="2 carriers, 7 warships"), transports(v, north, 0, speed=0)]
    m = next(m for m in bot_orders(v).moves if m.tf_id == tf.id)
    assert turn(bearing_deg(tf.pos, m.waypoint), bearing_deg(tf.pos, north if side is US else east)) < 20


def test_the_night_deckload_holds_only_planes_that_reach_as_far_as_the_group_closes():
    def load(phase, target):
        s = game(target=target, phase=phase)
        tf = next(t for t in s.task_forces if t.side is US and t.carriers)
        return {k for x in _night_deckload(tf, s.aircraft_types).parts.values() for k in x}
    assert load(MAY, "tulagi") == {"F4F", "SBD"}  # a TBD reaches 150 nm, an SBD 200
    assert load(AUGUST, "milne_bay") == {"F4F", "SBD", "TBF"}


@pytest.mark.parametrize("phase, base", [(MAY, "TUL"), (MAY, "MOR"), (AUGUST, "HEN")])
def test_a_base_on_a_target_sweeps_all_three_directions_while_all_targets_are_possible(phase, base):
    v = view(alone(game(target="milne_bay", phase=phase), US), US)
    b = next(b for b in v.airbases if b.id == base)
    others = {round(bearing_deg(b.pos, t.pos)) for t in v.targets if distance_nm(b.pos, t.pos) > 60}
    v.contacts, v.log, axes = [], [], set()
    for h in range(24):
        v.time = v.time.replace(hour=h)
        axes.add(round(_search_axis(b, v, 600)))
    assert {round(own_side(v) + 180 + d) % 360 for d in (-60, 0, 60)} <= axes
    assert others <= axes


def test_a_known_carrier_does_not_draw_the_searches_of_a_defender_from_the_convoy():
    v = view(alone(game(target="tulagi", phase=MAY), US), US)
    v.time, v.is_day, v.contacts = v.time.replace(hour=9), True, []
    units = [*v.task_forces, *v.airbases]
    before = [_search_axis(u, v, 600) for u in units]
    v.contacts = [transports(v, Pos(lat=-6.0, lon=166.0), 180, hours=0.5, text="2 carriers, 7 warships")]
    assert [_search_axis(u, v, 600) for u in units] == before


# --- the attacker holds the beach ------------------------------------------------------------------------------------

REINFORCE = AUGUST.model_copy(update={"targets": {**AUGUST.targets, US: [*AUGUST.targets[US], AUGUST.targets[JP][0]]}})


def own_beach_view():
    """The Allies bring troops to Guadalcanal, which they hold. They know nothing of the enemy."""
    v = view(alone(game(US, "guadalcanal", phase=REINFORCE), US), US)
    v.contacts, v.log = [], []
    return v


def axes_of_a_day(v, unit) -> set[int]:
    out = set()
    for h in range(24):
        v.time = v.time.replace(hour=h)
        out.add(round(_search_axis(unit, v, 600)) % 360)
    return out


def test_an_attackers_base_on_its_own_beach_sweeps_the_enemy_side():
    v = own_beach_view()
    hen, ndeni = (next(b for b in v.airbases if b.id == k) for k in ("HEN", "NDE"))
    goal = next(t.objective for t in v.task_forces if t.id == "LANDA")
    assert axes_of_a_day(v, hen) == {round(own_side(v) + 180 + d) % 360 for d in (-60, 0, 60)}
    assert axes_of_a_day(v, ndeni) == {round(bearing_deg(ndeni.pos, goal)) % 360}
    v.contacts = [transports(v, Pos(lat=-9.4, lon=165.0), 0, hours=0.5, text="2 carriers, 7 warships")]
    assert axes_of_a_day(v, hen) == {round(bearing_deg(hen.pos, v.contacts[0].estimated_pos))}  # a fresh report comes first


def test_a_carrier_group_near_the_beach_searches_as_before():
    v = own_beach_view()
    goal = next(t.objective for t in v.task_forces if t.id == "LANDA")
    tf = next(t for t in v.task_forces if t.carriers)
    tf.pos = destination(goal, 180, 40)
    assert axes_of_a_day(v, tf) == {round(bearing_deg(tf.pos, goal)) % 360}


def test_empty_transports_stay_at_their_own_beach():
    s = alone(game(US, "guadalcanal", phase=REINFORCE), US)
    s.task_forces = [s.tf("LANDA")]
    land = s.task_forces[0]
    goal = land.objective
    land.pos, land.waypoint, land.route = goal, None, []
    for x in land.ships:
        x.loads = 8 if x.type == "AP" else 0
    *_, s = run(s, US, 12)
    land = s.tf("LANDA")
    assert not is_land(land.pos) and distance_nm(land.pos, goal) <= 15 and not (land.waypoint and land.speed_kn)


def test_the_sweep_turns_with_the_searches_of_a_day_and_with_the_days():
    """Dive bombers go out about every 3 hours, flying boats at dawn and dusk."""
    v = own_beach_view()
    hen = next(b for b in v.airbases if b.id == "HEN")

    def axis(day, hour):
        v.time = v.time.replace(day=day, hour=hour)
        return _search_axis(hen, v, 600)
    assert len({axis(23, h) for h in (6, 9, 12)}) == len({axis(d, 6) for d in (23, 24, 25)}) == 3
    for dawn, dusk in ((6, 17), (6, 18)):
        assert axis(23, dawn) != axis(23, dusk)
        assert len({axis(d, h) for d in (23, 24) for h in (dawn, dusk)}) == 3


def test_the_sweep_goes_on_when_the_transports_are_empty():
    v = own_beach_view()
    hen = next(b for b in v.airbases if b.id == "HEN")
    before = axes_of_a_day(v, hen)
    for x in next(t for t in v.task_forces if t.id == "LANDA").ships:
        x.loads = 8 if x.type == "AP" else 0
    assert axes_of_a_day(v, hen) == before


def test_japan_waits_in_water_when_only_ndeni_is_likely():
    """No Japanese base is near Ndeni."""
    v = view(alone(game(US, "ndeni", phase=load_phase("october_1942")), JP), JP)
    p = waiting_point(v, [t for t in v.targets if t.key == "ndeni"])
    assert v.area.contains(p) and not is_land(p) and bot_orders(v).moves
