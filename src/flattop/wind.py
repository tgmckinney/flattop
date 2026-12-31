"""Wind: one direction for the whole map. Carriers steam into it to launch a strike.

A direction is where the wind blows from. The state holds every shift of the game; players see only the wind of now.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from flattop.geo import Area, Pos, bearing_deg, destination, distance_nm
from flattop.model import GameState, TaskForce, WindShift
from flattop.sea import reach

SHIFT_HOURS = 6  # the wind can shift at 00:00, 06:00, 12:00 and 18:00
SHIFT_P = 0.5
SHIFT_DEG = 45
RUN_KN = 25.0  # least speed of a force that launches a strike
NEAR_WIND_DEG = 45  # a course this close to the wind needs no turn
POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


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


def wind_from(state: GameState, at: datetime | None = None) -> float | None:
    """Where the wind blows from at this time (now). None: a game with no wind."""
    return next((w.from_deg for w in reversed(state.wind) if w.at <= (at or state.time)), state.wind[0].from_deg if state.wind else None)


# --- the run -----------------------------------------------------------------------------------


def words(from_deg: float) -> str:
    """SE"""
    return POINTS[round(from_deg / 45) % 8]


def running(tf: TaskForce, at: datetime) -> bool:
    """True if the force ran into the wind in the step that ended at `at`."""
    return tf.upwind is not None and tf.upwind.until == at


def heading(tf: TaskForce) -> float | None:
    """The course that the player ordered, or None for a force that is stopped."""
    if tf.waypoint is None or tf.speed_kn == 0:
        return None
    return bearing_deg(tf.pos, tf.route[0] if tf.route else tf.waypoint)


def needs_turn(tf: TaskForce, from_deg: float, at: datetime) -> bool:
    """Whether a launch that starts at `at` has to turn the force first."""
    if running(tf, at):
        return False
    course = heading(tf)
    return course is None or abs((course - from_deg + 180) % 360 - 180) > NEAR_WIND_DEG


def run_speed(tf: TaskForce) -> float:
    """Not more than the slowest ship can do."""
    return min(max(tf.speed_kn, RUN_KN), *(s.ratings.speed_kn for s in tf.afloat))


def run(start: Pos, from_deg: float, nm: float, area: Area | None = None) -> Pos:
    """Straight into the wind, as far as there is water and the game area goes."""
    end = reach(start, destination(start, from_deg, nm))
    if area is None or area.contains(end) or not area.contains(start):
        return end
    inside, outside = 0.0, distance_nm(start, end)
    while outside - inside > 0.05:
        half = (inside + outside) / 2
        inside, outside = (half, outside) if area.contains(destination(start, from_deg, half)) else (inside, half)
    return destination(start, from_deg, inside) if inside else start


def after_launch(tf: TaskForce, from_deg: float | None, launch_minutes: int, at: datetime, area: Area | None = None,
                 tick: int = 10) -> tuple[Pos, int]:
    """Where the force is when the last plane of a strike leaves, and in how many minutes, if the crew starts at `at`."""
    if from_deg is None:
        return tf.pos, launch_minutes
    minutes = launch_minutes + (tick if needs_turn(tf, from_deg, at) else 0)
    return run(tf.pos, from_deg, run_speed(tf) * minutes / 60, area), minutes


def launch_place(state: GameState, tf: TaskForce, launch_minutes: int, at: datetime | None = None) -> tuple[Pos, int]:
    """`after_launch` with the wind of the game. `at` is now if not given."""
    return after_launch(tf, wind_from(state, at), launch_minutes, at or state.time, state.area, state.tick_minutes)
