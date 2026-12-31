"""Generated weather: random fronts for a scenario, from a seed. Same state and seed give the same fronts."""

from __future__ import annotations

import random
from datetime import timedelta

from flattop.geo import Area, Pos, bearing_deg, compass, wrap_lon
from flattop.model import Front, GameState

FRONTS_PER_DAY = 3.0
THICK_RADIUS_NM = 90  # fronts this large are thick cloud; smaller ones are squalls


def play_area(state: GameState, margin_deg: float = 1.0) -> Area:
    """The box around every task force and airbase, plus `margin_deg` on each side."""
    pts = [u.pos for u in [*state.task_forces, *state.airbases]]
    lons = [p.lon for p in pts]
    if max(lons) - min(lons) > 180:  # the short way round crosses the 180° line
        lons = [x % 360 for x in lons]
    return Area(south=min(p.lat for p in pts) - margin_deg, north=max(p.lat for p in pts) + margin_deg,
                west=wrap_lon(min(lons) - margin_deg), east=wrap_lon(max(lons) + margin_deg))


def generate_weather(
    state: GameState,
    seed: int,
    *,
    area: Area | None = None,
    prevailing_deg: float | None = None,
    fronts_per_day: float = FRONTS_PER_DAY,
) -> list[Front]:
    """Random fronts across the scenario's time span.

    Each front starts at a random point in `area` (default: `play_area`), at a random time between the
    scenario start and 6 hours before its end, and lasts 12-36 hours. Fronts drift on the prevailing
    direction (if not given: with the usual wind, or random) plus or minus 40 degrees, at 3-10 knots.
    """
    rng = random.Random(f"weather:{seed}")
    area = area or play_area(state)
    drawn = rng.uniform(0, 360)  # always, so that a given direction does not move the fronts
    with_wind = None if state.usual_wind is None else (state.usual_wind + 180) % 360
    prevailing = next((d for d in (prevailing_deg, with_wind) if d is not None), drawn)
    span_h = (state.end - state.time).total_seconds() / 3600
    count = max(1, round(fronts_per_day * span_h / 24))
    east = area.east if area.east > area.west else area.east + 360
    fronts: list[Front] = []
    for i in range(count):
        start = state.time + timedelta(hours=round(rng.uniform(-12, max(0.0, span_h - 6))))
        end = start + timedelta(hours=round(rng.uniform(12, 36)))
        start = max(start, state.time)
        end = max(end, start + timedelta(hours=6))  # a front that began before the scenario still lasts a while
        pos = Pos(lat=round(rng.uniform(area.south, area.north), 2), lon=wrap_lon(round(rng.uniform(area.west, east), 2)))
        radius = round(rng.uniform(40, 120))
        thick = radius >= THICK_RADIUS_NM
        c = area.centre
        where = "centre" if abs(pos.lat - c.lat) + abs(wrap_lon(pos.lon - c.lon)) < 0.5 else compass(bearing_deg(c, pos))
        fronts.append(Front(
            id=f"R{i + 1}",
            name=f"{'Front' if thick else 'Squalls'} {i + 1} ({where})",
            pos=pos, at=start, radius_nm=radius,
            drift_deg=round((prevailing + rng.uniform(-40, 40)) % 360), drift_kn=round(rng.uniform(3, 10)),
            start=start if start > state.time else None, end=end if end < state.end else None,
            search_factor=0.3 if thick else 0.5, acquire_nm=10 if thick else 15,
        ))
    return fronts
