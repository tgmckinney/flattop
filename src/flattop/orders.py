"""Player orders for one phase. All validation happens in `flattop.engine` against current state."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from flattop.geo import Pos

Planned = dict[str, Annotated[int, Field(ge=0)]]  # aircraft type -> count
# Any number of degrees: 360 is 0 and -20 is 340. The second % is for a tiny negative number, which the first makes 360.
Bearing = Annotated[float, Field(allow_inf_nan=False), AfterValidator(lambda b: b % 360 % 360)]


class MoveOrder(BaseModel):
    tf_id: str
    waypoint: Pos | None
    speed_kn: float = Field(ge=0, le=32)


class CapOrder(BaseModel):
    unit_id: str
    ship: str | None = None  # the carrier; None for a base
    fighters: int = Field(ge=0)


class SearchOrder(BaseModel):
    source_id: str
    aircraft: str
    count: int = Field(gt=0)
    bearing_from: Bearing
    bearing_to: Bearing
    radius_nm: float | None = Field(default=None, gt=0)
    ship: str | None = None  # the carrier, for carrier aircraft


class StrikeOrder(BaseModel):
    source_id: str
    parts: dict[str, Planned] = Field(default_factory=dict)  # by carrier, for a task force
    aircraft: Planned = Field(default_factory=dict)  # for a base
    contact_id: str | None = None
    aim: Pos | None = None  # a point on the map, in place of a contact
    when: Literal["launch", "deck", "below"] = "launch"  # what to do when the planes are armed


class DeckOrder(BaseModel):
    tf_id: str
    ship: str
    action: Literal["launch_now", "clear", "stand_down", "strike_first", "landings_first", "retarget"]
    contact_id: str | None = None  # retarget only, as are the next two
    aim: Pos | None = None
    when: Literal["launch", "deck", "below"] | None = None


class Orders(BaseModel):
    moves: list[MoveOrder] = Field(default_factory=list)
    cap: list[CapOrder] = Field(default_factory=list)
    decks: list[DeckOrder] = Field(default_factory=list)
    searches: list[SearchOrder] = Field(default_factory=list)
    strikes: list[StrikeOrder] = Field(default_factory=list)


class OrderError(ValueError):
    pass
