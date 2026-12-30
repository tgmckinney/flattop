"""Scenario loading. Scenario files are JSON validated against `GameState`."""

from __future__ import annotations

from collections import Counter
from importlib.resources import files

from flattop.model import GameState, Side, TaskForce
from flattop.sea import is_land
from flattop.ships import rate_ships


def load_scenario(name: str) -> GameState:
    text = files("flattop.scenarios").joinpath(f"{name}.json").read_text(encoding="utf-8")
    return finish(GameState.model_validate_json(text))


def finish(state: GameState) -> GameState:
    """What every new game needs, whether it comes from a file or from open play."""
    check(state)
    rate_ships(state)
    state.start_air = {side: aircraft_of(state, side) for side in Side}
    return state


def check(state: GameState) -> None:
    """Ships cannot reach a landing that is on land."""
    for tf in state.task_forces:
        if tf.objective is not None and is_land(tf.objective):
            raise ValueError(f"{tf.id}: the objective is on land.")


def aircraft_of(state: GameState, side: Side) -> dict[str, int]:
    """A side's aircraft by type: aboard, ashore and in the air."""
    total: Counter[str] = Counter()
    for u in [*state.task_forces, *state.airbases]:
        if u.side is side:
            total.update(u.air)
            if isinstance(u, TaskForce):
                for d in (s.deck for s in u.ships if s.deck):
                    total.update(d.aboard)
                    total.update(d.in_air)
                for parts in u.forming.values():
                    for p in parts.values():
                        total.update(p)
    for s in state.searches:
        if s.side is side:
            total[s.aircraft] += s.count
    for k in state.strikes:
        if k.side is side:
            total.update(k.aircraft)
    return dict(total)


def list_scenarios() -> list[str]:
    return sorted(p.name.removesuffix(".json") for p in files("flattop.scenarios").iterdir() if p.name.endswith(".json"))
