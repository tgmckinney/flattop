"""Wind: one direction for the whole map. Carriers steam into it to launch a strike.

A direction is where the wind blows from. The state holds every shift of the game; players see only the wind of now.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from flattop.model import GameState, WindShift

SHIFT_HOURS = 6  # the wind can shift at 00:00, 06:00, 12:00 and 18:00
SHIFT_P = 0.5
SHIFT_DEG = 45


def next_check(t: datetime) -> datetime:
    """When the wind can shift next."""
    return t.replace(hour=t.hour // SHIFT_HOURS * SHIFT_HOURS, minute=0, second=0, microsecond=0) + timedelta(hours=SHIFT_HOURS)


def generate_wind(start: datetime, end: datetime, usual: float, seed: int) -> list[WindShift]:
    """The wind from `start` to `end`. It starts as usual, and is never more than one shift away from that."""
    rng = random.Random(f"wind:{seed}")
    out, off, t = [WindShift(at=start, from_deg=usual % 360)], 0, next_check(start)
    while t < end:
        if rng.random() < SHIFT_P:
            off = 0 if off else rng.choice((-SHIFT_DEG, SHIFT_DEG))
            out.append(WindShift(at=t, from_deg=(usual + off) % 360))
        t += timedelta(hours=SHIFT_HOURS)
    return out


def wind_from(state: GameState) -> float | None:
    """Where the wind blows from now. None: a game with no wind."""
    return next((w.from_deg for w in reversed(state.wind) if w.at <= state.time), state.wind[0].from_deg if state.wind else None)
