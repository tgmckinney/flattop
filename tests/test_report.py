from datetime import date, datetime

import pytest

from flattop.model import GameState, Hit, Ship, Side
from flattop.scenario import load_scenario

US, JP = Side.ALLIED, Side.JAPAN
HIT_TIME = datetime(1942, 8, 24, 15, 14)


@pytest.fixture
def s0() -> GameState:
    return load_scenario("eastern_solomons")


def hurt(ship: Ship, *hits: Hit) -> Ship:
    ship.hits = list(hits)
    ship.damage = sum(h.points - h.patched for h in hits)
    return ship


def bomb(**kw) -> Hit:
    return Hit(**{"time": HIT_TIME, "cause": "bomb", "points": 1, **kw})


def test_enterprise_check():
    """History: hit by three bombs on 24 August 1942, repairs complete on 16 October."""
    ent = hurt(Ship(name="Enterprise", type="CV"), bomb(), bomb(), bomb())
    assert (ent.days_out, ent.back_on) == (53, date(1942, 10, 16))


def test_saratoga_check():
    """History: torpedoed on 31 August 1942, left Pearl Harbor on 12 November, 73 days later."""
    sara = hurt(Ship(name="Saratoga", type="CV"), Hit(time=datetime(1942, 8, 31, 7), cause="torpedo", points=2))
    assert sara.days_out == 84


def test_patched_hits_still_need_a_dockyard():
    ship = hurt(Ship(name="Enterprise", type="CV"), bomb(patched=1))
    assert ship.damage == 0 and ship.days_out == 20


def test_type_factor():
    assert hurt(Ship(name="Balch", type="DD"), bomb()).days_out == 16
    assert hurt(Ship(name="Jintsu", type="CL"), bomb(cause="gunfire")).days_out == 18


def test_unhurt_and_sunk():
    fit = Ship(name="Balch", type="DD")
    assert (fit.days_out, fit.back_on) == (0, None)
    sunk = hurt(Ship(name="Balch", type="DD"), bomb(points=2))
    assert (sunk.days_out, sunk.back_on) == (None, None)


def test_no_return_date_without_a_hit_time():
    ship = hurt(Ship(name="Balch", type="DD"), bomb(time=None, cause="unknown"))
    assert ship.days_out == 16 and ship.back_on is None


def test_state_round_trips_with_computed_fields(s0):
    hurt(s0.tf("TF16").ships[0], bomb())
    assert GameState.model_validate_json(s0.model_dump_json()) == s0
