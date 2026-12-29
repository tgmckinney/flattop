"""The places of the Pacific war, in `data/places.json`, and words for a position.

Reference data: it says nothing about any game. `kinds` describes a place during the war as a whole.
"""

from __future__ import annotations

from functools import cache
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

from flattop.geo import Pos, bearing_deg, compass, distance_nm

NEAR_NM = 5  # closer than this is "near" a place
FAR_NM = 200  # farther than this, no place helps
STEP_NM = 5

Kind = Literal["airfield", "port", "anchorage", "town", "island", "water"]


class Place(BaseModel):
    id: str
    name: str  # in Allied use in 1942
    modern: str | None = None  # only where it differs
    pos: Pos
    kinds: list[Kind] = Field(min_length=1)
    rank: Literal[1, 2, 3]  # 1 major, 2 important, 3 local
    wide: bool = False  # a large island: a distance from its middle would mislead, so reports do not use it


class SourcedPlace(Place):
    source: str  # where the position was checked


@cache
def places() -> tuple[SourcedPlace, ...]:
    text = files("flattop.data").joinpath("places.json").read_text(encoding="utf-8")
    return TypeAdapter(tuple[SourcedPlace, ...]).validate_json(text)


@cache
def _landmarks() -> tuple[SourcedPlace, ...]:
    return tuple(p for p in places() if p.rank <= 2 and not p.wide and "water" not in p.kinds)


def near(p: Pos) -> str | None:
    """Where `p` is in relation to the nearest landmark, such as "60 nm north-east of Tulagi"."""
    nm, place = min(((distance_nm(x.pos, p), x) for x in _landmarks()), key=lambda c: c[0])
    if nm > FAR_NM:
        return None
    if nm < NEAR_NM:
        return f"near {place.name}"
    return f"{STEP_NM * round(nm / STEP_NM)} nm {compass(bearing_deg(place.pos, p))} of {place.name}"


def where_words(p: Pos) -> str:
    """`near`, ready to follow the coordinates in a report."""
    words = near(p)
    return f", {words}" if words else ""
