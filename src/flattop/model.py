"""Game state. This is the umpire's truth; never send it to a player client (see `flattop.view`)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Discriminator, Field, Tag, computed_field, model_validator

from flattop.geo import Pos, destination, distance_nm
from flattop.repair import days_out


class Side(StrEnum):
    ALLIED = "allied"
    JAPAN = "japan"

    @property
    def enemy(self) -> Side:
        return Side.JAPAN if self is Side.ALLIED else Side.ALLIED


Role = Literal["fighter", "dive", "torpedo", "search", "level"]
ShipType = Literal["CV", "CVL", "BB", "CA", "CL", "DD", "AP"]


class AircraftType(BaseModel):
    key: str
    name: str
    role: Role
    speed_kn: float
    strike_radius_nm: float = 0
    search_radius_nm: float = 0
    hit_prob: float = 0
    damage: int = 0
    air_combat: float = 1.0


class ShipRatings(BaseModel):
    """What a ship can do. Each ship keeps her own copy, so a later edit to the library changes new games only."""

    aa: int = Field(ge=1, le=10)  # anti-aircraft fire; the group's total sets the flak chance
    capacity: int  # damage that sinks her
    deck_out_at: int | None = None  # damage that closes a flight deck
    hangar: int = 0  # carrier aircraft she can operate (floatplanes on cruisers do not count)
    guns: int = 0  # gun rolls per round in a surface action
    torpedoes: int = 0  # torpedo rolls, once per action
    speed_kn: float  # shown to players; move orders do not enforce it


# For a ship with no class: games saved before the ship library, and scenarios that name no class.
GENERIC_RATINGS: dict[str, ShipRatings] = {
    "CV": ShipRatings(aa=6, capacity=6, deck_out_at=2, hangar=90, guns=1, speed_kn=32),
    "CVL": ShipRatings(aa=4, capacity=3, deck_out_at=1, hangar=37, guns=1, speed_kn=29),
    "BB": ShipRatings(aa=10, capacity=9, guns=6, speed_kn=27),
    "CA": ShipRatings(aa=6, capacity=4, guns=3, torpedoes=1, speed_kn=32),
    "CL": ShipRatings(aa=6, capacity=3, guns=2, torpedoes=1, speed_kn=32),
    "DD": ShipRatings(aa=3, capacity=2, guns=1, torpedoes=2, speed_kn=35),
    "AP": ShipRatings(aa=1, capacity=2, speed_kn=15),
}


Cause = Literal["bomb", "torpedo", "gunfire", "unknown"]


class Hit(BaseModel):
    """One entry in a ship's damage history. `points - patched` is what still counts as damage."""

    time: datetime | None = None  # None: from a game saved before ships had a history
    cause: Cause
    points: int
    repairable: int = 0  # points that damage control at sea can still fix
    patched: int = 0  # points that damage control has fixed


GUNFIRE_POINTS = 1  # damage points for one hit
BOMB_POINTS = 1
TORPEDO_POINTS = 2


class HitReport(BaseModel):
    """A hit in a battle result, before the engine applies it."""

    ship: str
    cause: Cause
    points: int = Field(ge=1)


class Ship(BaseModel):
    name: str
    type: ShipType
    damage: int = 0
    repairable: int = 0  # part of `damage` that damage control at sea can still fix
    radar_nm: float = 0  # range at which her radar finds a surface group; 0 means no radar
    cls: str | None = None  # key in the ship library (`flattop.ships`)
    hull_no: str | None = None
    aa: int | None = Field(default=None, ge=1, le=10)  # scenario override of the class AA rating
    ratings: ShipRatings
    hits: list[Hit] = Field(default_factory=list)  # oldest first

    @model_validator(mode="before")
    @classmethod
    def _fill_older_saves(cls, data: Any) -> Any:
        """Ships saved before the ship library have no ratings, and damage with no history."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if not data.get("ratings") and data.get("type") in GENERIC_RATINGS:
            data["ratings"] = GENERIC_RATINGS[data["type"]].model_copy()
        if data.get("damage") and not data.get("hits"):
            data["hits"] = [Hit(cause="unknown", points=data["damage"], repairable=data.get("repairable", 0))]
        return data

    @property
    def sunk(self) -> bool:
        return self.damage >= self.ratings.capacity

    @property
    def deck_out(self) -> bool:
        at = self.ratings.deck_out_at
        return at is not None and self.damage >= at

    @computed_field
    @property
    def days_out(self) -> int | None:
        """Estimated days out of action after her last hit. None if she is sunk."""
        return None if self.sunk else days_out(self.type, self.hits)

    @computed_field
    @property
    def back_on(self) -> date | None:
        """Estimated return to service. None if she is sunk or unhurt, or if no hit has a time."""
        times = [h.time for h in self.hits if h.time is not None]
        days = self.days_out
        return max(times).date() + timedelta(days=days) if times and days else None


class TaskForce(BaseModel):
    id: str
    side: Side
    name: str
    pos: Pos
    speed_kn: float = 0
    waypoint: Pos | None = None
    objective: Pos | None = None  # scenario mission (e.g. a landing); the bot steers here, players may ignore it
    ships: list[Ship]
    air: dict[str, int] = Field(default_factory=dict)  # ready aircraft by type key
    cap: int = 0  # fighters held for combat air patrol

    @property
    def afloat(self) -> list[Ship]:
        return [s for s in self.ships if not s.sunk]

    @property
    def can_operate_aircraft(self) -> bool:
        return any(s.type in ("CV", "CVL") and not s.deck_out and not s.sunk for s in self.ships)

    @property
    def hangar(self) -> int:
        return sum(s.ratings.hangar for s in self.ships if not s.sunk and not s.deck_out)


class Airbase(BaseModel):
    id: str
    side: Side
    name: str
    pos: Pos
    operational: bool = True
    hangar: int | None = None  # None: no practical limit
    air: dict[str, int] = Field(default_factory=dict)
    cap: int = 0

    @property
    def can_operate_aircraft(self) -> bool:
        return self.operational


class Contact(BaseModel):
    """A side's belief about an enemy group. `target_id` is truth and is stripped from player views."""

    id: str
    side: Side
    target_id: str
    reported_at: datetime
    reported_pos: Pos
    reported_course: float
    reported_speed_kn: float
    error_nm: float
    description: str


class SearchMission(BaseModel):
    id: str
    side: Side
    source_id: str
    aircraft: str
    count: int
    origin: Pos
    bearing_from: float
    bearing_to: float
    radius_nm: float
    launched_at: datetime
    checked: list[str] = Field(default_factory=list)


class StrikeMission(BaseModel):
    id: str
    side: Side
    source_id: str
    contact_id: str
    aircraft: dict[str, int]
    aim: Pos
    launched_at: datetime
    arrive_at: datetime
    return_at: datetime | None = None
    phase: Literal["outbound", "inbound"] = "outbound"


class Engagement(BaseModel):
    """An air attack ready for resolution. Doubles as the tabletop engagement sheet."""

    kind: Literal["air"] = "air"
    id: str
    time: datetime
    pos: Pos
    daylight: bool
    attacker_side: Side
    strike_id: str
    attackers: dict[str, int]
    target_tf: str
    covering_tfs: list[str]
    defender_cap: dict[str, int]  # cap fighters by type over the target
    ships: list[Ship]


class SurfaceAction(BaseModel):
    """A gun and torpedo action between two surface groups, ready for resolution."""

    kind: Literal["surface"] = "surface"
    id: str
    time: datetime
    pos: Pos
    daylight: bool
    tfs: dict[Side, str]
    ships: dict[Side, list[Ship]]
    surprised: list[Side] = Field(default_factory=list)  # sides that did not see the enemy first: no fire in round 1


def _pending_kind(v: Any) -> str:
    """Saved games from before surface actions have air engagements with no `kind`."""
    return v.get("kind", "air") if isinstance(v, dict) else v.kind


Pending = Annotated[
    Annotated[Engagement, Tag("air")] | Annotated[SurfaceAction, Tag("surface")], Discriminator(_pending_kind)
]


def _match_hits(hits: list[HitReport], damage: dict[str, int]) -> tuple[list[HitReport], dict[str, int]]:
    """Fill in whichever of the two is missing. Damage with no hits has an unknown cause."""
    if not hits:
        return [HitReport(ship=n, cause="unknown", points=d) for n, d in damage.items() if d > 0], damage
    totals: dict[str, int] = {}
    for h in hits:
        totals[h.ship] = totals.get(h.ship, 0) + h.points
    if damage:
        for n in sorted(totals.keys() | damage.keys()):
            if totals.get(n, 0) != damage.get(n, 0):
                raise ValueError(f"hits and ship_damage do not agree for {n}")
    return hits, totals


class SurfaceResult(BaseModel):
    ship_damage: dict[Side, dict[str, int]] = Field(default_factory=dict)  # side -> ship name -> damage added
    hits: dict[Side, list[HitReport]] = Field(default_factory=dict)  # the same damage, hit by hit, with causes
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _match(self) -> Self:
        for side in sorted(self.hits.keys() | self.ship_damage.keys()):
            self.hits[side], self.ship_damage[side] = _match_hits(self.hits.get(side, []), self.ship_damage.get(side, {}))
        return self


class EngagementResult(BaseModel):
    attacker_losses: dict[str, int] = Field(default_factory=dict)
    cap_losses: dict[str, int] = Field(default_factory=dict)
    ship_damage: dict[str, int] = Field(default_factory=dict)  # ship name -> damage added
    hits: list[HitReport] = Field(default_factory=list)  # the same damage, hit by hit, with causes
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _match(self) -> Self:
        self.hits, self.ship_damage = _match_hits(self.hits, self.ship_damage)
        return self


EventKind = Literal[
    "dawn",
    "dusk",
    "waypoint",
    "sighting",
    "snooper",  # your group spotted the enemy scout that found it
    "search_returned",
    "strike_launched",
    "strike_missed",
    "attack",
    "engagement_pending",
    "strike_recovered",
    "aircraft_lost",
    "ship_sunk",
    "surface_contact",  # your group found enemy ships by radar or lookouts (private)
    "surface_action",  # a gun and torpedo action; both sides get their own report
    "repaired",  # damage control fixed a hit
]


class Event(BaseModel):
    time: datetime
    kind: EventKind
    visible_to: list[Side]
    text: str
    refs: dict[str, str] = Field(default_factory=dict)  # ids the reader may act on; same visibility as the text


class Front(BaseModel):
    """A weather area: cloud and rain that hide ships from the air. Public to both sides.

    Its centre drifts in a straight line from `pos` at time `at`. Outside `start`..`end` it does not exist.
    """

    id: str
    name: str
    pos: Pos
    at: datetime
    radius_nm: float
    drift_deg: float = 0
    drift_kn: float = 0
    start: datetime | None = None
    end: datetime | None = None
    search_factor: float = Field(0.3, ge=0, le=1)  # multiplies the chance a search sees a group inside
    acquire_nm: float = 10.0  # how close a strike must come to find a group inside

    def centre(self, t: datetime) -> Pos | None:
        if (self.start and t < self.start) or (self.end and t >= self.end):
            return None
        return destination(self.pos, self.drift_deg, self.drift_kn * (t - self.at).total_seconds() / 3600)

    def covers(self, p: Pos, t: datetime) -> bool:
        c = self.centre(t)
        return c is not None and distance_nm(c, p) <= self.radius_nm


class Doctrine(BaseModel):
    """Per-side training and equipment that the scenario can tune."""

    day_lookout_nm: float = 20.0
    night_lookout_nm: float = 5.0
    torpedo_factor: float = Field(1.0, ge=0)  # multiplies the torpedo hit chance
    damage_control_p: float = Field(0.3, ge=0, le=1)  # chance per hour to fix one repairable hit on each ship


def default_doctrine() -> dict[Side, Doctrine]:
    return {
        Side.ALLIED: Doctrine(night_lookout_nm=5.0, torpedo_factor=0.5, damage_control_p=0.35),
        Side.JAPAN: Doctrine(night_lookout_nm=8.0, torpedo_factor=1.0, damage_control_p=0.2),
    }


class Daylight(BaseModel):
    sunrise: time
    sunset: time


class GameState(BaseModel):
    scenario: str
    seed: int
    time: datetime
    end: datetime
    tick: int = 0
    tick_minutes: int = 10
    daylight: Daylight
    aircraft_types: dict[str, AircraftType]
    task_forces: list[TaskForce]
    airbases: list[Airbase]
    contacts: list[Contact] = Field(default_factory=list)
    searches: list[SearchMission] = Field(default_factory=list)
    strikes: list[StrikeMission] = Field(default_factory=list)
    pending: list[Pending] = Field(default_factory=list)
    log: list[Event] = Field(default_factory=list)
    weather: list[Front] = Field(default_factory=list)
    doctrine: dict[Side, Doctrine] = Field(default_factory=default_doctrine)
    # Umpire-only memory of surface contact, keyed "<observer tf>|<target tf>" and "<tf>|<tf>" (sorted pair).
    surface_seen: dict[str, datetime] = Field(default_factory=dict)
    surface_fought: dict[str, datetime] = Field(default_factory=dict)
    start_air: dict[Side, dict[str, int]] = Field(default_factory=dict)  # aircraft at the start; empty in older games
    # Per-side counters: a shared counter would let a player infer enemy activity from gaps in their own ids.
    next_id: dict[str, int] = Field(default_factory=dict)

    def new_id(self, prefix: str, side: Side | None = None) -> str:
        """`side=None` is for umpire-only objects (engagements)."""
        key = side.value if side else "umpire"
        i = self.next_id.get(key, 0) + 1
        self.next_id[key] = i
        return f"{key[0].upper()}-{prefix}{i}"

    def is_day(self, t: datetime | None = None) -> bool:
        tod = (t or self.time).time()
        return self.daylight.sunrise <= tod < self.daylight.sunset

    def front_over(self, p: Pos) -> Front | None:
        """The thickest active weather over `p` (lowest search factor), if any."""
        over = [f for f in self.weather if f.covers(p, self.time)]
        return min(over, key=lambda f: f.search_factor) if over else None

    def tf(self, id_: str) -> TaskForce | None:
        return next((t for t in self.task_forces if t.id == id_), None)

    def unit(self, id_: str) -> TaskForce | Airbase | None:
        return self.tf(id_) or next((b for b in self.airbases if b.id == id_), None)
