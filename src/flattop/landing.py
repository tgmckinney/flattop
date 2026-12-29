"""Transports that unload at the objective of their force. The engine does the work; the rules are here."""

from __future__ import annotations

from datetime import datetime, timedelta

from flattop.geo import distance_nm
from flattop.model import Ship, TaskForce

LOADS = 8  # for each transport
LAND_NM = 5.0  # how close to the objective a force must stop
ANCHOR = timedelta(hours=1)
LOAD_TIME = timedelta(hours=1)


def to_land(tf: TaskForce) -> list[Ship]:
    """Transports with something left to put ashore."""
    return [s for s in tf.afloat if s.type == "AP" and s.loads < LOADS]


def at_objective(tf: TaskForce) -> bool:
    """Stopped at the objective."""
    stopped = tf.waypoint is None or tf.speed_kn == 0
    return tf.objective is not None and stopped and distance_nm(tf.pos, tf.objective) <= LAND_NM


def unloading(tf: TaskForce, now: datetime) -> bool:
    return tf.landing is not None and now >= tf.landing.anchored_at + ANCHOR and bool(to_land(tf))


def hours_left(tf: TaskForce, now: datetime) -> float:
    """Hours until all is ashore, for a force that is anchored."""
    left = max((LOADS - s.loads for s in to_land(tf)), default=0)
    if tf.landing is None or not left:
        return 0
    return (tf.landing.next_load_at - now + (left - 1) * LOAD_TIME).total_seconds() / 3600
