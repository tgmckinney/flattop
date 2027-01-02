"""A finished game as its replay shows it: what each side saw at each moment, and where every group really was.

A side's part of a moment comes only from `flattop.view`, so it holds no more than the player had.
"""

from __future__ import annotations

from collections.abc import Callable
from collections.abc import Set as AbstractSet
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from flattop.geo import Area, Pos, bearing_deg, destination, distance_nm
from flattop.model import Event, GameState, Side, StrikeMission, TaskForce
from flattop.view import WeatherView, WindView, view, weather_now, wind_now

MAX_SHOTS = 200


class Group(BaseModel):
    id: str
    name: str
    pos: Pos
    carriers: bool
    afloat: bool


class Sighted(BaseModel):
    """An enemy group as one side believes it to be."""

    id: str
    pos: Pos
    uncertainty_nm: float
    age_minutes: int
    description: str


class Flight(BaseModel):
    id: str
    by: str
    pos: Pos
    to: Pos
    planes: int
    outbound: bool


class Arc(BaseModel):
    origin: Pos
    bearing_from: float
    bearing_to: float
    radius_nm: float


class SideMoment(BaseModel):
    groups: list[Group]
    contacts: list[Sighted]
    flights: list[Flight]
    arcs: list[Arc]


class Moment(BaseModel):
    tick: int
    time: datetime
    is_day: bool
    sides: dict[Side, SideMoment]
    about: dict[str, str]  # contact id -> the group it is about: the truth that no side had
    weather: list[WeatherView]
    wind: WindView | None = None


class Report(BaseModel):
    time: datetime
    sides: list[Side]
    kind: str
    text: str


class Base(BaseModel):
    name: str
    side: Side
    pos: Pos


class ReplayInfo(BaseModel):
    scenario: str
    start: datetime
    end: datetime
    from_start: bool  # false for a game that began before games were recorded
    area: Area | None
    bases: list[Base]
    reports: list[Report]


class Shot(BaseModel):
    """A picture that the user prepared: what to show, and when."""

    name: str = Field(min_length=1, max_length=80)
    time: datetime
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-360, le=360)
    zoom: float = Field(ge=0, le=24)
    layout: Literal["both", "truth", "allied", "japan", "true"]
    format: Literal["wide", "tall"]
    true_positions: bool
    searches: bool = True  # shots from before these two buttons had the searches and no key
    legend: bool = False



class ShotList(BaseModel):
    """The shots of a game. `version` goes up with each change; a change must name the version that it is based on."""

    version: int = Field(default=0, ge=0)
    shots: list[Shot] = Field(default=[], max_length=MAX_SHOTS)


# --- moments -------------------------------------------------------------------------------------


def _between(a: Pos, b: Pos, share: float) -> Pos:
    share = min(1.0, max(0.0, share))
    return b if share == 1 else destination(a, bearing_deg(a, b), distance_nm(a, b) * share)


def _share(t: datetime, start: datetime, end: datetime) -> float:
    return (t - start) / (end - start) if end > start else 1.0


def _flight(state: GameState, m: StrikeMission, launched_from: Callable[[StrikeMission], Pos]) -> Flight:
    src = state.unit(m.source_id)
    if m.phase == "outbound":
        pos, to = _between(launched_from(m), m.aim, _share(state.time, m.launched_at, m.arrive_at)), m.aim
    else:
        to = src.pos if src else m.aim
        pos = _between(m.aim, to, _share(state.time, m.arrive_at, m.return_at)) if m.return_at else m.aim
    return Flight(id=m.id, by=short(src.name) if src else m.source_id, pos=pos, to=to, planes=sum(m.aircraft.values()),
                  outbound=m.phase == "outbound")


def _group_name(t: TaskForce) -> str:
    """A group that is still afloat does not keep the name of a ship that sank. A wreck does."""
    return without_sunk(t.name, {s.name for s in t.ships if s.sunk}) if t.afloat else t.name


def moment(state: GameState, launched_from: Callable[[StrikeMission], Pos]) -> Moment:
    """`launched_from` gives the place where a strike's source was when the strike left."""
    sides = {}
    for side in Side:
        v = view(state, side, with_forecast=False)
        sides[side] = SideMoment(
            groups=[Group(id=t.id, name=_group_name(t), pos=t.pos, carriers=bool(t.carriers), afloat=bool(t.afloat)) for t in v.task_forces],
            contacts=[Sighted(id=c.id, pos=c.estimated_pos, uncertainty_nm=c.uncertainty_nm, age_minutes=c.age_minutes,
                              description=c.description) for c in v.contacts],
            flights=[_flight(state, m, launched_from) for m in v.strikes if any(m.aircraft.values())],
            arcs=[Arc(origin=m.origin, bearing_from=m.bearing_from, bearing_to=m.bearing_to, radius_nm=m.radius_nm) for m in v.searches],
        )
    return Moment(tick=state.tick, time=state.time, is_day=state.is_day(), sides=sides,
                  about={c.id: c.target_id for c in state.contacts}, weather=weather_now(state), wind=wind_now(state))


def info(first: GameState, newest: GameState) -> ReplayInfo:
    """`newest` has the log of the whole game."""
    reports, sunk = [], set()
    for e in newest.log:
        if e.time >= first.time and (text := sentence(e, sunk)):
            reports.append(Report(time=e.time, sides=e.visible_to, kind=e.kind, text=text))
        if e.kind == "ship_sunk" and "ship" in e.facts:
            sunk.add(e.facts["ship"])
    return ReplayInfo(scenario=newest.scenario, start=first.time, end=newest.time, from_start=first.tick == 0, area=newest.area,
                      bases=[Base(name=b.name, side=b.side, pos=b.pos) for b in newest.airbases], reports=reports)


# --- reports in a viewer's words -----------------------------------------------------------------


def without_sunk(name: str, sunk: AbstractSet[str]) -> str:
    """ "TF 16 (Enterprise)" is "TF 16" after Enterprise sank."""
    head, _, inside = name.rstrip(")").partition(" (")
    return head if inside in sunk else name


def short(name: str) -> str:
    """ "TF 11 (Saratoga)" is "the Saratoga group"; "Kido Butai (Shokaku, Zuikaku)" is "Kido Butai"; "Detached group" is "the detached group"."""
    head, _, inside = name.rstrip(")").partition(" (")
    if inside and "," not in inside:
        return f"the {inside} group"
    return f"the {head.lower()}" if head.lower().endswith(" group") else head


def _planes(n: str, one: str, more: str) -> str:
    return f"1 plane {one}" if n == "1" else f"{n} planes {more}"


def _attack(f: dict[str, str]) -> str:
    if f["role"] == "fire":
        return f"Planes burn aboard {f['ship']}."
    if f["role"] == "defender":
        found = [f"{word}: {f[k]}." for word, k in (("Hit", "hit"), ("Sunk", "sunk")) if f[k]]
        return " ".join([f"{_planes(f['planes'], 'attacks', 'attack')} {short(f['group'])}.", *(found or ["No hits."])])
    n = int(f["hits"])
    said = [f"The strike from {short(f['by'])} {f'hits {n} ship{"" if n == 1 else "s"}' if n else 'attacks'}."]
    said += ["No hits."] if not n else ["One sinks."] if f["sinking"] == "yes" else []
    return " ".join([*said, *([f"{_planes(f['lost'], 'lost', 'lost')}."] if f["lost"] != "0" else [])])


_SENTENCES: dict[str, Callable[[dict[str, str]], str]] = {
    "sighting": lambda f: f"{short(f['by'])} sights {f['seen']}.",
    "snooper": lambda f: f"An enemy scout finds {short(f['group'])}.",
    "strike_launched": lambda f: f"{_planes(f['planes'], 'leaves', 'leave')} {short(f['by'])}.",
    "strike_missed": lambda f: f"The strike from {short(f['by'])} finds nothing.",
    "attack": _attack,
    "ship_sunk": lambda f: f"{f['ship']} sinks.",
    "surface_contact": lambda f: f"{short(f['group'])} meets {f['seen']}.",
    "surface_action": lambda f: f"{short(f['group'])} fights {f['seen']}.",
    "unload_started": lambda f: f"{short(f['group'])} starts to unload.",
    "unload_stopped": lambda f: f"{short(f['group'])} stops unloading.",
    "unload_done": lambda f: f"{short(f['group'])} has unloaded.",
}


def sentence(e: Event, sunk: AbstractSet[str] = frozenset()) -> str | None:
    """The report in a viewer's words. None for an event that is not a report. An old event has no facts: its text stays.

    `sunk` has the ships that sank before it: no group is named after one of them."""
    if e.kind not in _SENTENCES:
        return None
    if not e.facts:
        return e.text
    text = _SENTENCES[e.kind]({k: without_sunk(v, sunk) if k in ("by", "group") else v for k, v in e.facts.items()})
    if e.kind == "sighting" and e.text.startswith("Search "):  # planes saw them, not the base or the ships
        text = f"Search from {text}"
    return text[0].upper() + text[1:]
