"""End-of-battle report: what each side lost, and for how long. It names no winner."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta

from pydantic import BaseModel

from flattop.model import GameState, Ship, Side, TaskForce
from flattop.scenario import aircraft_of

WEEKS = 26


class SideReport(BaseModel):
    task_forces: list[TaskForce]
    carriers: int  # carriers at the start, fleet and light
    carriers_by_week: list[int]  # fit for service at the start of each week; index 0 is the scenario end
    carrier_weeks_lost: int  # over WEEKS weeks; a sunk carrier counts all of them
    aircraft_lost: dict[str, int]


class BattleReport(BaseModel):
    scenario: str
    end: datetime
    sides: dict[Side, SideReport]


def _back(ship: Ship, end: date) -> date | None:
    """First day she is fit for service, or None if she is sunk."""
    if ship.days_out is None:
        return None
    return ship.back_on or end + timedelta(days=ship.days_out)


def _side(state: GameState, side: Side, start: Mapping[str, int]) -> SideReport:
    tfs = [t for t in state.task_forces if t.side is side]
    end = state.end.date()
    back = [_back(s, end) for t in tfs for s in t.ships if s.type in ("CV", "CVL")]
    by_week = [sum(b is not None and b <= end + timedelta(weeks=w) for b in back) for w in range(WEEKS)]
    left = aircraft_of(state, side)
    return SideReport(
        task_forces=tfs,
        carriers=len(back),
        carriers_by_week=by_week,
        carrier_weeks_lost=WEEKS * len(back) - sum(by_week),
        aircraft_lost={k: n - left.get(k, 0) for k, n in sorted(start.items()) if n > left.get(k, 0)},
    )


def battle_report(state: GameState, start_air: Mapping[Side, Mapping[str, int]]) -> BattleReport:
    return BattleReport(scenario=state.scenario, end=state.end,
                        sides={side: _side(state, side, start_air.get(side, {})) for side in Side})
