"""Flight decks: air groups, crew work, danger and the engine rules that use them."""

import json
from pathlib import Path

import pytest

from flattop.engine import resolve_pending, step
from flattop.model import EngagementResult, GameState, HitReport, Ship, Side, StrikeMission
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
