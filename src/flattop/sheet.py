"""Tabletop engagement sheet: everything needed to fight an engagement off-screen."""

from __future__ import annotations

from pydantic import BaseModel

from flattop import deck
from flattop.geo import fmt_pos
from flattop.model import (
    BOMB_POINTS,
    GUNFIRE_POINTS,
    TORPEDO_POINTS,
    AircraftType,
    Cause,
    Doctrine,
    Engagement,
    Ship,
    Side,
    SurfaceAction,
)


def _worth(t: AircraftType) -> str:
    return f", {t.damage} point{'s' if t.damage > 1 else ''} for each hit" if t.damage else ""


def points_per_hit(e: Engagement | SurfaceAction, types: dict[str, AircraftType]) -> dict[Cause, int]:
    """Damage points for one hit, by the causes this battle can have."""
    if isinstance(e, SurfaceAction):
        return {"gunfire": GUNFIRE_POINTS, "torpedo": TORPEDO_POINTS}
    torpedo = {types[k].damage for k in e.attackers if types[k].role == "torpedo"}
    bomb = {types[k].damage for k in e.attackers if types[k].role != "torpedo" and types[k].damage}
    return {"bomb": max(bomb, default=BOMB_POINTS), "torpedo": max(torpedo, default=TORPEDO_POINTS)}


class Caught(BaseModel):
    """Planes that burn when their carrier is hit, and what they do to the points of a hit."""

    ship: str
    on_deck: int
    bomb_factor: float
    armed_below: int | None = None  # None: the reader may not know
    torpedo_factor: float | None = None


def _factor(planes: int, ship: Ship) -> float:
    return round(1 + min(planes, deck.limit(ship)) / deck.limit(ship), 2)


def planes_caught(e: Engagement, viewer: Side | None = None) -> list[Caught]:
    """One row for each carrier. `viewer` is a player who may not know what is below on the enemy's decks."""
    hidden = viewer is e.attacker_side
    rows = []
    for s in e.ships:
        if s.deck is None or s.type not in deck.LIMIT:
            continue
        up, armed = deck.caught(s)
        rows.append(Caught(ship=s.name, on_deck=up, bomb_factor=_factor(up, s), armed_below=None if hidden else armed,
                           torpedo_factor=None if hidden else _factor(armed, s)))
    return rows


def _caught_table(rows: list[Caught]) -> list[str]:
    if not rows:
        return []
    below = rows[0].armed_below is not None
    return [
        "",
        "## Planes caught aboard",
        "| Carrier | On deck | Bomb points × |" + (" Armed below | Torpedo points × |" if below else ""),
        "|---|---|---|" + ("---|---|" if below else ""),
        *[f"| {r.ship} | {r.on_deck} | {r.bomb_factor:.2f} |" + (f" {r.armed_below} | {r.torpedo_factor:.2f} |" if below else "")
          for r in rows],
        "",
        "Enter the hits as you rolled them. The game adds the fire damage.",
    ]


def engagement_sheet(e: Engagement, types: dict[str, AircraftType], *, viewer: Side | None = None) -> str:
    lines = [
        f"# Engagement {e.id}",
        "",
        f"- Time: {e.time:%d %b %Y %H:%M} ({'day' if e.daylight else 'night'})",
        f"- Position: {fmt_pos(e.pos)}",
        f"- Attacker: {e.attacker_side} (strike {e.strike_id})",
        "",
        "## Attacking aircraft",
        *[f"- {n} × {types[k].name} ({types[k].role}){_worth(types[k])}" for k, n in sorted(e.attackers.items()) if n],
        "",
        "## Defending CAP",
        *([f"- {n} × {types[k].name}" for k, n in sorted(e.defender_cap.items()) if n] or ["- none"]),
        "",
        "## Ships",
        "| Ship | Type | Damage | Capacity | AA |",
        "|---|---|---|---|---|",
        *[f"| {s.name} | {s.type} | {s.damage} | {s.ratings.capacity} | {s.ratings.aa} |"
          for s in e.ships],
        *_caught_table(planes_caught(e, viewer)),
        "",
        "Return result as EngagementResult JSON: attacker_losses, cap_losses, hits (a list of ship, cause, points).",
        "Cause is bomb or torpedo.",
    ]
    return "\n".join(lines)


def surface_sheet(a: SurfaceAction, doctrine: dict[Side, Doctrine]) -> str:
    lines = [
        f"# Surface action {a.id}",
        "",
        f"- Time: {a.time:%d %b %Y %H:%M} ({'day' if a.daylight else 'night'})",
        f"- Position: {fmt_pos(a.pos)}",
        f"- Surprised (no fire in the first round): {', '.join(a.surprised) or 'neither side'}",
    ]
    for side in sorted(a.ships):
        lines += [
            "",
            f"## {side} ({a.tfs[side]}), torpedo factor {doctrine[side].torpedo_factor}",
            "| Ship | Type | Damage | Capacity | Guns | Torpedoes | Radar nm |",
            "|---|---|---|---|---|---|---|",
            *[f"| {s.name} | {s.type} | {s.damage} | {s.ratings.capacity} | {s.ratings.guns} "
              f"| {s.ratings.torpedoes} | {s.radar_nm:g} |" for s in a.ships[side]],
        ]
    lines += ["", "Return result as SurfaceResult JSON: hits by side (a list of ship, cause, points).",
              f"Cause is gunfire or torpedo. A gunfire hit is {GUNFIRE_POINTS} point. A torpedo hit is {TORPEDO_POINTS} points."]
    return "\n".join(lines)
