"""The ship library: classes with ratings and outlines, in `data/ship_classes.json`.

An outline is an SVG path in metres: stern at x = 0, waterline at y = 0, bow to the right.
"""

from __future__ import annotations

from functools import cache
from importlib.resources import files

from pydantic import BaseModel, TypeAdapter

from flattop.model import GameState, ShipRatings, ShipType, Side


class Outline(BaseModel):
    name: str
    type: ShipType
    length_m: float
    outline: str


class ShipClass(ShipRatings, Outline):
    side: Side


# Drawing and name for a ship with no class, by type.
GENERIC: dict[ShipType, tuple[str, str]] = {
    "CV": ("Fleet carrier", "yorktown"),
    "CVL": ("Light carrier", "ryujo"),
    "BB": ("Battleship", "north_carolina"),
    "CA": ("Heavy cruiser", "portland"),
    "CL": ("Light cruiser", "atlanta"),
    "DD": ("Destroyer", "benham"),
    "AP": ("Transport", "maru"),
}


@cache
def ship_classes() -> dict[str, ShipClass]:
    text = files("flattop.data").joinpath("ship_classes.json").read_text(encoding="utf-8")
    return TypeAdapter(dict[str, ShipClass]).validate_json(text)


def outlines() -> dict[str, Outline]:
    """Drawings by class key, plus one per ship type for ships with no class."""
    lib = ship_classes()
    out = {k: Outline(**c.model_dump(include=set(Outline.model_fields))) for k, c in lib.items()}
    for type_, (name, key) in GENERIC.items():
        out[type_] = out[key].model_copy(update={"name": name})
    return out


def rate_ships(state: GameState) -> None:
    """Copy each ship's ratings from her class, with the scenario's AA override."""
    lib = ship_classes()
    for ship in (s for tf in state.task_forces for s in tf.ships):
        if ship.cls is not None:
            if ship.cls not in lib:
                raise ValueError(f"{ship.name}: no ship class {ship.cls!r}")
            ship.ratings = ShipRatings(**lib[ship.cls].model_dump(include=set(ShipRatings.model_fields)))
        if ship.aa is not None:
            ship.ratings.aa = ship.aa
