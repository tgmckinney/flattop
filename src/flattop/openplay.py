"""Open play: a phase of the war as data, the players' choices, and a fresh start built from both.

A phase file in `phases/` holds the forces, the possible targets, the extras and the start points. `build` gives a
normal `GameState`: the same phase, choices and seed give the same start. The defender must not learn the target from
the start, so nothing in the file depends on it, and each random draw has its own generator.
"""

from __future__ import annotations

import math
import random
from datetime import datetime
from functools import cache
from importlib.resources import files

from pydantic import BaseModel, ConfigDict, Field

from flattop.engine import plot
from flattop.geo import Area, Pos, destination
from flattop.model import (
    Airbase,
    AircraftType,
    Daylight,
    Doctrine,
    GameState,
    LandingTarget,
    OpenRecord,
    Ship,
    Side,
    TaskForce,
    add_planes,
)
from flattop.scenario import finish
from flattop.sea import nearest_water
from flattop.weather import generate_weather
from flattop.wind import generate_wind

START_NM = 60  # each group starts within this distance of its fixed point
SEEDS = 2**31


class Choice(BaseModel):
    """What one player chooses before the start."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    extras: list[str] = []  # keys
    objective: str | None = None  # key; the attacker only


class Extra(BaseModel):
    key: str
    name: str
    points: int = Field(ge=1)
    force: TaskForce | None = None  # a new group; its `pos` is the fixed point
    ships: dict[str, list[Ship]] = {}  # task force id -> ships that join it
    air: dict[str, dict[str, int]] = {}  # airbase id -> aircraft


class Phase(BaseModel):
    name: str
    time: datetime
    end: datetime
    area: Area
    daylight: Daylight
    usual_wind: float | None = None  # where the wind usually blows from; None: no wind
    doctrine: dict[Side, Doctrine]
    aircraft_types: dict[str, AircraftType]
    bases: list[Airbase]
    forces: list[TaskForce]  # `pos` is the fixed point, here and in `landing`
    landing: dict[Side, TaskForce]  # by attacker
    targets: dict[Side, list[LandingTarget]]  # by attacker: a side with no entry cannot attack
    extras: dict[Side, list[Extra]]
    points: dict[Side, dict[Side, int]]  # attacker, then side
    head_start: dict[Side, dict[Side, int]]  # attacker, then side

    @property
    def attackers(self) -> list[Side]:
        return [side for side in Side if side in self.targets]


class PhaseInfo(BaseModel):
    name: str
    attackers: list[Side]


class OfferedExtra(BaseModel):
    key: str
    name: str
    points: int


class OfferedForce(BaseModel):
    name: str
    text: str


class Offer(BaseModel):
    """What one player can see before the start."""

    phase: str
    time: datetime
    end: datetime
    area: Area
    attacker: Side
    side: Side
    points: int
    targets: list[LandingTarget]
    extras: list[OfferedExtra]
    forces: list[OfferedForce]
    bases: list[OfferedForce]


def _names() -> list[str]:
    return sorted(p.name.removesuffix(".json") for p in files("flattop.phases").iterdir() if p.name.endswith(".json"))


@cache
def load_phase(key: str) -> Phase:
    """The phase is shared: do not change it."""
    if key not in _names():
        raise ValueError(f"There is no open play phase {key!r}.")
    return Phase.model_validate_json(files("flattop.phases").joinpath(f"{key}.json").read_text(encoding="utf-8"))


def list_phases() -> dict[str, PhaseInfo]:
    return {k: PhaseInfo(name=p.name, attackers=p.attackers) for k in _names() for p in [load_phase(k)]}


def check_attacker(phase: Phase, attacker: Side) -> None:
    """Raise ValueError if the phase has no targets for this side."""
    if attacker not in phase.targets:
        raise ValueError(f"{attacker} cannot attack in {phase.name}.")


def _forces(phase: Phase, attacker: Side) -> list[TaskForce]:
    return [*phase.forces, phase.landing[attacker]]


def _extras(phase: Phase, attacker: Side, side: Side) -> list[Extra]:
    """What the side can buy. Ships cannot join the landing force of the side that defends: it is not in the game."""
    there = {t.id for t in _forces(phase, attacker)}
    return [e for e in phase.extras[side] if e.ships.keys() <= there]


def offer(phase: Phase, attacker: Side, side: Side) -> Offer:
    check_attacker(phase, attacker)

    def planes(air: dict[str, int]) -> str:
        return ", ".join(f"{n} {phase.aircraft_types[k].name}" for k, n in air.items()) or "no aircraft"

    return Offer(
        phase=phase.name, time=phase.time, end=phase.end, area=phase.area, attacker=attacker, side=side,
        points=phase.points[attacker][side], targets=phase.targets[attacker],
        extras=[OfferedExtra(key=e.key, name=e.name, points=e.points) for e in _extras(phase, attacker, side)],
        forces=[OfferedForce(name=t.name, text=", ".join(s.name for s in t.ships)) for t in _forces(phase, attacker) if t.side is side],
        bases=[OfferedForce(name=b.name, text=planes(b.air)) for b in phase.bases if b.side is side],
    )


def check_choice(phase: Phase, attacker: Side, side: Side, c: Choice) -> None:
    """Raise ValueError with the reason if the player cannot make this choice."""
    check_attacker(phase, attacker)
    price = {e.key: e.points for e in _extras(phase, attacker, side)}
    for k in c.extras:
        if k not in price:
            raise ValueError(f"There is no extra {k!r} for {side}.")
        if c.extras.count(k) > 1:
            raise ValueError(f"You can buy {k!r} only one time.")
    cost, points = sum(price[k] for k in c.extras), phase.points[attacker][side]
    if cost > points:
        raise ValueError(f"The extras cost {cost} points. You have {points} points.")
    if side is not attacker:
        if c.objective is not None:
            raise ValueError("Only the attacker can select an objective.")
    elif c.objective is None:
        raise ValueError("The attacker must select an objective.")
    elif c.objective not in {t.key for t in phase.targets[attacker]}:
        raise ValueError(f"There is no target {c.objective!r} for {attacker}.")


def _draw(seed: int, purpose: str) -> random.Random:
    return random.Random(f"{seed}:{purpose}")


def draw_choice(phase: Phase, attacker: Side, side: Side, seed: int) -> Choice:
    """The computer's choice: extras in random order until no more fit, and an attacker's objective."""
    check_attacker(phase, attacker)
    left, bought = phase.points[attacker][side], []
    extras = _extras(phase, attacker, side)
    for e in _draw(seed, f"extras:{side}").sample(extras, len(extras)):
        if e.points <= left:
            left -= e.points
            bought.append(e.key)
    goal = _draw(seed, "target").choice(phase.targets[attacker]).key if side is attacker else None
    return Choice(extras=bought, objective=goal)


def _start(point: Pos, rng: random.Random) -> Pos:
    """Water near a random point within START_NM of `point`."""
    p = destination(point, rng.uniform(0, 360), START_NM * math.sqrt(rng.random()))
    return nearest_water(Pos(lat=round(p.lat, 2), lon=round(p.lon, 2)))


def build(phase: Phase, attacker: Side, choices: dict[Side, Choice], seed: int) -> GameState:
    """A new game. An extra that the phase file no longer has is left out. The caller checks the objective."""
    check_attacker(phase, attacker)
    bought = [e for side in Side for e in _extras(phase, attacker, side) if e.key in choices[side].extras]
    goal = next(t for t in phase.targets[attacker] if t.key == choices[attacker].objective)
    task_forces = [t.model_copy(deep=True) for t in [*_forces(phase, attacker), *(e.force for e in bought if e.force)]]
    airbases = [b.model_copy(deep=True) for b in phase.bases]
    for t in task_forces:
        t.pos = _start(t.pos, _draw(seed, f"start:{t.id}"))
        for e in bought:
            t.ships += [s.model_copy(deep=True) for s in e.ships.get(t.id, [])]
        if t.id == phase.landing[attacker].id:
            t.objective = t.waypoint = goal.pos  # its speed is in the file
    for b in airbases:
        b.air = add_planes(b.air, *(e.air.get(b.id, {}) for e in bought))
    state = GameState(
        scenario=f"Open play, {phase.name}", seed=_draw(seed, "battle").randrange(SEEDS), time=phase.time, end=phase.end,
        daylight=phase.daylight, usual_wind=phase.usual_wind, doctrine=phase.doctrine, aircraft_types=phase.aircraft_types, area=phase.area,
        task_forces=task_forces, airbases=airbases, keep_score=True, head_start=phase.head_start[attacker],
        open=OpenRecord(attacker=attacker, targets=phase.targets[attacker], objective=goal.name,
                        extras={side: [e.name for e in bought if e in phase.extras[side]] for side in Side}),
    )
    state.weather = generate_weather(state, _draw(seed, "weather").randrange(SEEDS), area=phase.area)
    if phase.usual_wind is not None:
        state.wind = generate_wind(state.time, state.end, phase.usual_wind, _draw(seed, "wind").randrange(SEEDS))
    finish(state)
    plot(state)
    return state
