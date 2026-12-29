"""Great-circle helpers. Positions are (lat, lon) in decimal degrees; distances in nautical miles."""

from __future__ import annotations

import math
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

EARTH_RADIUS_NM = 3440.065
COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")


class Pos(BaseModel):
    model_config = ConfigDict(frozen=True)

    lat: float
    lon: float


def wrap_lon(lon: float) -> float:
    """The same meridian, from -180 to 180."""
    return lon if -180 <= lon <= 180 else (lon + 180) % 360 - 180


class Area(BaseModel):
    """A box of latitude and longitude. One with `west` greater than `east` crosses the 180° line."""

    model_config = ConfigDict(frozen=True)

    south: float = Field(ge=-85, le=85)
    north: float = Field(ge=-85, le=85)
    west: float = Field(ge=-180, le=180)
    east: float = Field(ge=-180, le=180)

    @model_validator(mode="after")
    def _has_size(self) -> Self:
        if self.south >= self.north or self.west == self.east:
            raise ValueError("The area must have a height and a width.")
        return self

    @property
    def width(self) -> float:
        """Degrees of longitude from `west` to `east`."""
        return self.east - self.west if self.east > self.west else self.east - self.west + 360

    @property
    def centre(self) -> Pos:
        return Pos(lat=(self.south + self.north) / 2, lon=wrap_lon((self.west + self.west + self.width) / 2))

    def _past(self, p: Pos) -> tuple[float, float]:
        """Degrees that `p` is outside to the west and to the east. One of them is 0; both are 0 for a point inside."""
        off = (p.lon - self.west) % 360
        if off <= self.width or p.lon == self.east:
            return 0, 0
        return (360 - off, 0) if 360 - off < off - self.width else (0, off - self.width)

    def contains(self, p: Pos) -> bool:
        return self.south <= p.lat <= self.north and self._past(p) == (0, 0)

    def clamp(self, p: Pos) -> Pos:
        """The point of the box nearest to `p` in latitude and in longitude."""
        west, east = self._past(p)
        return Pos(lat=min(max(p.lat, self.south), self.north), lon=self.west if west else self.east if east else p.lon)

    def shrunk(self, deg: float) -> Area:
        return Area(south=self.south + deg, north=self.north - deg, west=wrap_lon(self.west + deg), east=wrap_lon(self.east - deg))


def distance_nm(a: Pos, b: Pos) -> float:
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp = p2 - p1
    dl = math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_NM * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(a: Pos, b: Pos) -> float:
    """Initial true bearing from a to b, 0-360."""
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dl = math.radians(b.lon - a.lon)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(x, y)) % 360


def destination(a: Pos, bearing: float, dist_nm: float) -> Pos:
    d = dist_nm / EARTH_RADIUS_NM
    b = math.radians(bearing)
    p1, l1 = math.radians(a.lat), math.radians(a.lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return Pos(lat=math.degrees(p2), lon=(math.degrees(l2) + 540) % 360 - 180)


def in_sector(bearing: float, start: float, end: float) -> bool:
    """True if bearing lies in the clockwise sector start->end."""
    return (bearing - start) % 360 <= sector_width(start, end)


def sector_width(start: float, end: float) -> float:
    w = (end - start) % 360
    return 360.0 if w == 0 else w


def compass(bearing: float) -> str:
    """The nearest of the eight compass points."""
    return COMPASS[round(bearing / 45) % 8]


def fmt_pos(p: Pos) -> str:
    ns = "S" if p.lat < 0 else "N"
    ew = "W" if p.lon < 0 else "E"
    return f"{abs(p.lat):.1f}°{ns} {abs(p.lon):.1f}°{ew}"
