"""Flight decks: air groups, crew work, danger and the engine rules that use them."""

import json
import random
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from flattop import deck, engine
from flattop.engine import advance, resolve_pending, step, two_player_interrupts
from flattop.geo import destination, distance_nm
from flattop.model import (
    Contact,
    EngagementResult,
    Front,
    GameState,
    HitReport,
    Landed,
    Patrol,
    Returning,
    SearchMission,
    Ship,
    Side,
    StrikeMission,
    StrikePrep,
    add_planes,
    take_planes,
)
from flattop.orders import DeckOrder, OrderError, Orders, StrikeOrder
from flattop.resolve import AutoResolver, TabletopResolver
from flattop.scenario import aircraft_of, load_scenario
from flattop.sheet import engagement_sheet

AUTO = AutoResolver()
US, JP = Side.ALLIED, Side.JAPAN
OLD_SAVE = Path(__file__).parent / "data" / "save_before_decks.json"
US_TOTAL = {"F4F": 71, "SBD": 80, "TBF": 28, "SOC": 9, "PBY": 15, "B17": 10}
JP_TOTAL = {"A6M": 90, "D3A": 54, "B5N": 45, "E13A": 7, "G4M": 24, "H6K": 6}


@pytest.fixture
def s0() -> GameState:
    return load_scenario("eastern_solomons")


def old_save() -> dict:
    return json.loads(OLD_SAVE.read_text(encoding="utf-8"))


def ship(s: GameState, name: str) -> Ship:
    return next(sh for t in s.task_forces for sh in t.ships if sh.name == name)


# --- air groups --------------------------------------------------------------------------------


def test_eastern_solomons_air_groups(s0):
    assert ship(s0, "Shokaku").deck.below == {"A6M": 26, "D3A": 27, "B5N": 18}
    assert ship(s0, "Zuikaku").deck.below == {"A6M": 25, "D3A": 27, "B5N": 18}
    assert ship(s0, "Enterprise").deck.below == {"F4F": 29, "SBD": 36, "TBF": 15}
    assert s0.tf("TF16").air == {"SOC": 5}
    assert ship(s0, "Portland").deck is None


def test_totals_did_not_change(s0):
    assert aircraft_of(s0, US) == US_TOTAL and aircraft_of(s0, JP) == JP_TOTAL


def test_old_save_shares_planes_by_hangar():
    s = GameState.model_validate(old_save())
    assert aircraft_of(s, US) == US_TOTAL and aircraft_of(s, JP) == JP_TOTAL
    kb = s.tf("KB")
    assert [sum(c.deck.below.values()) for c in kb.carriers] == [51, 49] and kb.air == {"E13A": 4}
    assert sum(n for c in kb.carriers for p in c.deck.patrols for n in p.aircraft.values()) == 17
    k9 = next(k for k in s.strikes if k.id == "J-K9")
    assert {k: sum(p.get(k, 0) for p in k9.parts.values()) for k in k9.aircraft} == k9.aircraft and len(k9.parts) == 2
    assert GameState.model_validate_json(s.model_dump_json()) == s, "converting twice changes nothing"


def test_old_save_with_no_carrier_afloat_loses_no_floatplanes():
    d = old_save()
    d["strikes"], d["pending"] = [], []
    for t in d["task_forces"]:
        if t["id"] == "KB":
            t["air"], t["cap"] = {"E13A": 4}, 0
            for sh in t["ships"]:
                if sh["type"] == "CV":
                    sh["damage"] = 6
    s = GameState.model_validate(d)
    assert s.tf("KB").air == {"E13A": 4} and s.tf("KB").carriers == []


def strike_on(s: GameState, tf_id: str, aircraft: dict[str, int]) -> GameState:
    """An enemy strike that arrives now and waits for a tabletop result."""
    s = s.model_copy(deep=True)
    s.weather = []
    tf = s.tf(tf_id)
    src = "TF16" if tf.side is JP else "KB"
    carrier = s.tf(src).carriers[0]
    s.strikes.append(StrikeMission(id="X-K1", side=tf.side.enemy, source_id=src, contact_id="X-C1", aircraft=aircraft,
                                   parts={carrier.name: dict(aircraft)}, aim=tf.pos, launched_at=s.time, arrive_at=s.time))
    return step(s, minutes=10, resolver=TabletopResolver()).state


def test_planes_go_down_with_their_own_carrier(s0):
    s = strike_on(s0, "KB", {"SBD": 20})
    s = resolve_pending(s, s.pending[0].id, EngagementResult(hits=[HitReport(ship="Shokaku", cause="bomb", points=6)])).state
    assert ship(s, "Shokaku").sunk and ship(s, "Shokaku").deck.aboard == {}
    assert sum(ship(s, "Zuikaku").deck.aboard.values()) == 70
    assert sum(s.tf("KB").aboard.values()) == 74  # her sister's planes and 4 floatplanes


def test_strike_losses_come_off_the_larger_part(s0):
    s = strike_on(s0, "TF16", {"D3A": 15})
    s.strikes[0].parts = {"Shokaku": {"D3A": 9}, "Zuikaku": {"D3A": 6}}
    s = resolve_pending(s, s.pending[0].id, EngagementResult(attacker_losses={"D3A": 4})).state
    assert s.strikes[0].parts == {"Shokaku": {"D3A": 5}, "Zuikaku": {"D3A": 6}}
    assert s.strikes[0].aircraft == {"D3A": 11}


def test_a_strike_that_loses_every_plane_does_not_fly_home(s0):
    s = strike_on(s0, "TF16", {"D3A": 9, "B5N": 6})
    r = resolve_pending(s, s.pending[0].id, EngagementResult(attacker_losses={"D3A": 9, "B5N": 6}))
    assert r.state.strikes == [] and not r.state.pending
    assert any("15 of ours lost" in e.text for e in r.events)
    some = resolve_pending(s, s.pending[0].id, EngagementResult(attacker_losses={"D3A": 9, "B5N": 5})).state
    assert [k.phase for k in some.strikes] == ["inbound"]


# --- crew work ---------------------------------------------------------------------------------


NOON = datetime(1942, 8, 24, 12, 0)
SUNSET = datetime(1942, 8, 24, 18, 20)
SUNRISE = datetime(1942, 8, 24, 6, 10)


@pytest.fixture
def noon(s0) -> GameState:
    s0.time, s0.weather = NOON, []
    return s0


def planes(n: int, jp: bool = False) -> dict[str, int]:
    """A strike of `n`: a quarter fighters, a quarter torpedo, the rest dive."""
    f, d, t = ("A6M", "D3A", "B5N") if jp else ("F4F", "SBD", "TBF")
    q = n // 4
    return {f: q, t: q, d: n - 2 * q}


def arm(s: GameState, name: str, aircraft: dict[str, int], when: str = "launch", id_: str = "A-K1") -> StrikePrep:
    return deck.start_strike(s, ship(s, name), id_, aircraft, when=when)


class Run:
    """Drives `deck.work` for one group and keeps what it reported, with times in minutes from the start."""

    def __init__(self, s: GameState, tf_id: str, due: dict[str, datetime] | None = None, can=lambda tf, p: None):
        self.s, self.tf, self.due, self.can, self.t0 = s, s.tf(tf_id), due or {}, can, s.time
        self.away: dict[str, int] = {}
        self.lost: list[tuple[int, str, int]] = []
        self.landed: list[tuple[int, str, int]] = []
        self.waiting: list[tuple[int, str, str]] = []

    def go(self, minutes: int) -> Run:
        for _ in range(minutes // 10):
            self.s.time += timedelta(minutes=10)
            o = deck.work(self.s, self.tf, due=self.due, can_launch=self.can)
            m = int((self.s.time - self.t0).total_seconds() // 60)
            self.away.update({k: m for k in o.departed})
            for k in o.departed:
                self.tf.forming.pop(k)
            self.lost += [(m, n, sum(r.aircraft.values())) for n, r in o.lost_patience]
            self.landed += [(m, n, sum(r.aircraft.values())) for n, r in o.landed]
            self.waiting += [(m, n, why) for n, why in o.waiting]
            for c in self.tf.carriers:
                assert deck.on_deck(c) <= deck.limit(c)
                assert not (c.deck.strike and c.deck.strike.up and any(x[0] == m and x[1] == c.name for x in self.landed))
        return self


def home(s: GameState, name: str, aircraft: dict[str, int], kind: str = "strike") -> None:
    """Planes from this ship arrive over her now."""
    take_planes(ship(s, name).deck.below, aircraft)
    ship(s, name).deck.returning.append(Returning(aircraft=aircraft, label="Strike A-K0", kind=kind))


@pytest.mark.parametrize("tf,name,n,order,from_deck,from_below", [
    ("TF16", "Enterprise", 12, 50, 10, 20), ("TF16", "Enterprise", 24, 70, 20, 40),
    ("TF16", "Enterprise", 36, 90, 30, 60), ("RYU", "Ryujo", 24, 90, 30, 60)])
def test_strike_times(noon, tf, name, n, order, from_deck, from_below):
    jp = name == "Ryujo"
    mix = {"A6M": 15, "B5N": 9} if jp else planes(n)
    for when, wait, want in (("launch", 0, order), ("deck", 120, from_deck), ("below", 120, from_below)):
        s = noon.model_copy(deep=True)
        p = arm(s, name, dict(mix), when)
        r = Run(s, tf).go(wait)
        assert not r.away
        p.when = "launch"
        r.go(120)
        assert r.away == {"A-K1": wait + want}, when


def test_returned_strike_of_36_is_away_again_in_150_minutes(noon):
    home(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(60)
    assert r.landed[-1][0] == 30 and deck.on_deck(ship(noon, "Enterprise")) == 0
    arm(noon, "Enterprise", planes(36))
    assert r.go(120).away == {"A-K1": 150}


def test_nothing_lands_or_launches_while_a_strike_is_up_or_coming_up(noon):
    d = ship(noon, "Enterprise").deck
    arm(noon, "Enterprise", planes(36), "deck")
    r = Run(noon, "TF16").go(40)
    d.want_patrol = 4
    home(noon, "Enterprise", {"SBD": 4})
    deck.queue_scouts(noon, ship(noon, "Enterprise"), "SBD", 4, 0, 90, 250)
    r.go(20)
    assert not r.landed and not d.patrols and d.scouts[0].up == 0


def test_strike_first_stops_landings_once_armed_and_waits_for_room(noon):
    arm(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(20)
    home(noon, "Enterprise", {"SBD": 8, "TBF": 4})
    r.go(10)
    assert r.landed == [(30, "Enterprise", 12)]
    home(noon, "Enterprise", {"F4F": 6})
    r.go(30)
    assert deck.on_deck(ship(noon, "Enterprise")) == 0 and len(r.landed) == 1, "12 refuel on deck, nobody else lands"
    assert r.go(60).away == {"A-K1": 120}


def test_landings_first_holds_a_strike_that_could_not_be_away_in_time(noon):
    for n, want in ((36, None), (24, 70)):
        s = noon.model_copy(deep=True)
        ship(s, "Enterprise").deck.landings_first = True
        arm(s, "Enterprise", planes(n))
        r = Run(s, "TF16", due={"Enterprise": NOON + timedelta(minutes=80)}).go(80)
        assert r.away.get("A-K1") == want, n
        assert ((40, "Enterprise", "landings") in r.waiting) == (n == 36)


def test_landings_first_takes_a_waiting_strike_down_before_planes_arrive(noon):
    e = ship(noon, "Enterprise")
    arm(noon, "Enterprise", planes(36), "deck")
    r = Run(noon, "TF16").go(60)
    assert sum(e.deck.strike.up.values()) == 36
    e.deck.landings_first = True
    r.due = {"Enterprise": NOON + timedelta(minutes=120)}
    r.go(30)
    assert sum(e.deck.strike.up.values()) == 36, "it is too early"
    r.go(30)
    assert deck.on_deck(e) == 0 and sum(e.deck.strike.aircraft.values()) == 36
    home(noon, "Enterprise", {"SBD": 8, "TBF": 4})
    r.due = {}
    r.go(80)
    assert r.landed == [(130, "Enterprise", 12)] and not r.lost
    assert sum(e.deck.strike.up.values()) == 36, "and it comes up again"


def test_landings_first_never_stops_a_launch_that_has_started(noon):
    e = ship(noon, "Enterprise")
    arm(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(70)
    e.deck.landings_first = True
    r.due = {"Enterprise": NOON + timedelta(minutes=80)}
    assert r.go(20).away == {"A-K1": 90}


def test_launching_uses_up_the_crews_rate(noon):
    arm(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(80)
    home(noon, "Enterprise", {"SBD": 6})
    r.go(20)
    assert r.away == {"A-K1": 90} and r.landed == [(100, "Enterprise", 6)]


def test_circling_stops_when_landing_starts(noon):
    e = ship(noon, "Enterprise")
    e.damage = 1
    home(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(80)
    assert [m for m, _, _ in r.landed] == [10, 20, 30, 40, 50]
    assert sum(n for _, _, n in r.landed) == 36 and not r.lost


def test_planes_circle_30_minutes_then_are_handed_back(noon):
    arm(noon, "Enterprise", planes(36), "deck")
    r = Run(noon, "TF16").go(60)
    home(noon, "Enterprise", {"SBD": 4})
    r.go(20)
    assert not r.lost
    assert r.go(20).lost == [(90, "Enterprise", 4)]


def test_closed_deck_sends_planes_to_the_open_sister_at_once(noon):
    arm(noon, "Shokaku", planes(36, jp=True), "deck", "J-K1")
    r = Run(noon, "KB").go(60)
    home(noon, "Shokaku", {"D3A": 8})
    r.go(10)
    assert r.landed == [(70, "Zuikaku", 8)] and deck.on_deck(ship(noon, "Zuikaku")) == 8


def test_landed_planes_go_below_after_30_minutes_without_using_the_rate(noon):
    e = ship(noon, "Enterprise")
    home(noon, "Enterprise", {"SBD": 12})
    r = Run(noon, "TF16").go(10)
    home(noon, "Enterprise", {"SBD": 12})
    r.go(10)
    home(noon, "Enterprise", {"TBF": 12})
    r.go(10)
    assert deck.on_deck(e) == 36
    r.go(10)
    assert deck.on_deck(e) == 24 and e.deck.below["SBD"] == 24


def test_full_deck_of_landed_planes_keeps_the_rest_waiting_without_loss(noon):
    home(noon, "Enterprise", {"SBD": 36})
    home(noon, "Enterprise", {"TBF": 12})
    r = Run(noon, "TF16").go(120)
    assert not r.lost and sum(n for _, _, n in r.landed) == 48


def test_patrol_changes_every_two_hours_relief_first(noon):
    d = ship(noon, "Enterprise").deck
    d.want_patrol = 8
    r = Run(noon, "TF16")
    seen = []
    for _ in range(30):
        r.go(10)
        seen.append(sum(n for p in d.patrols for n in p.aircraft.values()))
    assert min(seen) >= 8 and [x[0] for x in r.landed] == [140, 260]
    assert not r.lost


def test_patrol_stays_up_one_more_hour_behind_a_strike(noon):
    d = ship(noon, "Enterprise").deck
    d.want_patrol = 8
    r = Run(noon, "TF16").go(60)
    arm(noon, "Enterprise", planes(36), "deck")
    r.go(120)
    assert not r.lost and sum(d.patrols[0].aircraft.values()) == 8  # up since 10, due at 130, may stay to 190
    r.go(10)
    assert r.lost == [(190, "Enterprise", 8)] and not d.patrols


def test_strike_on_deck_at_dawn_keeps_the_patrol_down(noon):
    noon.time = SUNRISE - timedelta(minutes=100)
    d = ship(noon, "Enterprise").deck
    d.want_patrol = 8
    arm(noon, "Enterprise", planes(36), "deck")
    Run(noon, "TF16").go(150)
    assert not d.patrols and sum(d.strike.up.values()) == 36
    d.strike.when = "launch"
    Run(noon, "TF16").go(50)
    assert sum(d.patrols[0].aircraft.values()) == 8


def test_patrol_lands_at_dusk(noon):
    noon.time = SUNSET - timedelta(minutes=60)
    d = ship(noon, "Enterprise").deck
    d.want_patrol = 8
    r = Run(noon, "TF16").go(90)
    assert not d.patrols and sum(n for _, _, n in r.landed) == 8 and not r.lost


def test_wait_below_never_comes_up_by_itself(noon):
    p = arm(noon, "Enterprise", planes(12), "below")
    Run(noon, "TF16").go(240)
    assert not p.up


def test_out_of_reach_strike_waits_below_then_comes_up_when_in_reach(noon):
    p = arm(noon, "Enterprise", planes(12))
    r = Run(noon, "TF16", can=lambda tf, p: "range").go(60)
    assert not p.up and (40, "Enterprise", "range") in r.waiting
    r.can = lambda tf, p: None
    assert r.go(20).away == {"A-K1": 80}


def test_target_that_leaves_reach_sends_the_strike_below(noon):
    p = arm(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(50)
    r.can = lambda tf, p: "range"
    r.go(50)
    assert not p.up and not r.away and p.when == "launch"


def test_strike_on_deck_at_sunset_goes_below_armed_and_can_come_up_in_the_night(noon):
    noon.time = SUNSET - timedelta(minutes=90)
    p = arm(noon, "Enterprise", planes(36), "deck")
    r = Run(noon, "TF16").go(80)
    assert sum(p.up.values()) == 36
    r.go(60)
    assert not p.up and p.when == "below" and sum(p.aircraft.values()) == 36
    p.when = "deck"
    r.go(60)
    assert sum(p.up.values()) == 36


def test_strike_does_not_come_up_just_before_sunset(noon):
    noon.time = SUNSET - timedelta(minutes=50)
    p = arm(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(120)
    assert not p.up and any(w[2] == "daylight" for w in r.waiting)


def test_launch_that_started_before_sunset_finishes(noon):
    noon.time = SUNSET - timedelta(minutes=70)
    arm(noon, "Enterprise", planes(36))
    assert Run(noon, "TF16").go(100).away == {"A-K1": 90}


def test_clear_the_deck_keeps_planes_armed_and_stand_down_takes_30_minutes_below(noon):
    e = ship(noon, "Enterprise")
    p = arm(noon, "Enterprise", planes(24), "deck")
    r = Run(noon, "TF16").go(60)
    deck.clear(e)
    r.go(20)
    assert not p.up and p.when == "below" and deck.armed_below(e) == 24
    deck.stand_down(noon, e)
    r.go(20)
    assert e.deck.strike is p
    r.go(10)
    assert e.deck.strike is None and e.deck.below == {"F4F": 29, "SBD": 36, "TBF": 15}


def test_two_carriers_start_together_and_leave_as_one_strike(noon):
    arm(noon, "Shokaku", planes(36, jp=True), id_="J-K1")
    arm(noon, "Zuikaku", planes(12, jp=True), id_="J-K1")
    r = Run(noon, "KB").go(60)
    assert not noon.tf("KB").forming
    r.go(10)
    assert set(noon.tf("KB").forming["J-K1"]) == {"Shokaku", "Zuikaku"}
    assert r.go(20).away == {"J-K1": 90}


def test_late_part_is_left_behind_after_30_minutes(noon):
    arm(noon, "Zuikaku", planes(12, jp=True), id_="J-K9")
    Run(noon, "KB").go(30)
    late = arm(noon, "Shokaku", planes(36, jp=True), id_="J-K9")
    r = Run(noon, "KB").go(50)
    assert r.away == {"J-K9": 50} and late.id != "J-K9" and late.when == "below"
    r.go(60)
    assert not late.up and sum(late.aircraft.values()) == 36


def test_damaged_carrier_works_at_8(noon):
    ship(noon, "Enterprise").damage = 1
    arm(noon, "Enterprise", planes(24))
    assert Run(noon, "TF16").go(120).away == {"A-K1": 90}


def test_closed_deck_stands_the_strike_down(noon):
    e = ship(noon, "Enterprise")
    arm(noon, "Enterprise", planes(36))
    r = Run(noon, "TF16").go(80)
    assert sum(sum(p.values()) for p in noon.tf("TF16").forming["A-K1"].values()) == 24
    e.damage = 2
    r.go(10)
    assert r.away == {"A-K1": 90} and deck.on_deck(e) == 0 and deck.armed_below(e) == 12
    r.go(30)
    assert e.deck.strike is None and sum(e.deck.below.values()) == 80 - 24


@pytest.mark.parametrize("points,caught,extra", [
    (1, 12, 0), (1, 18, 1), (1, 36, 1), (2, 12, 1), (2, 18, 1), (2, 36, 2), (3, 12, 1), (3, 18, 2), (3, 36, 3), (2, 0, 0), (2, 60, 2)])
def test_fire_points(points, caught, extra):
    assert deck.fire_points(points, caught, 36) == extra


def test_no_plane_is_ever_made_or_lost_by_crew_work(noon):
    rng = random.Random(7)
    for _ in range(200):
        s = noon.model_copy(deep=True)
        s.time = NOON + timedelta(minutes=10 * rng.randrange(-60, 60))
        kb = s.tf("KB")
        r = Run(s, "KB", can=lambda tf, p, rng=rng: rng.choice([None, None, "range"]))
        gone = 0
        for step_no in range(36):
            c = rng.choice(kb.carriers)
            act = rng.randrange(8)
            if act == 0 and c.deck.strike is None and sum(c.deck.below.values()) >= 12:
                pick: dict[str, int] = {}
                for k in sorted(c.deck.below):
                    pick[k] = rng.randint(0, min(12, c.deck.below[k]))
                if any(pick.values()):
                    arm(s, c.name, {k: n for k, n in pick.items() if n}, rng.choice(["launch", "deck", "below"]), f"J-K{step_no}")
            elif act == 1:
                deck.clear(c)
            elif act == 2:
                deck.stand_down(s, c)
            elif act == 3:
                c.deck.landings_first = not c.deck.landings_first
            elif act == 4:
                c.deck.want_patrol = rng.randint(0, 12)
            elif act == 5 and c.deck.below.get("D3A", 0) >= 5:
                home(s, c.name, {"D3A": 5})
            elif act == 6:
                c.damage = rng.choice([0, 1, 2])
            elif act == 7 and c.deck.below.get("B5N", 0) >= 3 and s.is_day():
                deck.queue_scouts(s, c, "B5N", 3, 0, 90, 300)
            r.due = {c.name: s.time + timedelta(minutes=rng.randrange(10, 90))}
            before = sum(sum(add_planes(x.deck.aboard, x.deck.in_air).values()) for x in kb.carriers)
            before += sum(n for f in kb.forming.values() for p in f.values() for n in p.values())
            s.time += timedelta(minutes=10)
            o = deck.work(s, kb, due=r.due, can_launch=r.can)
            after = sum(sum(add_planes(x.deck.aboard, x.deck.in_air).values()) for x in kb.carriers)
            after += sum(n for f in kb.forming.values() for p in f.values() for n in p.values())
            after += sum(n for _, x in o.lost_patience for n in x.aircraft.values()) + sum(x.count for _, x in o.scouts_away)
            assert after == before
            for k in o.departed:
                gone += sum(n for p in kb.forming.pop(k).values() for n in p.values())
            for x in kb.carriers:
                assert deck.on_deck(x) <= deck.limit(x)
                assert all(n > 0 for g in (x.deck.below, x.deck.aboard, x.deck.in_air) for n in g.values())


# --- the engine ---------------------------------------------------------------------------------


@pytest.fixture
def morning(s0) -> GameState:
    """24 August, 09:00, clear, everybody stopped, Kido Butai 100 nm north of TF 16."""
    s0.time, s0.weather = datetime(1942, 8, 24, 9, 0), []
    for tf in s0.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    s0.tf("KB").pos = destination(s0.tf("TF16").pos, 0, 100)
    return s0


def report(s: GameState, target: str, side: Side = US, off: float = 0, id_: str = "A-C9", speed: float = 0) -> str:
    pos = destination(s.tf(target).pos, 90, off)
    s.contacts.append(Contact(id=id_, side=side, target_id=target, reported_at=s.time, reported_pos=pos,
                              reported_course=0, reported_speed_kn=speed, error_nm=10, description="2 carriers"))
    return id_


def strike(parts: dict[str, dict[str, int]], tf: str = "TF16", **kw) -> Orders:
    return Orders(strikes=[StrikeOrder(source_id=tf, parts=parts, **kw)])


def minutes_to(s: GameState, events: list, kind: str) -> list[int]:
    return [int((e.time - s.time).total_seconds() // 60) for e in events if e.kind == kind]


def test_strike_leaves_90_minutes_after_the_order(morning):
    cid = report(morning, "KB", off=40)
    r = step(morning, {US: strike({"Enterprise": planes(36)}, contact_id=cid)}, minutes=60, resolver=AUTO)
    assert not r.state.strikes and not minutes_to(morning, r.events, "strike_launched")
    c = next(c for c in r.state.contacts if c.id == cid)
    c.reported_pos, c.reported_at = r.state.tf("KB").pos, r.state.time  # a better report comes in
    r2 = step(r.state, minutes=30, resolver=AUTO)
    assert minutes_to(morning, r2.events, "strike_launched") == [90]
    m = r2.state.strikes[0]
    assert distance_nm(m.aim, r2.state.tf("KB").pos) < 1, "it flies to the newest report"
    assert m.launched_at == r2.state.time and m.parts == {"Enterprise": planes(36)}


def test_strike_at_a_map_point_finds_nothing_and_returns(morning):
    aim = destination(morning.tf("TF16").pos, 180, 100)
    r = step(morning, {US: strike({"Enterprise": {"SBD": 12}}, aim=aim)}, minutes=300, resolver=AUTO)
    kinds = [e.kind for e in r.events]
    assert "strike_missed" in kinds and "strike_recovered" in kinds and "attack" not in kinds
    assert aircraft_of(r.state, US) == US_TOTAL


def test_order_errors(morning):
    near, far = destination(morning.tf("TF16").pos, 0, 100), destination(morning.tf("TF16").pos, 0, 400)

    def refused(match: str, s: GameState, o: Orders) -> None:
        with pytest.raises(OrderError, match=match):
            step(s, {US: o}, minutes=10, resolver=AUTO)

    refused("Enterprise: 37 aircraft requested, 36 fit on deck", morning, strike({"Enterprise": {"SBD": 36, "TBF": 1}}, aim=near))
    refused("strike radius", morning, strike({"Enterprise": {"SBD": 12}}, aim=far))
    refused("Shokaku: no such carrier", morning, strike({"Shokaku": {"SBD": 12}}, aim=near))
    refused("Enterprise: only 15 TBF available", morning, strike({"Enterprise": {"TBF": 16}}, aim=near))
    refused("no aircraft", morning, strike({"Enterprise": {"SBD": 0}}, aim=near))
    refused("Enterprise: no strike in preparation", morning, Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="clear")]))
    busy = step(morning, {US: strike({"Enterprise": {"SBD": 12}}, aim=near)}, minutes=10, resolver=AUTO).state
    refused("already in preparation", busy, strike({"Enterprise": {"SBD": 12}}, aim=near))
    refused("no strike aircraft on deck", busy, Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="launch_now")]))
    ship(morning, "Enterprise").damage = 2
    refused("Enterprise: cannot launch aircraft", morning, strike({"Enterprise": {"SBD": 12}}, aim=near))


def test_deck_orders_reach_the_crew(morning):
    cid = report(morning, "KB")
    s = step(morning, {US: strike({"Enterprise": planes(12)}, contact_id=cid, when="deck")}, minutes=60, resolver=AUTO)
    d = ship(s.state, "Enterprise").deck
    assert sum(d.strike.up.values()) == 12 and minutes_to(morning, s.events, "strike_ready") == [50]
    go = Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="launch_now"),
                       DeckOrder(tf_id="TF16", ship="Enterprise", action="landings_first")])
    r = step(s.state, {US: go}, minutes=10, resolver=AUTO)
    assert minutes_to(morning, r.events, "strike_launched") == [70] and ship(r.state, "Enterprise").deck.landings_first
    aim = destination(morning.tf("TF16").pos, 180, 60)
    turn = Orders(decks=[DeckOrder(tf_id="TF16", ship="Enterprise", action="retarget", aim=aim, when="launch")])
    r = step(s.state, {US: turn}, minutes=20, resolver=AUTO)
    assert r.state.strikes[0].aim == aim and r.state.strikes[0].contact_id is None


def launching(s: GameState, minutes: int = 80) -> GameState:
    """Enterprise with 24 of 36 planes up."""
    cid = report(s, "KB")
    s = step(s, {US: strike({"Enterprise": planes(36)}, contact_id=cid)}, minutes=minutes, resolver=AUTO).state
    assert sum(s.tf("TF16").forming["A-K1"]["Enterprise"].values()) == 24
    return s


def test_carrier_sunk_during_launch_keeps_planes_in_the_air(morning):
    s = launching(morning)
    s.strikes.append(StrikeMission(id="J-K9", side=JP, source_id="KB", contact_id="J-C1", aircraft={"D3A": 10},
                                   aim=s.tf("TF16").pos, launched_at=s.time, arrive_at=s.time))
    # The battle comes after the crew's work of its tick, so stop that launch one tick short.
    ship(s, "Enterprise").deck.strike.launching = False
    ship(s, "Enterprise").deck.strike.when = "deck"
    s = step(s, minutes=10, resolver=TabletopResolver()).state
    out = resolve_pending(s, s.pending[0].id, EngagementResult(ship_damage={"Enterprise": 9}))
    lost = sum(aircraft_of(s, US).values()) - sum(aircraft_of(out.state, US).values())
    r = step(out.state, minutes=10, resolver=AUTO)
    assert sum(sum(k.aircraft.values()) for k in r.state.strikes if k.side is US) == 24
    assert lost == 80 - 24


def test_patrol_over_a_sunk_carrier_looks_for_another_deck(morning):
    e = ship(morning, "Enterprise")
    take_planes(e.deck.below, {"F4F": 8})
    e.deck.want_patrol, e.deck.patrols = 8, [Patrol(aircraft={"F4F": 8}, up_since=morning.time)]
    morning.tf("TF11").pos = destination(morning.tf("TF16").pos, 270, 30)
    morning.strikes.append(StrikeMission(id="J-K9", side=JP, source_id="KB", contact_id="J-C1", aircraft={"D3A": 10},
                                         aim=morning.tf("TF16").pos, launched_at=morning.time, arrive_at=morning.time))
    s = step(morning, minutes=10, resolver=TabletopResolver()).state
    out = resolve_pending(s, s.pending[0].id, EngagementResult(ship_damage={"Enterprise": 9}))
    assert aircraft_of(out.state, US)["F4F"] == US_TOTAL["F4F"] - 21
    assert ship(out.state, "Saratoga").deck.returning[0].aircraft == {"F4F": 8}


def test_deck_closed_during_launch(morning):
    s = launching(morning)
    ship(s, "Enterprise").damage = 2
    r = step(s, minutes=10, resolver=AUTO)
    assert sum(r.state.strikes[0].aircraft.values()) == 24 and ship(r.state, "Enterprise").deck.strike.standing_down
    e = ship(step(r.state, minutes=30, resolver=AUTO).state, "Enterprise")
    assert e.deck.strike is None and sum(e.deck.below.values()) == 80 - 24


def inbound(s: GameState, parts: dict[str, dict[str, int]], tf: str = "TF16", id_: str = "A-K5") -> None:
    """A strike from these ships that is home on the next tick."""
    for name, x in parts.items():
        take_planes(ship(s, name).deck.below, x)
    s.strikes.append(StrikeMission(id=id_, side=s.tf(tf).side, source_id=tf, contact_id=None, aircraft=add_planes(*parts.values()),
                                   parts=parts, aim=s.tf(tf).pos, launched_at=s.time, arrive_at=s.time, phase="inbound",
                                   return_at=s.time + timedelta(minutes=10)))


def test_planes_from_a_sunk_carrier_find_another_deck(morning):
    inbound(morning, {"Enterprise": {"SBD": 12}})
    morning.tf("TF11").pos = destination(morning.tf("TF16").pos, 270, 30)
    before = ship(morning, "Saratoga").deck.below["SBD"]
    e = ship(morning, "Enterprise")
    e.damage, e.deck = 99, type(e.deck)()
    room = deck.hangar_room(ship(morning, "Saratoga"))
    r = step(morning, minutes=60, resolver=AUTO)
    assert room >= 12 and ship(r.state, "Saratoga").deck.below["SBD"] == before + 12
    assert any("diverted to Saratoga" in x.text for x in r.events)


def test_no_deck_in_reach_means_ditching(morning):
    inbound(morning, {"Enterprise": {"SBD": 12}})
    for u in [*morning.airbases, morning.tf("TF11")]:
        u.pos = destination(morning.tf("TF16").pos, 180, 900)
    ship(morning, "Enterprise").damage = 2
    r = step(morning, minutes=60, resolver=AUTO)
    ditched = [x for x in r.events if x.kind == "aircraft_ditched"]
    assert len(ditched) == 1 and "12 aircraft ditched" in ditched[0].text and ditched[0].visible_to == [US]
    assert sum(aircraft_of(r.state, US).values()) == sum(US_TOTAL.values()) - 12


def test_two_groups_home_to_one_open_deck(morning):
    inbound(morning, {"Shokaku": {"A6M": 6, "D3A": 18, "B5N": 6}}, "KB", "J-K5")
    inbound(morning, {"Zuikaku": {"A6M": 6, "D3A": 18, "B5N": 6}}, "KB", "J-K6")
    ship(morning, "Shokaku").damage = 2
    r = step(morning, minutes=240, resolver=AUTO)
    z = ship(r.state, "Zuikaku")
    room = z.ratings.hangar - 40  # what she had left aboard
    assert not z.deck.returning and not ship(r.state, "Shokaku").deck.returning
    lost = sum(int(x.text.split(". ")[-1].split()[0]) for x in r.events if x.kind == "aircraft_ditched")
    assert sum(aircraft_of(r.state, JP).values()) == sum(JP_TOTAL.values()) - lost
    assert sum(z.deck.below.values()) == 40 + min(60, room)


class Tally(AutoResolver):
    """The auto resolver, with a count of the aircraft it shoots down."""

    def __init__(self):
        self.lost = 0

    def resolve(self, *a, **kw):
        r = super().resolve(*a, **kw)
        self.lost += sum(r.attacker_losses.values()) + sum(r.cap_losses.values())
        return r


def test_old_save_plays_to_the_end_with_constant_totals():
    s = GameState.model_validate(old_save())
    r = resolve_pending(s, s.pending[0].id, EngagementResult(attacker_losses={"SBD": 3}, cap_losses={"A6M": 2}))
    tally, events = Tally(), list(r.events)
    s = r.state
    r = step(s, minutes=int((s.end - s.time).total_seconds() // 60), resolver=tally)
    events += r.events
    gone = sum(int(m) for e in events if e.kind in ("aircraft_lost", "aircraft_ditched") for m in re.findall(r"(\d+) aircraft", e.text))
    left = sum(aircraft_of(r.state, US).values()) + sum(aircraft_of(r.state, JP).values())
    assert r.state.time == r.state.end and not r.state.strikes and not r.state.searches
    assert left == sum(US_TOTAL.values()) + sum(JP_TOTAL.values()) - 5 - gone - tally.lost


def test_two_player_clock_does_not_stop_for_deck_events(morning):
    o = {US: strike({"Enterprise": planes(12)}, contact_id=report(morning, "KB"), when="deck")}
    duo = advance(morning, o, resolver=AUTO, max_minutes=80, stop_on=two_player_interrupts())
    assert not duo.interrupted and any(e.kind == "strike_ready" and e.visible_to == [US] for e in duo.events)


def test_solo_clock_stops_for_deck_events(morning):
    o = {US: strike({"Enterprise": planes(12)}, contact_id=report(morning, "KB"), when="deck")}
    solo = advance(morning, o, resolver=AUTO, max_minutes=80)
    assert solo.interrupted and solo.events[-1].kind == "strike_ready"
    again = advance(solo.state, resolver=AUTO, max_minutes=60)
    assert not any(e.kind == "strike_ready" for e in again.events), "it says so once"


def test_step_is_deterministic_and_does_not_change_its_input(morning):
    o = {US: strike({"Enterprise": planes(36)}, contact_id=report(morning, "KB"))}
    before = morning.model_dump_json()
    a, b = (step(morning, o, minutes=240, resolver=AUTO).state.model_dump_json() for _ in range(2))
    assert a == b and morning.model_dump_json() == before


# --- danger, and what the enemy learns -----------------------------------------------------------


def park(s: GameState, name: str, up: dict[str, int] | None = None, below: dict[str, int] | None = None,
         landed: dict[str, int] | None = None) -> Ship:
    """Put planes straight into a state: a strike on deck, armed below, or just landed."""
    c, up, below, landed = ship(s, name), up or {}, below or {}, landed or {}
    if up or below:
        p = arm(s, name, add_planes(up, below), "deck")
        p.up = dict(up)
    if landed:
        take_planes(c.deck.below, landed)
        c.deck.landed.append(Landed(aircraft=dict(landed), ready_at=s.time + timedelta(minutes=30)))
    return c


def hit(s: GameState, name: str, *hits: tuple[str, int]) -> tuple[Ship, list]:
    """An air battle at the ship's group with these hits. Returns the ship after it, and the events."""
    tf = next(t for t in s.task_forces if any(x.name == name for x in t.ships))
    s.strikes.append(StrikeMission(id="X-K9", side=tf.side.enemy, source_id="TF16" if tf.side is JP else "KB", contact_id=None,
                                   aircraft={"SBD" if tf.side is JP else "D3A": 10}, aim=tf.pos, launched_at=s.time, arrive_at=s.time))
    s = step(s, minutes=10, resolver=TabletopResolver()).state
    r = resolve_pending(s, s.pending[0].id, EngagementResult(hits=[HitReport(ship=name, cause=c, points=n) for c, n in hits]))
    return ship(r.state, name), r.events


def history(c: Ship) -> list[tuple[str, int]]:
    return [(h.cause, h.points) for h in c.hits]


def test_three_bombs_sink_a_full_deck(morning):
    park(morning, "Shokaku", up=planes(36, jp=True))
    c, events = hit(morning, "Shokaku", ("bomb", 3))
    assert c.sunk and history(c) == [("bomb", 3), ("fire", 3)]
    assert any(e.visible_to == [JP] and "burned on deck. 3 more points" in e.text for e in events)


def test_three_bombs_on_an_empty_deck_do_not(morning):
    c, _ = hit(morning, "Shokaku", ("bomb", 3))
    assert c.damage == 3 and history(c) == [("bomb", 3)]


def test_torpedoes_burn_planes_armed_below_not_on_deck(morning):
    s = morning.model_copy(deep=True)
    park(s, "Shokaku", landed=planes(36, jp=True))
    assert history(hit(s, "Shokaku", ("torpedo", 2))[0]) == [("torpedo", 2)]
    park(morning, "Shokaku", below=planes(36, jp=True))
    s = morning.model_copy(deep=True)
    assert history(hit(s, "Shokaku", ("bomb", 2))[0]) == [("bomb", 2)]
    c, events = hit(morning, "Shokaku", ("torpedo", 2))
    assert history(c) == [("torpedo", 2), ("fire", 2)]
    assert any("Shokaku: armed aircraft burned below. 2 more points of damage." in e.text for e in events)
    assert not any("burned" in e.text for e in events if US in e.visible_to), "the attacker does not learn it"


def test_each_point_destroys_three_planes(morning):
    park(morning, "Shokaku", landed={"D3A": 18})
    c, events = hit(morning, "Shokaku", ("bomb", 1))
    assert c.damage == 2 and sum(sum(x.aircraft.values()) for x in c.deck.landed) == 12
    assert sum(c.deck.below.values()) == 71 - 18
    assert any(e.kind == "aircraft_lost" and "6 aircraft destroyed aboard Shokaku" in e.text and e.visible_to == [JP] for e in events)


def test_planes_burned_on_deck_leave_the_strike(morning):
    park(morning, "Enterprise", up={"SBD": 12}, below={"TBF": 6})
    c, _ = hit(morning, "Enterprise", ("bomb", 1), ("torpedo", 1))
    p = c.deck.strike  # bomb 1 + 0 fire: 3 off the deck; torpedo 1 + 0: 3 from below
    assert p.up == {"SBD": 9} and p.aircraft == {"SBD": 9, "TBF": 3}


def test_a_strike_that_burns_completely_is_gone(morning):
    park(morning, "Enterprise", up={"SBD": 3})
    c, _ = hit(morning, "Enterprise", ("bomb", 1))
    assert c.deck.strike is None


def test_fire_while_launching_does_not_stop_the_game(morning):
    s = launching(morning)
    s.tf("TF16").carriers[0].deck.want_patrol = 0
    c = ship(s, "Enterprise")
    c.deck.strike.up, c.deck.strike.aircraft = {"SBD": 3}, {"SBD": 3}
    s.strikes.append(StrikeMission(id="J-K9", side=JP, source_id="KB", contact_id=None, aircraft={"D3A": 10},
                                   aim=s.tf("TF16").pos, launched_at=s.time, arrive_at=s.time))
    s.strikes.pop()
    out: list = []
    engine._burn(s, s.tf("TF16"), c, {"bomb": 1}, "E1", out)
    assert c.deck.strike is None
    r = step(s, minutes=10, resolver=TabletopResolver())
    assert sum(sum(k.aircraft.values()) for k in r.state.strikes if k.side is US) == 24


def test_launch_with_nothing_left_on_deck_sends_no_empty_strike(morning):
    c = park(morning, "Enterprise", up={"SBD": 3}, below={"SBD": 5})
    deck.launch_now(morning, morning.tf("TF16"), c)
    engine._burn(morning, morning.tf("TF16"), c, {"bomb": 1}, "E1", [])
    r = step(morning, minutes=10, resolver=AUTO)
    p = ship(r.state, "Enterprise").deck.strike
    assert not r.state.strikes and p.when == "below" and p.aircraft == {"SBD": 5}


def test_fire_never_exceeds_capacity(morning):
    park(morning, "Shokaku", up=planes(36, jp=True))
    c, _ = hit(morning, "Shokaku", ("bomb", 5))
    assert c.sunk and history(c) == [("bomb", 5), ("fire", 1)] and c.damage == c.ratings.capacity


def test_points_of_one_battle_are_added_before_rounding(morning):
    park(morning, "Shokaku", landed={"D3A": 12})
    c, _ = hit(morning, "Shokaku", ("bomb", 1), ("bomb", 1))
    assert history(c) == [("bomb", 1), ("bomb", 1), ("fire", 1)]


def test_second_battle_in_a_tick_does_not_count_the_first_fire_again(morning):
    c = park(morning, "Shokaku", landed={"D3A": 18})
    kb = morning.tf("KB")
    engine._burn(morning, kb, c, {"bomb": 1}, "E1", [])
    assert deck.on_deck(c) == 12 and c.damage == 1
    engine._burn(morning, kb, c, {"bomb": 1}, "E2", [])
    assert deck.on_deck(c) == 9 and c.damage == 1


def test_gunfire_adds_no_fire(morning):
    park(morning, "Shokaku", up=planes(36, jp=True))
    assert history(hit(morning, "Shokaku", ("gunfire", 2))[0]) == [("gunfire", 2)]


def look(s: GameState, dice: float, monkeypatch) -> str:
    """The sighting text when TF 16 scouts find Kido Butai and the good-look die shows `dice`."""
    real = engine._rng

    def rng(state, salt=""):
        r = real(state, salt)
        if salt.startswith("look:"):
            r.random = lambda: dice
        return r

    monkeypatch.setattr(engine, "_rng", rng)
    m = SearchMission(id="A-S9", side=US, source_id="TF16", aircraft="SBD", count=8, origin=s.tf("TF16").pos,
                      bearing_from=0, bearing_to=90, radius_nm=200, launched_at=s.time)
    out: list = []
    s = s.model_copy(deep=True)
    monkeypatch.setattr(engine, "_describe", lambda tf, rng: "2 carriers")
    engine._report(s, m, s.tf("KB"), random.Random(3), out)
    return next(e.text for e in out if e.kind == "sighting")


def test_good_look_reports_the_deck(morning, monkeypatch):
    full, thin = morning.model_copy(deep=True), morning.model_copy(deep=True)
    park(full, "Zuikaku", landed={"D3A": 12})
    park(thin, "Zuikaku", landed={"D3A": 11})
    assert "Planes on deck." in look(full, 0.3, monkeypatch)
    assert "Decks clear." in look(thin, 0.3, monkeypatch)
    assert "deck" not in look(full, 0.34, monkeypatch).lower()
    full.weather = [Front(id="WX", name="w", pos=full.tf("KB").pos, at=full.time, radius_nm=60)]
    assert "deck" not in look(full, 0.3, monkeypatch).lower()


def test_good_look_does_not_change_other_dice(morning, monkeypatch):
    texts = {look(morning, d, monkeypatch).replace(" Decks clear.", "") for d in (0.1, 0.9)}
    assert len(texts) == 1


def test_strike_report_mentions_a_full_deck(morning):
    s = morning.model_copy(deep=True)
    park(s, "Shokaku", landed={"D3A": 12})
    seen = [e.text for e in hit(s, "Shokaku", ("bomb", 1))[1] if e.kind == "attack" and US in e.visible_to]
    assert len(seen) == 1 and "Planes seen on deck." in seen[0]
    park(morning, "Shokaku", landed={"D3A": 11}, below={"B5N": 18})
    seen = [e.text for e in hit(morning, "Shokaku", ("bomb", 1))[1] if e.kind == "attack" and US in e.visible_to]
    assert "deck" not in seen[0]


def test_sheet_hides_the_enemys_armed_planes(morning):
    park(morning, "Shokaku", up={"D3A": 18}, below={"B5N": 9})
    s = strike_on(morning, "KB", {"SBD": 10})
    e = s.pending[0]
    both = engagement_sheet(e, s.aircraft_types)
    assert "| Shokaku | 18 | 1.50 | 9 | 1.25 |" in both and "Armed below" in both
    assert "The game adds the fire damage" in both
    hidden = engagement_sheet(e, s.aircraft_types, viewer=US)
    assert "| Shokaku | 18 | 1.50 |" in hidden and "rmed" not in hidden
    assert "Armed below" in engagement_sheet(e, s.aircraft_types, viewer=JP)


# --- found in review ---------------------------------------------------------------------------


def order_deck(s: GameState, name: str, action: str, **kw) -> Orders:
    tf = next(t for t in s.task_forces if any(x.name == name for x in t.ships))
    return Orders(decks=[DeckOrder(tf_id=tf.id, ship=name, action=action, **kw)])


def test_a_patrol_that_was_shot_down_does_not_block_the_deck(noon):
    d = ship(noon, "Enterprise").deck
    d.want_patrol, d.patrols = 8, [Patrol(aircraft={"F4F": 0}, up_since=noon.time - timedelta(minutes=120))]
    home(noon, "Enterprise", {"SBD": 12})
    r = Run(noon, "TF16").go(20)
    assert r.landed[0] == (10, "Enterprise", 12) and d.returning == []
    assert sum(sum(p.aircraft.values()) for p in d.patrols) == 8, "a new patrol goes up"


def test_an_empty_group_over_the_ship_does_not_block_the_deck(noon):
    d = ship(noon, "Enterprise").deck
    d.returning.append(Returning(aircraft={}, label="Patrol", kind="patrol"))
    home(noon, "Enterprise", {"SBD": 12})
    assert Run(noon, "TF16").go(10).landed == [(10, "Enterprise", 12)]


def two_part_strike(s: GameState, shokaku: dict, zuikaku: dict) -> GameState:
    """Kido Butai at 09:00: Shokaku's part is on deck, Zuikaku's is armed below behind planes that just landed."""
    cid = report(s, "TF16", JP, id_="J-C9")
    park(s, "Shokaku", up=shokaku)
    park(s, "Zuikaku", below=zuikaku, landed={"D3A": 25})
    for name in ("Shokaku", "Zuikaku"):
        p = ship(s, name).deck.strike
        p.id, p.contact_id, p.when, p.armed_at = "J-K7", cid, "launch", s.time
    return s


def test_launch_now_gives_the_part_that_stays_its_own_name(morning):
    s = two_part_strike(morning, {"D3A": 12}, {"B5N": 18})
    r = step(s, {JP: order_deck(s, "Shokaku", "launch_now")}, minutes=10, resolver=AUTO).state
    assert [m.parts for m in r.strikes] == [{"Shokaku": {"D3A": 12}}]
    left = ship(r, "Zuikaku").deck.strike
    assert left.id != "J-K7" and left.when == "below" and left.aircraft == {"B5N": 18}


def test_launch_now_does_not_send_a_sister_that_stands_down(morning):
    s = two_part_strike(morning, {"D3A": 12}, {"B5N": 18})
    z = ship(s, "Zuikaku").deck
    z.landed, z.strike.up = [], {"B5N": 18}
    both = Orders(decks=order_deck(s, "Zuikaku", "stand_down").decks + order_deck(s, "Shokaku", "launch_now").decks)
    r = step(s, {JP: both}, minutes=10, resolver=AUTO).state
    assert [m.parts for m in r.strikes] == [{"Shokaku": {"D3A": 12}}]
    assert ship(step(r, minutes=50, resolver=AUTO).state, "Zuikaku").deck.strike is None


def test_a_strike_that_leaves_keeps_its_name_from_a_part_that_stands_down(morning):
    s = two_part_strike(morning, {"D3A": 12}, {"B5N": 18})
    z, k = ship(s, "Zuikaku").deck, ship(s, "Shokaku").deck.strike
    z.landed, z.strike.up, k.ready_at = [], {"B5N": 18}, s.time
    r = step(s, {JP: order_deck(s, "Zuikaku", "stand_down")}, minutes=10, resolver=AUTO).state
    assert [m.id for m in r.strikes] == ["J-K7"] and ship(r, "Zuikaku").deck.strike.id != "J-K7"


def test_a_closed_deck_does_not_hold_her_sisters_strike(morning):
    report(morning, "TF16", JP, id_="J-C9", speed=15)
    s = step(morning, {JP: strike({"Shokaku": {"D3A": 24}, "Zuikaku": {"D3A": 24}}, tf="KB", contact_id="J-C9")},
             minutes=50, resolver=AUTO).state
    ship(s, "Shokaku").damage = 3
    assert ship(s, "Shokaku").deck_out
    r = step(s, minutes=30, resolver=AUTO)
    assert minutes_to(morning, r.events, "strike_waiting") == []
    assert [m.parts for m in r.state.strikes] == [{"Zuikaku": {"D3A": 24}}]


def test_a_new_target_does_not_stop_a_sister_that_stands_down(morning):
    s = morning
    cid = report(s, "TF16", JP, id_="J-C9")
    for name in ("Shokaku", "Zuikaku"):
        p = park(s, name, up={"D3A": 24}).deck.strike
        p.id, p.contact_id = "J-K1", cid
    both = Orders(decks=order_deck(s, "Shokaku", "stand_down").decks
                  + order_deck(s, "Zuikaku", "retarget", contact_id="J-C9", when="deck").decks)
    r = step(s, {JP: both}, minutes=60, resolver=AUTO).state
    assert ship(r, "Shokaku").deck.strike is None and sum(ship(r, "Zuikaku").deck.strike.up.values()) == 24
    s2 = step(s, {JP: order_deck(s, "Shokaku", "stand_down")}, minutes=10, resolver=AUTO).state
    with pytest.raises(OrderError, match="standing down"):
        step(s2, {JP: order_deck(s2, "Shokaku", "retarget", contact_id="J-C9", when="deck")}, minutes=10, resolver=AUTO)


@pytest.mark.parametrize("why", ["damage", "strike"])
def test_scouts_in_the_air_leave_when_the_deck_closes(noon, why):
    e = ship(noon, "Enterprise")
    deck.queue_scouts(noon, e, "SBD", 20, 0, 90, 200)
    Run(noon, "TF16").go(10)
    assert e.deck.scouts[0].up == 12
    if why == "damage":
        e.damage = 3
    else:
        park(noon, "Enterprise", up={"TBF": 12})
    noon.time += timedelta(minutes=10)
    o = deck.work(noon, noon.tf("TF16"), due={}, can_launch=lambda tf, p: None)
    assert [(n, q.count) for n, q in o.scouts_away] == [("Enterprise", 12)] and e.deck.scouts == []
    assert e.deck.below["SBD"] == 36 - 12


@pytest.mark.parametrize("bad", [{"source_id": "TF16", "parts": {"Enterprise": {"SBD": 36, "F4F": -15}}},
                                 {"source_id": "HEND", "aircraft": {"F4F": 5, "SBD": -50}}])
def test_an_order_cannot_hold_a_negative_number_of_planes(bad):
    with pytest.raises(ValueError, match="greater than or equal to 0"):
        StrikeOrder(**bad)


def test_a_new_report_during_the_launch_does_not_send_the_strike_past_its_reach(morning):
    s = launching(morning)
    c = next(c for c in s.contacts if c.id == "A-C9")
    first = s.tf("KB").pos
    c.reported_pos, c.reported_at = destination(s.tf("TF16").pos, 0, 260), s.time
    r = step(s, minutes=10, resolver=AUTO)
    assert distance_nm(r.state.strikes[0].aim, first) < 1 and r.state.strikes[0].contact_id == "A-C9"


def test_the_aim_at_the_start_of_a_launch_allows_for_the_launch_time(morning):
    report(morning, "KB", speed=20)
    s = step(morning, {US: strike({"Enterprise": planes(36)}, contact_id="A-C9")}, minutes=90, resolver=AUTO).state
    m = s.strikes[0]
    best, _, _ = engine._aim(s, US, s.tf("TF16").pos, m.aircraft, "A-C9", None)
    assert distance_nm(m.aim, best) < 2 and distance_nm(m.aim, s.tf("KB").pos) > 30


@pytest.mark.parametrize("waiting,left", [(8, [2]), (4, [])])
def test_damage_destroys_scouts_that_wait_aboard(morning, waiting, left):
    e = park(morning, "Enterprise", up={"F4F": 12})  # a strike on deck keeps the scouts below
    deck.queue_scouts(morning, e, "SBD", waiting, 0, 90, 200)
    e.deck.below = {}
    e, _ = hit(morning, "Enterprise", ("torpedo", 2))
    assert [q.count for q in e.deck.scouts] == left


def test_damage_spares_scouts_in_the_air(morning):
    e = ship(morning, "Enterprise")
    deck.queue_scouts(morning, e, "SBD", 8, 0, 90, 200)
    e.deck.below, e.deck.scouts[0].up = {}, 5
    assert engine._destroy(e, 9, ("below",), random.Random(1)) == 3
    assert (e.deck.scouts[0].count, e.deck.scouts[0].up) == (5, 5)


def _retargeted(s: GameState, *orders: dict, minutes: int = 60) -> GameState:
    o = [DeckOrder(tf_id="TF16", ship="Enterprise", **x) for x in orders]
    return step(s, {US: Orders(decks=o)}, minutes=minutes, resolver=AUTO).state


@pytest.mark.parametrize("orders", [
    [{"action": "clear"}, {"action": "retarget", "when": "below", "aim": True}],
    [{"action": "retarget", "when": "below", "aim": True}],
    [{"action": "retarget", "when": "below"}],
], ids=["clear, then a new target", "new target and below", "below alone"])
def test_below_takes_the_planes_on_deck_below(noon, orders):
    """They stayed up, and kept the deck closed."""
    aim = destination(noon.tf("TF16").pos, 0, 90)
    p = arm(noon, "Enterprise", planes(24), "deck")
    p.aim = destination(noon.tf("TF16").pos, 0, 60)
    Run(noon, "TF16").go(60)
    assert sum(p.up.values()) == 24
    s = _retargeted(noon, *({**o, "aim": aim} if o.get("aim") else o for o in orders))
    q = ship(s, "Enterprise").deck.strike
    assert not q.up and q.when == "below" and sum(q.aircraft.values()) == 24
    assert q.aim == (aim if any(o.get("aim") for o in orders) else p.aim)
    r = _retargeted(s, {"action": "retarget", "when": "launch"}, minutes=90)
    assert [m.id for m in r.strikes] == ["A-K1"] or any(e.kind == "strike_launched" for e in r.log)
