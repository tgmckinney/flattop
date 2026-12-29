"""Flight decks: air groups, crew work, danger and the engine rules that use them."""

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from flattop import deck
from flattop.engine import resolve_pending, step
from flattop.model import (
    EngagementResult,
    GameState,
    HitReport,
    Returning,
    Ship,
    Side,
    StrikeMission,
    StrikePrep,
    add_planes,
    take_planes,
)
from flattop.resolve import AutoResolver, TabletopResolver
from flattop.scenario import aircraft_of, load_scenario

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
