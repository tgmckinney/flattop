"""Game state. This is the umpire's truth; never send it to a player client (see `flattop.view`)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Discriminator, Field, Tag, computed_field, model_validator

from flattop.geo import Area, Pos, destination, distance_nm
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


EventKind = Literal[
    "dawn",
    "dusk",
    "waypoint",
    "left_area",  # your group crossed the edge of the game area, outward (private)
    "sighting",
    "snooper",  # your group spotted the enemy scout that found it
    "search_returned",
    "strike_launched",
    "into_wind",  # your group leaves its course to launch a strike (private)
    "strike_missed",
    "attack",
    "engagement_pending",
    "strike_recovered",
    "aircraft_lost",
    "ship_sunk",
    "unload_started",  # transports: after an hour at anchor (private, like the next two)
    "unload_stopped",
    "unload_done",
    "surface_contact",  # your group found enemy ships by radar or lookouts (private)
    "surface_action",  # a gun and torpedo action; both sides get their own report
    "repaired",  # damage control fixed a hit
    "strike_ready",  # on deck, waiting for your order (private, as are the next three)
    "strike_waiting",  # armed, but something holds it back
    "deck_warning",  # planes are due and the deck will be closed
    "aircraft_ditched",
]

Planes = dict[str, int]  # aircraft by type key; no zero entries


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


EnteredCause = Literal["bomb", "torpedo", "gunfire", "unknown"]  # what a battle result can say
Cause = Literal[EnteredCause, "fire"]  # fire: planes caught aboard; only the engine adds it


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
    cause: EnteredCause
    points: int = Field(ge=1)


class Landed(BaseModel):
    """Planes on the flight deck that take on fuel after landing."""

    aircraft: Planes
    ready_at: datetime


class Patrol(BaseModel):
    aircraft: Planes
    up_since: datetime


class Returning(BaseModel):
    """Planes over the ship that wait to land."""

    aircraft: Planes
    label: str  # "Strike A-K1"
    kind: Literal["strike", "search", "patrol"]
    circled: int = 0  # minutes in the air with the deck closed


class StrikePrep(BaseModel):
    """One carrier's part of a strike that has not left yet."""

    id: str  # shared by every carrier in the strike; becomes the mission id
    aircraft: Planes  # still aboard for this strike, on deck or below
    up: Planes = Field(default_factory=dict)  # the part of `aircraft` that is on deck
    contact_id: str | None = None
    aim: Pos | None = None  # a point on the map, in place of a contact
    when: Literal["launch", "deck", "below"] = "launch"
    armed_at: datetime
    ready_at: datetime | None = None  # when every plane of this part was on deck
    launching: bool = False
    clearing: bool = False  # on the way down
    standing_down: bool = False
    told: str | None = None  # why it waits, as last told to the player
    stand_down_at: datetime | None = None  # planes are unarmed at this time; set when all are below


class Target(BaseModel):
    """What a strike flies to: a contact, or a point on the map."""

    contact_id: str | None = None
    aim: Pos | None = None


class ScoutPrep(BaseModel):
    """Scouts that wait for the deck."""

    aircraft: str
    count: int
    up: int = 0  # in the air already
    bearing_from: float
    bearing_to: float
    radius_nm: float


class Block(BaseModel):
    """One bar on the deck schedule."""

    lane: Literal["strike", "scouts", "patrol", "deck"]
    kind: Literal["arm", "up", "ready", "turn", "launch", "down", "flying", "circle", "land", "refuel", "strike", "open"]
    start: datetime
    end: datetime
    planes: int = 0


class Deck(BaseModel):
    below: Planes = Field(default_factory=dict)  # in the hangar, fueled, not armed
    strike: StrikePrep | None = None
    landed: list[Landed] = Field(default_factory=list)
    patrols: list[Patrol] = Field(default_factory=list)
    want_patrol: int = 0
    returning: list[Returning] = Field(default_factory=list)
    scouts: list[ScoutPrep] = Field(default_factory=list)
    landings_first: bool = False
    recent: list[Block] = Field(default_factory=list)  # the last 30 minutes of work
    warned: list[str] = Field(default_factory=list)  # planes due soon that the player was warned about

    @property
    def aboard(self) -> Planes:
        return add_planes(self.below, self.strike.aircraft if self.strike else {}, *(x.aircraft for x in self.landed),
                          *({q.aircraft: q.count - q.up} for q in self.scouts))

    @property
    def in_air(self) -> Planes:
        """Patrols, scouts that form up, and planes that wait to land. Strikes and searches have their own missions."""
        return add_planes(*(p.aircraft for p in self.patrols), *(r.aircraft for r in self.returning),
                          *({q.aircraft: q.up} for q in self.scouts))


def add_planes(*groups: Planes) -> Planes:
    out: Planes = {}
    for g in groups:
        for k, n in g.items():
            if n:
                out[k] = out.get(k, 0) + n
    return out


def take_planes(pool: Planes, take: Planes) -> None:
    """Remove `take` from `pool` in place, and drop types that run out."""
    for k, n in take.items():
        left = pool.get(k, 0) - n
        assert left >= 0, f"{k}: {n} wanted, {pool.get(k, 0)} there"
        if left:
            pool[k] = left
        else:
            pool.pop(k, None)


def share_planes(n: int, weights: list[int]) -> list[int]:
    """Split `n` by weight: largest remainder first, ties to the first."""
    total = sum(weights) or len(weights)
    weights = weights if sum(weights) else [1] * len(weights)
    out = [n * w // total for w in weights]
    order = sorted(range(len(weights)), key=lambda i: (-(n * weights[i] % total), i))
    for i in order[: n - sum(out)]:
        out[i] += 1
    return out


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
    deck: Deck | None = None  # carriers only
    loads: int = 0  # transports only: loads put ashore (`flattop.landing`)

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


class Landing(BaseModel):
    """A force with transports, at anchor at its objective."""

    anchored_at: datetime
    next_load_at: datetime


class Upwind(BaseModel):
    """The last step in which a force ran into the wind to launch a strike."""

    deg: float
    speed_kn: float
    turning: bool  # the turn: no plane leaves yet
    until: datetime  # the end of that step


class TaskForce(BaseModel):
    id: str
    side: Side
    name: str
    pos: Pos
    speed_kn: float = 0
    waypoint: Pos | None = None  # where it goes
    route: list[Pos] = Field(default_factory=list)  # the turns on the way there by sea, then `waypoint`
    objective: Pos | None = None  # scenario mission (e.g. a landing); transports unload here; the bot steers here
    landing: Landing | None = None  # while it is at anchor there
    upwind: Upwind | None = None
    ships: list[Ship]
    air: Planes = Field(default_factory=dict)  # floatplanes that ride on cruisers; carrier aircraft are on `Ship.deck`
    cap: int = 0  # only in games saved before carriers had decks
    forming: dict[str, dict[str, Planes]] = Field(default_factory=dict)  # strike id -> ship -> planes up, forming
    forming_to: dict[str, Target] = Field(default_factory=dict)  # strike id -> where it goes

    @property
    def afloat(self) -> list[Ship]:
        return [s for s in self.ships if not s.sunk]

    @property
    def carriers(self) -> list[Ship]:
        return [s for s in self.ships if s.type in ("CV", "CVL") and not s.sunk]

    @property
    def aboard(self) -> Planes:
        return add_planes(self.air, *(s.deck.aboard for s in self.carriers if s.deck))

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
    ship: str | None = None  # home carrier; None for floatplanes and bases
    checked: list[str] = Field(default_factory=list)


class StrikeMission(BaseModel):
    id: str
    side: Side
    source_id: str
    contact_id: str | None = None  # None: sent to a point on the map
    aircraft: Planes
    parts: dict[str, Planes] = Field(default_factory=dict)  # the same planes by home carrier; empty for a base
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


class Event(BaseModel):
    time: datetime
    kind: EventKind
    visible_to: list[Side]
    text: str
    refs: dict[str, str] = Field(default_factory=dict)  # ids the reader may act on; same visibility as the text
    # What a report says, for the replay to put in a viewer's words. Only what the readers know already.
    facts: dict[str, str] = Field(default_factory=dict)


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


class WindShift(BaseModel):
    """From this time the wind blows from this direction."""

    at: datetime
    from_deg: float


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


class LandingTarget(BaseModel):
    """A place where an attacker can land in open play."""

    key: str
    name: str
    pos: Pos  # in water
    load_points: int = Field(3, ge=1, le=9)  # the attacker's points for each load put ashore here


class OpenRecord(BaseModel):
    """What the players of an open play game chose. Umpire's truth until the game ends."""

    attacker: Side  # public
    targets: list[LandingTarget]  # public
    objective: str  # name of the real target
    extras: dict[Side, list[str]]  # names of what each side bought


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
    wind: list[WindShift] = Field(default_factory=list)  # oldest first; the later ones are secret. Empty: no wind (older games)
    usual_wind: float | None = None  # where the wind usually blows from
    keep_score: bool = False  # points and a winner at the end (`flattop.score`)
    head_start: dict[Side, int] = Field(default_factory=dict)  # points before the first shot, to even the sides
    area: Area | None = None  # where the scenario takes place; None in older games
    doctrine: dict[Side, Doctrine] = Field(default_factory=default_doctrine)
    # Umpire-only memory of surface contact, keyed "<observer tf>|<target tf>" and "<tf>|<tf>" (sorted pair).
    surface_seen: dict[str, datetime] = Field(default_factory=dict)
    surface_fought: dict[str, datetime] = Field(default_factory=dict)
    start_air: dict[Side, dict[str, int]] = Field(default_factory=dict)  # aircraft at the start; empty in older games
    open: OpenRecord | None = None  # open play only
    # Per-side counters: a shared counter would let a player infer enemy activity from gaps in their own ids.
    next_id: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _planes_to_carriers(self) -> Self:
        """Games saved before carriers had decks keep one pool of aircraft for each task force."""
        for tf in self.task_forces:
            carriers = tf.carriers
            if carriers and all(c.deck is None for c in carriers):
                weights = [c.ratings.hangar for c in carriers]
                decks = [Deck() for _ in carriers]
                for k in [k for k in sorted(tf.air) if self.needs_deck(k)]:
                    for d, n in zip(decks, share_planes(tf.air.pop(k), weights), strict=True):
                        if n:
                            d.below[k] = n
                up: list[Planes] = [{} for _ in carriers]
                fighters = [k for k in sorted(add_planes(*(d.below for d in decks))) if self.aircraft_types[k].role == "fighter"]
                for _ in range(tf.cap):
                    k = next(k for k in fighters if any(d.below.get(k) for d in decks))
                    i = max(range(len(decks)), key=lambda i: (decks[i].below.get(k, 0), -i))
                    take_planes(decks[i].below, {k: 1})
                    up[i] = add_planes(up[i], {k: 1})
                tf.cap = 0
                for c, d, p in zip(carriers, decks, up, strict=True):
                    if p:
                        d.patrols, d.want_patrol = [Patrol(aircraft=p, up_since=self.time)], sum(p.values())
                    c.deck = d
                for m in self.strikes:
                    if m.source_id == tf.id and not m.parts:
                        for k, n in m.aircraft.items():
                            for c, x in zip(carriers, share_planes(n, weights), strict=True):
                                if x:
                                    m.parts.setdefault(c.name, {})[k] = x
                for q in self.searches:
                    if q.source_id == tf.id and q.ship is None and self.needs_deck(q.aircraft):
                        q.ship = carriers[0].name
        for s in (s for t in self.task_forces for s in t.ships if s.deck is None and s.type in ("CV", "CVL")):
            s.deck = Deck()
        return self

    def needs_deck(self, key: str) -> bool:
        """Search types are floatplanes or flying boats, so they use no flight deck."""
        return self.aircraft_types[key].role != "search"

    def new_id(self, prefix: str, side: Side | None = None) -> str:
        """`side=None` is for umpire-only objects (engagements)."""
        key = side.value if side else "umpire"
        i = self.next_id.get(key, 0) + 1
        self.next_id[key] = i
        return f"{key[0].upper()}-{prefix}{i}"

    def is_day(self, t: datetime | None = None) -> bool:
        tod = (t or self.time).time()
        return self.daylight.sunrise <= tod < self.daylight.sunset

    def front_over(self, p: Pos, t: datetime | None = None) -> Front | None:
        """The thickest active weather over `p` (lowest search factor), if any."""
        over = [f for f in self.weather if f.covers(p, t or self.time)]
        return min(over, key=lambda f: f.search_factor) if over else None

    def tf(self, id_: str) -> TaskForce | None:
        return next((t for t in self.task_forces if t.id == id_), None)

    def unit(self, id_: str) -> TaskForce | Airbase | None:
        return self.tf(id_) or next((b for b in self.airbases if b.id == id_), None)
