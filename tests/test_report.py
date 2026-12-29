from datetime import date, datetime

import pytest

from flattop.model import GameState, Hit, Ship, Side, StrikeMission
from flattop.report import battle_report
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


# --- the report -----------------------------------------------------------------------------------


def report(s: GameState):
    return battle_report(s, s.start_air)


def carriers(s: GameState, side: Side) -> list[Ship]:
    return [sh for tf in s.task_forces if tf.side is side for sh in tf.ships if sh.type in ("CV", "CVL")]


def test_week_count(s0):
    s0.end = datetime(1942, 8, 25, 23, 50)
    hurt(s0.tf("TF16").ships[0], bomb(), bomb(), bomb())  # Enterprise: back on 16 October
    us = report(s0).sides[US]
    assert us.carriers == 2
    assert us.carriers_by_week == [1] * 8 + [2] * 18
    assert us.carrier_weeks_lost == 8


def test_hit_with_no_time_counts_from_the_scenario_end(s0):
    s0.end = datetime(1942, 8, 25, 23, 50)
    hurt(s0.tf("TF16").ships[0], bomb(time=None, cause="unknown"))  # 27 days
    assert report(s0).sides[US].carrier_weeks_lost == 4


def test_sunk_carrier_loses_every_week(s0):
    hurt(s0.tf("RYU").ships[0], bomb(points=3))
    jp = report(s0).sides[JP]
    assert (jp.carriers, jp.carriers_by_week, jp.carrier_weeks_lost) == (3, [2] * 26, 26)


def test_side_without_carriers(s0):
    for tf in s0.task_forces:
        if tf.side is US:
            tf.ships = [sh for sh in tf.ships if sh.type != "CV"]
    us = report(s0).sides[US]
    assert (us.carriers, us.carriers_by_week, us.carrier_weeks_lost) == (0, [0] * 26, 0)


def test_all_carriers_sunk(s0):
    for sh in carriers(s0, US):
        hurt(sh, bomb(points=6))
    us = report(s0).sides[US]
    assert (us.carriers_by_week, us.carrier_weeks_lost) == ([0] * 26, 52)


def test_aircraft_lost_counts_missions_in_the_air(s0):
    tf16 = s0.tf("TF16")
    tf16.carriers[0].deck.below["SBD"] -= 8
    s0.strikes.append(StrikeMission(id="A-K1", side=US, source_id="TF16", contact_id="A-C1", aircraft={"SBD": 5},
                                    aim=tf16.pos, launched_at=s0.time, arrive_at=s0.end))
    r = report(s0)
    assert r.sides[US].aircraft_lost == {"SBD": 3} and r.sides[JP].aircraft_lost == {}


def test_report_shows_both_sides_task_forces(s0):
    r = report(s0)
    assert [tf.id for tf in r.sides[US].task_forces] == ["TF11", "TF16"]
    assert {tf.id for tf in r.sides[JP].task_forces} == {"KB", "RYU", "TAN"}
