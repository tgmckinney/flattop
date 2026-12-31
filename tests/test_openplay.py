import hashlib
import json
import time
from datetime import datetime
from importlib.resources import files
from pathlib import Path

import pytest

from flattop.balance import open_pairs, open_start, play
from flattop.geo import distance_nm
from flattop.model import Side
from flattop.openplay import (
    Choice,
    PhaseInfo,
    build,
    check_attacker,
    check_choice,
    draw_choice,
    list_phases,
    load_phase,
    offer,
)
from flattop.places import places
from flattop.report import battle_report
from flattop.score import LOAD_POINTS, score
from flattop.sea import is_land, length_nm, route
from flattop.ships import ship_classes
from flattop.view import view

US, JP = Side.ALLIED, Side.JAPAN
AUGUST = load_phase("august_1942")
PAIRS = [(side, t.key) for side in Side for t in AUGUST.targets[side]]
ONE_SIDED = AUGUST.model_copy(update={k: {JP: getattr(AUGUST, k)[JP]} for k in ("targets", "landing", "points", "head_start")})
ALL = [e.key for side in Side for e in AUGUST.extras[side]]


PHASES = {k: load_phase(k) for k in list_phases()}
EVERY = [(k, a, t.key) for k, p in PHASES.items() for a in p.attackers for t in p.targets[a]]
each_phase = pytest.mark.parametrize("phase", PHASES.values(), ids=PHASES)


def every_extra(phase):
    return [e.key for side in Side for e in phase.extras[side]]


def game(attacker, target, seed, extras=(), phase=AUGUST):
    """Each side gets the extras of the list that are its own: `build` leaves out a key that it does not know."""
    return build(phase, attacker, {
        side: Choice(extras=list(extras), objective=target if side is attacker else None) for side in Side}, seed)


def rounded(x):
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [rounded(v) for v in x]
    return round(x, 6) if isinstance(x, float) else x


def digest(s) -> str:
    """Rounded, because the last digits of a sine differ between computers. A new field in the model changes it.

    The record is older than the wind."""
    return hashlib.sha256(json.dumps(rounded(s.model_dump(mode="json", exclude={"wind": True, "usual_wind": True, "task_forces": {"__all__": {"upwind"}}})), sort_keys=True).encode()).hexdigest()


def test_august_builds_the_same_starts():
    """A change to the phase file changes the record on purpose. Any other change must not."""
    calm = AUGUST.model_copy(update={"usual_wind": None})  # clouds drift with the wind
    want = json.loads((Path(__file__).parent / "august_starts.json").read_text())
    assert {f"{a} {t} {n}": digest(game(a, t, n, ALL, calm)) for a, t in PAIRS for n in (1, 2, 3)} == want


def test_phases_and_pairs():
    assert list_phases() == {"august_1942": PhaseInfo(name="August 1942", attackers=[US, JP]),
                             "may_1942": PhaseInfo(name="May 1942 (Coral Sea)", attackers=[JP]),
                             "october_1942": PhaseInfo(name="October 1942 (Santa Cruz)", attackers=[US, JP])}
    assert PAIRS == [(US, "rekata"), (US, "shortland"), (US, "buna"), (JP, "guadalcanal"), (JP, "milne_bay"), (JP, "port_moresby")]
    with pytest.raises(ValueError, match="june_1950"):
        load_phase("june_1950")
    with pytest.raises(ValueError):
        load_phase("../scenarios/eastern_solomons")


def test_a_phase_says_who_can_attack():
    assert AUGUST.attackers == [US, JP] and ONE_SIDED.attackers == [JP]
    check_attacker(ONE_SIDED, JP)
    for call in (lambda: check_attacker(ONE_SIDED, US), lambda: offer(ONE_SIDED, US, JP),
                 lambda: draw_choice(ONE_SIDED, US, US, 1), lambda: check_choice(ONE_SIDED, US, US, Choice()),
                 lambda: build(ONE_SIDED, US, {side: Choice() for side in Side}, 1)):
        with pytest.raises(ValueError, match="allied cannot attack in August 1942"):
            call()


def test_may_is_as_designed():
    may = PHASES["may_1942"]
    assert (may.time, may.end) == (datetime(1942, 5, 2, 4), datetime(1942, 5, 5, 23, 50))
    assert (may.area.west, may.area.east, may.area.south, may.area.north) == (143, 170, -23, 0)
    assert may.attackers == [JP] and [t.key for t in may.targets[JP]] == ["tulagi", "milne_bay", "port_moresby"]
    fixed = {s.name for t in [*may.forces, *may.landing.values()] for s in t.ships}
    assert {"Yorktown", "Lexington", "Shokaku", "Zuikaku", "Shoho", "Chicago", "Yubari"} <= fixed
    bought = {s.name for e in may.extras[US] + may.extras[JP]
              for ships in [*e.ships.values(), e.force.ships if e.force else []] for s in ships}
    assert not {"Enterprise", "Hornet", "Kaga"} & (fixed | bought) and not fixed & bought
    assert sum(s.type == "AP" for s in may.landing[JP].ships) == 3


def test_october_is_as_designed():
    p = PHASES["october_1942"]
    assert (p.time, p.end) == (datetime(1942, 10, 23, 4), datetime(1942, 10, 26, 23, 50))
    assert (p.area.west, p.area.east, p.area.south, p.area.north) == (143, 170, -21, 0)
    assert p.attackers == [US, JP]
    assert [t.key for t in p.targets[US]] == ["guadalcanal", "ndeni", "shortland"]
    assert [t.key for t in p.targets[JP]] == ["guadalcanal", "ndeni", "milne_bay"]
    fixed = [s.name for t in [*p.forces, *p.landing.values()] for s in t.ships]
    bought = [s.name for e in p.extras[US] + p.extras[JP]
              for ships in [*e.ships.values(), e.force.ships if e.force else []] for s in ships]
    names = fixed + bought
    assert len(names) == len(set(names)) and not {"Hiyo", "Wasp", "Saratoga"} & set(names)
    assert {"South Dakota", "Hiei", "Kirishima", "McCawley", "Zeilin"} <= set(fixed)
    assert {s.name: s.deck.below for t in p.forces for s in t.ships if s.deck} == {
        "Enterprise": {"F4F": 31, "SBD": 34, "TBF": 10}, "Hornet": {"F4F": 37, "SBD": 30, "TBF": 17},
        "Shokaku": {"A6M": 20, "D3A": 21, "B5N": 24}, "Zuikaku": {"A6M": 20, "D3A": 23, "B5N": 20},
        "Zuiho": {"A6M": 20, "B5N": 9}, "Junyo": {"A6M": 22, "D3A": 19, "B5N": 4}}
    assert all(sum(s.type == "AP" for s in x.ships) == 3 for x in p.landing.values())
    for attacker in Side:
        for side in Side:
            assert p.points[attacker][side] >= min(e.points for e in p.extras[side] if e.force)


@each_phase
def test_every_aircraft_ship_class_and_place_of_an_extra_is_known(phase):
    extras = phase.extras[US] + phase.extras[JP]
    groups = [*phase.forces, *phase.landing.values(), *(e.force for e in extras if e.force)]
    ships = [s for t in groups for s in t.ships] + [s for e in extras for x in e.ships.values() for s in x]
    planes = [b.air for b in phase.bases] + [t.air for t in groups] + [a for e in extras for a in e.air.values()]
    planes += [s.deck.below for s in ships if s.deck]
    assert {k for air in planes for k in air} == phase.aircraft_types.keys()
    assert all(ship_classes()[s.cls].type == s.type for s in ships)
    side_of = {u.id: u.side for u in [*phase.bases, *groups]}
    for side in Side:
        for e in phase.extras[side]:
            assert e.force or e.ships or e.air, e.key
            assert all(side_of[k] is side for k in [*e.ships, *e.air]), e.key
            assert e.force is None or e.force.side is side


@each_phase
def test_the_extras_give_a_real_choice(phase):
    for attacker in phase.attackers:
        for side in Side:
            assert sum(e.points for e in offer(phase, attacker, side).extras) >= 1.4 * phase.points[attacker][side]


@pytest.mark.parametrize(("key", "attacker", "target"), EVERY)
def test_every_start_is_fair_and_at_sea(key, attacker, target):
    phase = PHASES[key]
    for seed in range(40):
        s = game(attacker, target, seed, extras=every_extra(phase), phase=phase)  # `build` itself does not check points
        assert all(s.area.contains(t.pos) and not is_land(t.pos) for t in s.task_forces)
        cv = {side: [t.pos for t in s.task_forces if t.side is side and t.carriers] for side in Side}
        assert (len(cv[US]), len(cv[JP])) == {"august_1942": (3, 2), "may_1942": (2, 2), "october_1942": (2, 2)}[key]
        assert min(distance_nm(a, b) for a in cv[US] for b in cv[JP]) >= 350
        land = s.tf("LANDJ" if attacker is JP else "LANDA")
        hours = length_nm(land.pos, route(land.pos, land.objective, s.area)) / land.speed_kn
        assert 25 <= hours <= 76 and land.speed_kn == (10 if attacker is JP else 15) and land.route
        assert all(t.waypoint is None and t.objective is None for t in s.task_forces if t is not land)
        assert s.keep_score and s.weather and s.start_air[US]


def test_the_defender_sees_the_same_start_for_every_target():
    for key, phase in PHASES.items():
        for attacker in phase.attackers:
            views = {view(game(attacker, t, 7, phase=phase), attacker.enemy).model_dump_json()
                     for k, a, t in EVERY if (k, a) == (key, attacker)}
            assert len(views) == 1


def test_views_hold_the_target_list_only():
    s = game(JP, "milne_bay", 3, extras=["wasp", "g4m"])
    v = view(s, US)
    assert [t.name for t in v.targets] == ["Guadalcanal", "Milne Bay", "Port Moresby"] and v.attacker is JP
    assert all(t.objective is None for t in v.task_forces)
    assert not {"open", "seed", "extras", "objective"} & set(v.model_dump())


def test_same_seed_same_game_and_other_seed_other_start():
    a, b, c = (game(JP, "milne_bay", n) for n in (1, 1, 2))
    assert a.model_dump() == b.model_dump()
    assert a.tf("LANDJ").pos != c.tf("LANDJ").pos and a.weather != c.weather and a.seed != c.seed


def test_extras_change_nothing_else():
    a, b = game(JP, "milne_bay", 5), game(JP, "milne_bay", 5, extras=ALL)
    assert a.weather == b.weather and a.seed == b.seed
    assert all(b.tf(t.id).pos == t.pos for t in a.task_forces)


def test_extras_reach_the_map():
    a, b = game(JP, "milne_bay", 5), game(JP, "milne_bay", 5, extras=["wasp", "destroyers", "sbd"])
    assert {t.id for t in b.task_forces} - {t.id for t in a.task_forces} == {"TF18"}
    assert [s.name for s in b.tf("TF11").ships][len(a.tf("TF11").ships):] == ["Aaron Ward", "Buchanan", "Selfridge"]
    assert (a.unit("HEN").air["SBD"], b.unit("HEN").air["SBD"]) == (12, 24)
    assert AUGUST == load_phase("august_1942") and AUGUST.bases[0].air["SBD"] == 12  # the phase itself does not change
    assert b.start_air[US]["SBD"] - a.start_air[US]["SBD"] == 12 + 26


@each_phase
def test_every_extra_on_offer_changes_the_start(phase):
    """Destroyers cannot join a landing force that is not in the game."""
    for attacker in phase.attackers:
        goal = phase.targets[attacker][0].key
        plain = {side: Choice(objective=goal if side is attacker else None) for side in Side}

        def forces(extras, side, attacker=attacker, plain=plain):
            s = build(phase, attacker, {**plain, side: plain[side].model_copy(update={"extras": extras})}, 1)
            return sum(len(t.ships) for t in s.task_forces), [b.air for b in s.airbases]
        for side in Side:
            for e in offer(phase, attacker, side).extras:
                assert forces([e.key], side) != forces([], side), (attacker, e.key)


def test_an_extra_for_an_absent_landing_force_is_refused():
    p = PHASES["october_1942"]
    assert "destroyers" in {e.key for e in offer(p, JP, JP).extras}
    with pytest.raises(ValueError, match="no extra 'destroyers'"):
        check_choice(p, US, JP, Choice(extras=["destroyers"]))


@pytest.mark.parametrize(("side", "choice", "why"), [
    (US, Choice(extras=["wasp", "pby"]), "14 points"), (US, Choice(extras=["pby", "pby"]), "one time"),
    (US, Choice(extras=["g4m"]), "g4m"), (US, Choice(objective="buna"), "attacker"),
    (JP, Choice(), "objective"), (JP, Choice(objective="buna"), "buna")])
def test_a_bad_choice_is_refused(side, choice, why):
    with pytest.raises(ValueError, match=why):
        check_choice(AUGUST, JP, side, choice)


@pytest.mark.parametrize(("key", "attacker"), dict.fromkeys((k, a) for k, a, _ in EVERY))
def test_the_bots_choice_is_legal_and_spends_what_it_can(key, attacker):
    phase = PHASES[key]
    for side in Side:
        price = {e.key: e.points for e in offer(phase, attacker, side).extras}
        drawn = [draw_choice(phase, attacker, side, seed) for seed in range(200)]
        for c in drawn:
            check_choice(phase, attacker, side, c)
            left = phase.points[attacker][side] - sum(price[k] for k in c.extras)
            assert all(price[k] > left for k in price.keys() - set(c.extras))
        assert {k for c in drawn for k in c.extras} == price.keys()
        goals = [c.objective for c in drawn]
        if side is attacker:
            assert all(goals.count(t.key) >= 40 for t in phase.targets[attacker])
        else:
            assert set(goals) == {None}


def test_objectives_are_water_near_their_place():
    at = {p.id: p.pos for p in places()}
    for phase in PHASES.values():
        for t in [t for x in phase.targets.values() for t in x]:
            place = at["lunga" if t.key == "guadalcanal" else t.key]  # the middle of the island is no landing place
            assert not is_land(t.pos) and distance_nm(t.pos, place) <= 15, t.key


@each_phase
def test_every_base_is_in_the_place_list(phase):
    for b in phase.bases:
        assert min(distance_nm(b.pos, p.pos) for p in places()) <= 10, b.name


def test_build_is_quick():
    t = time.perf_counter()
    game(US, "buna", 991)
    assert time.perf_counter() - t < 2


def test_the_offer_tells_a_player_only_their_own_side():
    o = offer(AUGUST, JP, US)
    assert o.points == AUGUST.points[JP][US] and [t.key for t in o.targets] == ["guadalcanal", "milne_bay", "port_moresby"]
    assert {e.key for e in o.extras} == {"wasp", "destroyers", "sbd", "f4f", "b17", "pby"}
    text = o.model_dump_json()
    assert "Saratoga" in text and "19 F4F Wildcat" in text and "Shokaku" not in text and "Jintsu" not in text
    assert "Australia" not in text and "Australia" in offer(AUGUST, US, US).model_dump_json()


def test_the_report_names_the_target_and_the_extras():
    s = game(JP, "milne_bay", 3, extras=["wasp", "g4m"])
    r = battle_report(s, s.start_air).open
    assert r.objective == "Milne Bay" and r.attacker is JP
    assert len(r.extras[US]) == len(r.extras[JP]) == 1 and "Wasp" in r.extras[US][0]


@pytest.mark.parametrize(("key", "attacker", "target"), EVERY)
def test_one_open_game_for_each_pair_runs_to_the_end(key, attacker, target):
    phase = PHASES[key]
    start = open_start(attacker, target, 1000, key)
    assert start.open.objective == next(t.name for t in phase.targets[attacker] if t.key == target)
    c = play(1000, start)
    assert c["steps on land"] == 0
    assert sum(c[f"won: {w}"] for w in ("allied", "japan", "nobody")) == 1
    assert c["minutes"] == (phase.end - phase.time).total_seconds() / 60


def test_the_balance_tool_covers_every_phase_or_the_one_asked_for():
    assert open_pairs() == EVERY and len(EVERY) == 15
    assert open_pairs("may_1942") == [("may_1942", JP, t) for t in ("tulagi", "milne_bay", "port_moresby")]
    assert open_start(JP, "tulagi", 1000, "may_1942").open.objective == "Tulagi"


def test_a_landing_scores_the_value_of_its_own_target():
    s = game(JP, "milne_bay", 3).model_copy(deep=True)  # its targets are those of the shared phase
    for t, n in zip(s.open.targets, (5, 4, 2)):
        t.load_points = n
    boats = [x for x in s.tf("LANDJ").ships if x.type == "AP"]
    boats[0].loads = 8
    assert score(s, s.start_air).sides[JP].landing == 8 * 4
    s.open = None  # a scenario: the value of the Flat Top game
    assert score(s, s.start_air).sides[JP].landing == 8 * LOAD_POINTS


def test_both_sides_see_the_landing_value_of_every_target():
    for attacker in Side:
        values = {t.key: t.load_points for t in AUGUST.targets[attacker]}
        assert all(1 <= n <= 9 for n in values.values())
        s = game(attacker, AUGUST.targets[attacker][0].key, 1)
        for side in Side:
            assert {t.key: t.load_points for t in view(s, side).targets} == values
            assert {t.key: t.load_points for t in offer(AUGUST, attacker, side).targets} == values


def test_the_guide_gives_the_values_of_the_phase_files():
    text = files("flattop.web").joinpath("guide.html").read_text(encoding="utf-8")
    for phase in PHASES.values():
        month = phase.name.split(" (")[0]
        for attacker, who in ((JP, "Japan"), (US, "Allies")):
            if attacker in phase.attackers:
                values = ", ".join(f"{t.name} {t.load_points}" for t in phase.targets[attacker])
                assert f"<td>{month}</td><td>{who}</td><td>{values}</td><td>{phase.head_start[attacker][attacker.enemy]}</td>" in text
