"""What each carrier's crew will do next, if nothing changes.

The forecast runs the engine's own movement, crew work, searches and strikes on a copy that holds
one side only. With no enemy there are no sightings and no battles, so no dice are thrown and
nothing about the enemy can show in the result.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import BaseModel, Field

from flattop import deck, engine
from flattop.geo import Pos
from flattop.model import Block, GameState, Ship, Side, SurfaceAction, TaskForce, WindShift
from flattop.resolve import AutoResolver
from flattop.wind import running, wind_from

WARN_MIN = 30  # how long before planes are due the player is warned of a closed deck


class DeckForecast(BaseModel):
    blocks: list[Block] = Field(default_factory=list)
    ready_at: datetime | None = None  # the strike in preparation is on deck
    away_at: datetime | None = None  # its last plane is up
    conflicts: list[str] = Field(default_factory=list)  # plain sentences for the player
    run: list[Pos] = Field(default_factory=list)  # the start and the end of the next run into the wind; or empty


@dataclass
class _Track:
    forecast: DeckForecast = field(default_factory=DeckForecast)
    strike_id: str | None = None
    run_done: bool = False
    kept_out: dict[str, datetime] = field(default_factory=dict)  # label -> when its planes first find the deck closed


def one_side(state: GameState, side: Side) -> GameState:
    """A copy with only what this side has and knows, for a run with no enemy."""
    s = state.model_copy(update={
        "task_forces": [t for t in state.task_forces if t.side is side],
        "airbases": [b for b in state.airbases if b.side is side],
        "contacts": [c for c in state.contacts if c.side is side],
        "searches": [m for m in state.searches if m.side is side],
        "strikes": [m for m in state.strikes if m.side is side],
        "pending": [], "log": [],
        # The player does not know the next shift, so the forecast must not use it.
        "wind": [WindShift(at=state.time, from_deg=deg)] if (deg := wind_from(state)) is not None else [],
    }).model_copy(deep=True)
    fighting = {e.strike_id for e in state.pending if not isinstance(e, SurfaceAction)}
    for m in s.strikes:
        if m.id in fighting:
            engine._turn_home(s, m)
    return s


def _carriers(state: GameState) -> Iterator[tuple[TaskForce, Ship]]:
    return ((tf, c) for tf in state.task_forces for c in tf.carriers if c.deck)


def run(state: GameState, side: Side, minutes: int, watch: Callable[[GameState], None] | None = None) -> dict[str, _Track]:
    """Run the engine on a copy with one side. `watch` sees the live copy after the deck work of each tick."""
    s = one_side(state, side)
    tracks = {}
    for _, c in _carriers(s):
        p = deck.deck_of(c).strike
        tracks[c.name] = _Track(strike_id=p.id if p else None)
        tracks[c.name].forecast.ready_at = p.ready_at if p else None
    tick = timedelta(minutes=s.tick_minutes)
    dice = random.Random(0)  # no enemy, so nothing draws from it
    for _ in range(minutes // s.tick_minutes):
        s.time += tick
        s.tick += 1
        out: list = []
        for _, c in _carriers(s):
            deck.deck_of(c).recent = []
        engine._upwind(s, out)
        places = {tf.id: tf.pos for tf in s.task_forces}
        engine._move(s, s.tick_minutes / 60, out)
        for tf, c in _carriers(s):
            _note_run(tracks[c.name], running(tf, s.time), places[tf.id], tf.pos)
        engine._decks(s, out)
        for _, c in _carriers(s):
            _note(s, c, tracks[c.name], out)
        if watch:
            watch(s)
        engine._search(s, dice, out)
        engine._strikes(s, AutoResolver(), dice, out)
    return tracks


def _note_run(t: _Track, runs: bool, start: Pos, end: Pos) -> None:
    """Keep the first run only."""
    if runs and not t.run_done:
        t.forecast.run = [(t.forecast.run or [start])[0], end]
    elif t.forecast.run:
        t.run_done = True


def _note(s: GameState, c: Ship, t: _Track, out: list) -> None:
    d, f = deck.deck_of(c), t.forecast
    f.blocks = deck.join_blocks(f.blocks, d.recent)
    if d.strike and d.strike.id == t.strike_id and f.ready_at is None:
        f.ready_at = d.strike.ready_at
    if f.away_at is None and t.strike_id and any(m.id == t.strike_id and c.name in m.parts for m in s.strikes):
        f.away_at = s.time
    for r in d.returning:
        if r.circled and r.label not in t.kept_out:
            t.kept_out[r.label] = s.time
            f.conflicts.append(f"{r.label}: {deck.count(r.aircraft)} aircraft are due at {s.time:%H:%M}. The deck is closed.")
    for e in out:
        if e.refs.get("ship") != c.name:
            continue
        if e.kind == "strike_waiting":
            f.conflicts.append(f"{s.time:%H:%M}: {e.text.split(': ', 1)[1]}")
        elif e.kind in ("aircraft_ditched", "strike_recovered"):
            t.kept_out.setdefault(e.text.split(" of ")[0], s.time)
            f.conflicts.append(f"{s.time:%H:%M}: {e.text}")


def forecast(state: GameState, side: Side, minutes: int = 120) -> dict[str, DeckForecast]:
    """The next `minutes` of work on each of this side's carriers, by ship name. Changes nothing."""
    return {name: t.forecast for name, t in run(state, side, minutes).items()}


def _due_soon(state: GameState, tf: TaskForce, c: Ship) -> dict[str, tuple[str, int, datetime]]:
    """Planes that need this deck in the next WARN_MIN minutes: key -> (label, count, when)."""
    d = deck.deck_of(c)
    soon = state.time + timedelta(minutes=WARN_MIN)
    due = {}
    for m in state.strikes:
        if m.source_id == tf.id and (n := deck.count(m.parts.get(c.name, {}))):
            due[m.id] = (f"Strike {m.id}", n, engine.strike_home_at(m))
    for q in state.searches:
        if q.source_id == tf.id and q.ship == c.name:
            due[q.id] = (f"Search {q.id}", q.count, engine.search_home_at(state, q))
    for p in d.patrols:
        limit = p.up_since + timedelta(minutes=deck.PATROL_MIN + deck.PATROL_EXTRA_MIN)
        due[f"patrol {p.up_since:%d %H:%M}"] = ("Patrol", deck.count(p.aircraft), limit)
    return {k: x for k, x in due.items() if state.time < x[2] <= soon}


def deck_warnings(state: GameState) -> list[tuple[TaskForce, Ship, str]]:
    """New warnings: planes are due within WARN_MIN minutes and the deck will be closed. Each is given once."""
    found = []
    for side in Side:
        need = []
        for tf, c in _carriers(state):
            d = deck.deck_of(c)
            if tf.side is not side:
                continue
            soon = _due_soon(state, tf, c)
            d.warned = [k for k in d.warned if k in soon]
            if d.strike or not deck.rate(c):  # nothing else can close a deck
                need += [(tf, c, k, x) for k, x in soon.items() if k not in d.warned]
        if not need:
            continue
        tracks = run(state, side, WARN_MIN + state.tick_minutes)
        for tf, c, key, (label, n, when) in need:
            if (t := tracks[c.name].kept_out.get(label)) and t >= when:
                deck.deck_of(c).warned.append(key)
                found.append((tf, c, f"{c.name}: {label}, {n} aircraft, must land by {when:%H:%M}. The deck will be closed."
                              if label == "Patrol" else
                              f"{c.name}: {label}, {n} aircraft, is due at {when:%H:%M}. The deck will be closed."))
    return found
