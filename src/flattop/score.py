"""Points: what each side landed, and what it cost the other. The values are together so they are easy to tune.

The transport values are those of the Avalon Hill game *Flat Top*. The others are our own.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta

from pydantic import BaseModel, computed_field

from flattop.landing import LOADS
from flattop.model import GameState, Ship, Side
from flattop.scenario import aircraft_of

WEEKS = 26  # the span over which time out of action counts
LOAD_POINTS = 3  # for a load ashore in a scenario, and always for a load that goes down with its transport
EMPTY_TRANSPORT = 2
SHIP_POINTS = {"CV": 52, "CVL": 26, "BB": 40, "CA": 16, "CL": 12, "DD": 6}
AIRCRAFT_FOR_A_POINT = 3
MIN_TO_WIN = 50  # one side must earn this, head start not included, or the game is a draw


class SideScore(BaseModel):
    head_start: int = 0  # set by the scenario or at setup
    landing: int  # loads this side put ashore
    sunk: int  # enemy ships
    damaged: int  # time that enemy ships are out of action
    aircraft: int  # enemy aircraft lost

    @computed_field
    @property
    def total(self) -> int:
        return self.head_start + self.earned

    @property
    def earned(self) -> int:
        return self.landing + self.sunk + self.damaged + self.aircraft


class Score(BaseModel):
    sides: dict[Side, SideScore]
    winner: Side | None  # None: a draw


def value(ship: Ship) -> int:
    if ship.type == "AP":
        return LOAD_POINTS * (LOADS - ship.loads) or EMPTY_TRANSPORT
    return SHIP_POINTS[ship.type]


def back(ship: Ship, end: date) -> date | None:
    """First day she is fit for service, or None if she is sunk."""
    if ship.days_out is None:
        return None
    return ship.back_on or end + timedelta(days=ship.days_out)


def weeks_out(ship: Ship, end: date) -> int:
    """Weeks out of action, of the WEEKS after the end. A sunk ship counts all of them."""
    b = back(ship, end)
    return sum(b is None or b > end + timedelta(weeks=w) for w in range(WEEKS))


def load_points(state: GameState) -> int:
    """Points for a load put ashore. In open play the real target sets them."""
    if state.open is None:
        return LOAD_POINTS
    return next(t.load_points for t in state.open.targets if t.name == state.open.objective)


def score(state: GameState, start_air: Mapping[Side, Mapping[str, int]]) -> Score:
    end = state.end.date()
    ships = {side: [s for t in state.task_forces if t.side is side for s in t.ships] for side in Side}
    sides = {}
    for side in Side:
        enemy = ships[side.enemy]
        left = aircraft_of(state, side.enemy)
        lost = sum(max(0, n - left.get(k, 0)) for k, n in start_air.get(side.enemy, {}).items())
        sides[side] = SideScore(
            head_start=state.head_start.get(side, 0),
            landing=load_points(state) * sum(s.loads for s in ships[side]),
            sunk=sum(value(s) for s in enemy if s.sunk),
            damaged=sum(value(s) * weeks_out(s, end) // WEEKS for s in enemy if not s.sunk),
            aircraft=lost // AIRCRAFT_FOR_A_POINT,
        )
    best = max(Side, key=lambda x: sides[x].total)
    won = max(x.earned for x in sides.values()) >= MIN_TO_WIN and sides[best].total > sides[best.enemy].total
    return Score(sides=sides, winner=best if won else None)
