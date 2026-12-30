"""End-of-battle report: what each side lost, and for how long. It names a winner only if the game keeps score."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta

from pydantic import BaseModel

from flattop.model import GameState, OpenRecord, Side, TaskForce
from flattop.scenario import aircraft_of
from flattop.score import WEEKS, Score, back, score


class SideReport(BaseModel):
    task_forces: list[TaskForce]
    carriers: int  # carriers at the start, fleet and light
    carriers_by_week: list[int]  # fit for service at the start of each week; index 0 is the scenario end
    carrier_weeks_lost: int  # over WEEKS weeks; a sunk carrier counts all of them
    aircraft_lost: dict[str, int]
    loads: int | None = None  # put ashore; None for a side with no transports


class BattleReport(BaseModel):
    scenario: str
    end: datetime
    sides: dict[Side, SideReport]
    score: Score | None = None  # only for a game that keeps score
    open: OpenRecord | None = None  # open play: the real target and what each side bought


def _side(state: GameState, side: Side, start: Mapping[str, int]) -> SideReport:
    tfs = [t for t in state.task_forces if t.side is side]
    end = state.end.date()
    dates = [back(s, end) for t in tfs for s in t.ships if s.type in ("CV", "CVL")]
    by_week = [sum(b is not None and b <= end + timedelta(weeks=w) for b in dates) for w in range(WEEKS)]
    left = aircraft_of(state, side)
    return SideReport(
        task_forces=tfs,
        carriers=len(dates),
        carriers_by_week=by_week,
        carrier_weeks_lost=WEEKS * len(dates) - sum(by_week),
        aircraft_lost={k: n - left.get(k, 0) for k, n in sorted(start.items()) if n > left.get(k, 0)},
        loads=sum(boats) if (boats := [s.loads for t in tfs for s in t.ships if s.type == "AP"]) else None,
    )


def battle_report(state: GameState, start_air: Mapping[Side, Mapping[str, int]]) -> BattleReport:
    return BattleReport(scenario=state.scenario, end=state.end,
                        sides={side: _side(state, side, start_air.get(side, {})) for side in Side},
                        score=score(state, start_air) if state.keep_score else None, open=state.open)
