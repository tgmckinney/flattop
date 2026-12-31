import json
import random
import re
from datetime import datetime

import pytest
from test_surface import place

from flattop import ships
from flattop.engine import resolve_pending, step
from flattop.geo import Pos
from flattop.model import (
    GENERIC_RATINGS,
    Engagement,
    EngagementResult,
    GameState,
    Hit,
    HitReport,
    Patrol,
    Ship,
    Side,
    StrikeMission,
    SurfaceAction,
    SurfaceResult,
    take_planes,
)
from flattop.resolve import FLAK_PER_POINT, AutoResolver, AutoSurfaceResolver, TabletopResolver, TabletopSurfaceResolver
from flattop.scenario import load_scenario
from flattop.sheet import engagement_sheet, surface_sheet
from flattop.ships import outlines, rate_ships, ship_classes

US, JP = Side.ALLIED, Side.JAPAN
SHIP_KEYS_ADDED = ("cls", "hull_no", "aa", "ratings", "hits", "days_out", "back_on")


@pytest.fixture
def s0() -> GameState:
    return load_scenario("eastern_solomons")


def all_ships(s: GameState):
    return [sh for tf in s.task_forces for sh in tf.ships]


def as_old_save(s: GameState) -> dict:
    """The saved JSON of a game from before ships had classes."""
    d = json.loads(s.model_dump_json())
    d.pop("start_air")
    groups = [tf["ships"] for tf in d["task_forces"]]
    for p in d["pending"]:
        groups += p["ships"].values() if isinstance(p["ships"], dict) else [p["ships"]]
    for ship in (sh for g in groups for sh in g):
        for k in SHIP_KEYS_ADDED:
            ship.pop(k, None)
    return d


def test_library_covers_the_scenario(s0):
    lib = ship_classes()
    assert len(all_ships(s0)) == 39 and len(lib) == 45
    for sh in all_ships(s0):
        assert lib[sh.cls].type == sh.type, sh.name


def test_open_play_classes():
    lib = ship_classes()
    got = {k: (lib[k].type, lib[k].side, lib[k].length_m, lib[k].speed_kn, lib[k].aa) for k in (
        "wasp", "pensacola", "county", "leander", "benson", "bagley", "attack_transport", "kongo", "takao", "aoba", "nagara")}
    assert got == {
        "wasp": ("CV", "allied", 226, 29.5, 5), "pensacola": ("CA", "allied", 178, 32.5, 4),
        "county": ("CA", "allied", 192, 31.5, 4), "leander": ("CL", "allied", 169, 32.5, 4),
        "benson": ("DD", "allied", 106, 37.5, 4), "bagley": ("DD", "allied", 104, 36.8, 2),
        "attack_transport": ("AP", "allied", 150, 18, 2), "kongo": ("BB", "japan", 222, 30, 6),
        "takao": ("CA", "japan", 204, 34, 5), "aoba": ("CA", "japan", 185, 34, 4), "nagara": ("CL", "japan", 162, 36, 3)}


def test_may_classes():
    lib = ship_classes()
    got = {k: (lib[k].type, lib[k].side, lib[k].length_m, lib[k].speed_kn, lib[k].aa) for k in (
        "shoho", "myoko", "northampton", "yubari", "tenryu", "fubuki", "mutsuki", "sims", "mahan")}
    assert got == {
        "shoho": ("CVL", "japan", 206, 28, 3), "myoko": ("CA", "japan", 204, 34, 5),
        "northampton": ("CA", "allied", 183, 32.5, 4), "yubari": ("CL", "japan", 139, 35.5, 2),
        "tenryu": ("CL", "japan", 143, 33, 2), "fubuki": ("DD", "japan", 118, 34, 2),
        "mutsuki": ("DD", "japan", 103, 33, 1), "sims": ("DD", "allied", 106, 37, 3), "mahan": ("DD", "allied", 104, 37, 3)}


def test_october_classes():
    lib = ship_classes()
    got = {k: (lib[k].type, lib[k].side, lib[k].length_m, lib[k].speed_kn, lib[k].aa) for k in (
        "south_dakota", "junyo", "helena", "fletcher")}
    assert got == {
        "south_dakota": ("BB", "allied", 207, 27.5, 10), "junyo": ("CV", "japan", 219, 25.5, 4),
        "helena": ("CL", "allied", 185, 32.5, 6), "fletcher": ("DD", "allied", 115, 36.5, 4)}


def test_only_aa_and_speed_differ_from_the_generic_type():
    for key, c in ship_classes().items():
        g = GENERIC_RATINGS[c.type]
        for f in ("capacity", "deck_out_at", "hangar", "guns", "torpedoes"):
            assert getattr(c, f) == getattr(g, f), (key, f)


def test_group_aa_totals(s0):
    assert {tf.id: sum(sh.ratings.aa for sh in tf.ships) for tf in s0.task_forces} == {
        "TF16": 48, "TF11": 30, "KB": 35, "RYU": 12, "TAN": 12}


def test_aa_override(s0):
    atlanta = next(sh for sh in all_ships(s0) if sh.name == "Atlanta")
    atlanta.aa = 7
    rate_ships(s0)
    assert atlanta.ratings.aa == 7
    assert ship_classes()["atlanta"].aa == 9


def test_unknown_class_is_refused(s0):
    s0.task_forces[0].ships[0].cls = "nope"
    with pytest.raises(ValueError, match="no ship class 'nope'"):
        rate_ships(s0)


def test_outlines_are_in_metres():
    for key, c in ship_classes().items():
        assert re.fullmatch(r"[MLZ0-9.,\- ]+", c.outline), key
        pts = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", c.outline)]
        xs = [x for x, _ in pts]
        assert min(xs) >= -1 and max(xs) <= c.length_m + 1, key
        assert max(xs) - min(xs) >= 0.97 * c.length_m, key
        assert all(y <= 0 for _, y in pts), key


def test_every_type_has_a_generic_outline():
    assert set(GENERIC_RATINGS) <= set(outlines())


def test_old_save_keeps_generic_ratings(s0):
    s = GameState.model_validate(as_old_save(s0))
    for sh in all_ships(s):
        assert sh.ratings == GENERIC_RATINGS[sh.type]
    assert FLAK_PER_POINT * sum(sh.ratings.aa for sh in s.tf("TF16").ships) == pytest.approx(0.276)


def test_ratings_are_kept_when_the_library_changes(s0, monkeypatch):
    saved = s0.model_dump_json()
    weak = {k: c.model_copy(update={"aa": 1}) for k, c in ship_classes().items()}
    monkeypatch.setattr(ships, "ship_classes", lambda: weak)
    s = GameState.model_validate_json(saved)
    assert next(sh for sh in all_ships(s) if sh.name == "Atlanta").ratings.aa == 9


def test_start_air(s0):
    assert s0.start_air[US]["F4F"] == 28 + 29 + 14
    assert s0.start_air[JP]["G4M"] == 24


# --- hits ---------------------------------------------------------------------------------------

NOON = datetime(1942, 8, 24, 12)


def totals(hits: list[HitReport]) -> dict[str, int]:
    out: dict[str, int] = {}
    for h in hits:
        out[h.ship] = out.get(h.ship, 0) + h.points
    return out


def assert_history_adds_up(ship: Ship) -> None:
    assert ship.damage == sum(h.points - h.patched for h in ship.hits), ship.name
    assert ship.repairable == sum(h.repairable for h in ship.hits), ship.name


def night_action(s0: GameState) -> GameState:
    """TAN 3 nm from TF 16 after dark, everyone stopped, clear skies."""
    s = place(s0, 3)
    s.time, s.weather = datetime(1942, 8, 23, 22), []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    return s


@pytest.mark.parametrize(("aircraft", "cause", "points"), [("TBF", "torpedo", 2), ("SBD", "bomb", 1)])
def test_auto_air_hits_carry_causes(s0, aircraft, cause, points):
    e = Engagement(id="E1", time=NOON, pos=Pos(lat=-5, lon=163), daylight=True, attacker_side=US, strike_id="K1",
                   attackers={aircraft: 30}, target_tf="KB", covering_tfs=["KB"], defender_cap={}, ships=s0.tf("KB").ships)
    seen = 0
    for i in range(50):
        r = AutoResolver().resolve(e, s0.aircraft_types, random.Random(i))
        assert all((h.cause, h.points) == (cause, points) for h in r.hits)
        assert totals(r.hits) == r.ship_damage
        seen += len(r.hits)
    assert seen


def test_auto_surface_hits_carry_causes(s0):
    act = SurfaceAction(id="A1", time=NOON, pos=Pos(lat=-9, lon=160), daylight=False, tfs={US: "TF16", JP: "TAN"},
                        ships={US: s0.tf("TF16").ships, JP: s0.tf("TAN").ships})
    causes = set()
    for i in range(50):
        r = AutoSurfaceResolver().resolve(act, s0.doctrine, random.Random(i))
        for side in Side:
            hits = r.hits.get(side, [])
            assert totals(hits) == r.ship_damage.get(side, {})
            gunned = [h.ship for h in hits if h.cause == "gunfire"]
            assert len(gunned) == len(set(gunned)), "gunfire on one ship is one entry"
            causes |= {h.cause for h in hits}
    assert causes == {"gunfire", "torpedo"}


def test_hit_history_matches_damage_through_a_day(s0):
    r = step(night_action(s0), minutes=24 * 60, resolver=AutoResolver())
    hurt = [sh for sh in all_ships(r.state) if sh.hits]
    assert hurt and any(h.patched for sh in hurt for h in sh.hits)
    for sh in all_ships(r.state):
        assert_history_adds_up(sh)
    assert all(h.time is not None for sh in hurt for h in sh.hits)


def fight(s0: GameState, us_hits: list[HitReport]) -> GameState:
    r = step(night_action(s0), minutes=10, resolver=AutoResolver(), surface_resolver=TabletopSurfaceResolver())
    act = r.state.pending[0]
    return ships_after(r.state, act.id, us_hits)


def ships_after(s: GameState, act_id: str, us_hits: list[HitReport]) -> GameState:
    return resolve_pending(s, act_id, SurfaceResult(hits={US: us_hits})).state


def test_overkill_is_trimmed(s0):
    s = fight(s0, [HitReport(ship="Balch", cause="bomb", points=1), HitReport(ship="Balch", cause="torpedo", points=2),
                   HitReport(ship="Balch", cause="gunfire", points=1)])
    balch = next(sh for sh in all_ships(s) if sh.name == "Balch")
    assert balch.sunk and [(h.cause, h.points, h.repairable) for h in balch.hits] == [("bomb", 1, 0), ("torpedo", 1, 0)]
    assert_history_adds_up(balch)


def test_damage_control_patches_the_oldest_hit_first(s0):
    s = s0
    ent = s.tf("TF16").ships[0]
    ent.hits = [Hit(time=NOON, cause="bomb", points=1), Hit(time=NOON, cause="bomb", points=1, repairable=1),
                Hit(time=NOON, cause="torpedo", points=2, repairable=2)]
    ent.damage, ent.repairable = 4, 3
    patched = []
    while ent.repairable:
        s = step(s, minutes=10, resolver=AutoResolver()).state
        ent = s.tf("TF16").ships[0]
        patched.append(tuple(h.patched for h in ent.hits))
        assert_history_adds_up(ent)
    assert list(dict.fromkeys(patched))[-3:] == [(0, 1, 0), (0, 1, 1), (0, 1, 2)]


def test_disagreeing_result_is_refused():
    hit = HitReport(ship="Shokaku", cause="bomb", points=1)
    with pytest.raises(ValueError, match="hits and ship_damage do not agree for Shokaku"):
        EngagementResult(hits=[hit], ship_damage={"Shokaku": 2})
    with pytest.raises(ValueError, match="hits and ship_damage do not agree for Jintsu"):
        SurfaceResult(hits={JP: [HitReport(ship="Jintsu", cause="gunfire", points=1)]}, ship_damage={JP: {"Jintsu": 2}})


def test_damage_without_hits_is_unknown():
    r = EngagementResult(ship_damage={"Shokaku": 2, "Zuikaku": 0})
    assert r.hits == [HitReport(ship="Shokaku", cause="unknown", points=2)]
    assert EngagementResult(hits=r.hits).ship_damage == {"Shokaku": 2}


def test_old_save_with_damage_gets_an_unknown_hit(s0):
    ent = s0.tf("TF16").ships[0]
    ent.damage, ent.repairable = 3, 1
    s = GameState.model_validate(as_old_save(s0))
    assert s.tf("TF16").ships[0].hits == [Hit(time=None, cause="unknown", points=3, repairable=1)]


def two_strikes_on_kido_butai(s0: GameState) -> GameState:
    """Two allied strikes that reach Kido Butai in one tick, both waiting for the tabletop."""
    s = s0
    s.time, s.weather = NOON, []
    kb = s.tf("KB")
    zuikaku = kb.carriers[1].deck
    take_planes(zuikaku.below, {"A6M": 12})
    zuikaku.want_patrol = 12
    zuikaku.patrols = [Patrol(aircraft={"A6M": 12}, up_since=NOON)]
    for i in (1, 2):
        s.strikes.append(StrikeMission(id=f"A-K{i}", side=US, source_id="TF16", contact_id="A-C1", aircraft={"SBD": 10, "TBF": 5},
                                       aim=kb.pos, launched_at=NOON, arrive_at=NOON))
    s = step(s, minutes=10, resolver=TabletopResolver()).state
    assert len(s.pending) == 2
    return s


def test_second_battle_in_a_tick_sees_the_result_of_the_first(s0):
    s = two_strikes_on_kido_butai(s0)
    first, second = s.pending
    r = EngagementResult(hits=[HitReport(ship="Shokaku", cause="bomb", points=6), HitReport(ship="Zuikaku", cause="bomb", points=1)],
                         cap_losses={"A6M": 5})
    after = resolve_pending(s, first.id, r).state
    waiting = after.pending[0]
    assert waiting.id == second.id
    ships = {sh.name: sh for sh in waiting.ships}
    assert ships["Shokaku"].sunk and ships["Zuikaku"].damage == 1 and len(ships["Zuikaku"].hits) == 1
    assert waiting.defender_cap == {"A6M": 7}
    assert ships["Zuikaku"] is not next(sh for sh in all_ships(after) if sh.name == "Zuikaku")
    assert second.ships[0].damage == 0, "the input state does not change"


def test_sheets_say_what_a_hit_is_worth(s0):
    s = two_strikes_on_kido_butai(s0)
    text = engagement_sheet(s.pending[0], s.aircraft_types)
    assert "10 × SBD Dauntless (dive), 1 point for each hit" in text
    assert "5 × TBF Avenger (torpedo), 2 points for each hit" in text
    n = step(night_action(load_scenario("eastern_solomons")), minutes=10, resolver=AutoResolver(), surface_resolver=TabletopSurfaceResolver()).state
    assert "A gunfire hit is 1 point. A torpedo hit is 2 points." in surface_sheet(n.pending[0], n.doctrine)
