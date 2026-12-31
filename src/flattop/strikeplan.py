"""The plan of one strike, for the strike card: who can launch it, when, from where, and how good its aim is.

It runs the forecast's copy of the engine, which holds one side only. So a plan is what the engine
will do if nothing changes, and it can show nothing about the enemy that no report told the player.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from flattop import deck, engine, wind
from flattop.contacts import age_hours, estimate
from flattop.forecast import one_side, run
from flattop.geo import Pos, distance_nm
from flattop.model import Airbase, GameState, Planes, Ship, Side, StrikeMission, StrikePrep, TaskForce, add_planes
from flattop.orders import Orders, StrikeOrder

FAIR = 1.6
"""The enemy can be in a circle this many times as large as the one the strike sees, and the chance is still fair."""
AHEAD_MIN = 120
BOMBERS = ("dive", "torpedo", "level")  # the order in which a suggested load takes them


class Leg(BaseModel):
    kind: Literal["arm", "up", "turn", "launch", "fly"]
    start: datetime
    end: datetime


class Newest(BaseModel):
    """The newest report of the target of a strike in the air."""

    reported_at: datetime
    off_nm: float  # from the target point, when the strike arrives
    inside: bool  # the strike would find it


class StrikePlan(BaseModel):
    strike_id: str | None = None
    launch_from: Pos | None = None  # where the last plane takes off
    aim: Pos | None = None  # None: no target
    distance_nm: float | None = None
    reach_nm: float = 0
    in_reach: bool | None = None
    ready_at: datetime | None = None  # on deck; for a strike that waits below: armed
    away_at: datetime | None = None  # its last plane is up; None: not in the forecast
    arrive_at: datetime | None = None
    home_at: datetime | None = None  # in the air only
    minutes_to_leave: int = 0  # from the order to the last plane away, once it is ready
    waits: str | None = None  # why it is not away in the forecast
    legs: list[Leg] = Field(default_factory=list)
    report_age_minutes: int | None = None  # the next four: when it arrives
    uncertainty_nm: float | None = None
    find_nm: float | None = None
    cloud_nm: float | None = None  # clouds touch the area, but not the aim point: under them it sees only this far
    chance: Literal["good", "fair", "poor"] | None = None
    newest: Newest | None = None
    error: str | None = None  # why the server refuses this order


class Launcher(BaseModel):
    """A carrier or an airfield that has planes for a strike."""

    unit_id: str
    ship: str | None = None  # None: an airfield
    name: str
    distance_nm: float | None = None
    in_reach: bool | None = None
    load: Planes  # a suggestion
    ready: Planes
    limit: int | None = None  # places on deck
    why_not: str | None = None  # it cannot be picked
    strike_id: str | None = None  # the strike that it prepares


class CardQuery(BaseModel):
    order: StrikeOrder | None = None  # a strike that is not in the draft
    strike_id: str | None = None  # or one that exists
    contact_id: str | None = None  # the target for `launchers`
    aim: Pos | None = None


class CardAnswer(BaseModel):
    plan: StrikePlan | None = None
    launchers: list[Launcher] = Field(default_factory=list)


def answer(state: GameState, side: Side, q: CardQuery) -> CardAnswer:
    """The plan and the rows of the strike card. `state` has the draft orders; it does not change."""
    known = _known(state, side)
    out = CardAnswer(launchers=_launchers(known, side, q.contact_id, q.aim))
    if q.order:
        out.plan = _new(state, known, side, q.order)
    elif q.strike_id:
        out.plan = _in_the_air(known, q.strike_id) or _prepared(known, side, q.strike_id)
    return out


def _known(state: GameState, side: Side) -> GameState:
    """A copy with what this side can know. A front that has not formed yet is a secret."""
    s = one_side(state, side)
    s.weather = [f for f in s.weather if f.centre(s.time) is not None]
    return s


# --- the next two hours --------------------------------------------------------------------------


@dataclass
class _Ahead:
    forces: list[dict[str, TaskForce]] = field(default_factory=list)  # now, and after each tick
    mission: StrikeMission | None = None  # the strike when it left
    launch_from: Pos | None = None
    ready: dict[str, datetime] = field(default_factory=dict)  # when the part of each carrier is on deck
    told: str | None = None  # why the strike waited last

    def force(self, tf_id: str, s: GameState, at: datetime) -> TaskForce:
        tick = int((at - s.time).total_seconds() // 60) // s.tick_minutes
        return self.forces[max(0, min(tick, len(self.forces) - 1))][tf_id]


def _look_ahead(s: GameState, side: Side, strike_id: str | None = None) -> _Ahead:
    a = _Ahead()

    def note(x: GameState) -> None:
        a.forces.append({t.id: t.model_copy(update={"route": list(t.route)}) for t in x.task_forces})
        if a.mission is None and (m := next((m for m in x.strikes if m.id == strike_id), None)):
            a.mission, a.launch_from = m.model_copy(deep=True), x.unit(m.source_id).pos
        for c, p in _parts(x, strike_id):
            a.told = p.told or a.told
            if p.ready_at:
                a.ready.setdefault(c.name, p.ready_at)

    note(s)
    run(s, side, AHEAD_MIN, note)
    return a


def _parts(s: GameState, strike_id: str | None) -> list[tuple[Ship, StrikePrep]]:
    return [(c, p) for tf in s.task_forces for c in tf.carriers if c.deck and (p := c.deck.strike) and p.id == strike_id and not p.standing_down]


# --- the plan of one strike ----------------------------------------------------------------------


def _new(state: GameState, known: GameState, side: Side, o: StrikeOrder) -> StrikePlan | None:
    """The plan of a strike that is not ordered yet."""
    s = state.model_copy(deep=True)
    old = {m.id for m in s.strikes} | {c.deck.strike.id for t in s.task_forces for c in t.carriers if c.deck and c.deck.strike}
    try:
        engine.apply_orders(s, side, Orders(strikes=[o]), [])
    except ValueError as e:  # OrderError
        return _refused(known, side, o, str(e))
    s = _known(s, side)
    if m := next((m for m in s.strikes if m.id not in old), None):  # an airfield
        return _in_the_air(s, m.id)
    return _prepared(s, side, next(c.deck.strike.id for t in s.task_forces for c in t.carriers if c.deck and c.deck.strike and c.deck.strike.id not in old))


def _refused(s: GameState, side: Side, o: StrikeOrder, why: str) -> StrikePlan:
    """Say why, with the distance and the reach if they mean something."""
    p, u = StrikePlan(error=why), s.unit(o.source_id)
    planes = _can_strike(s, add_planes(o.aircraft, *o.parts.values()))
    if u is None or not planes:
        return p
    if isinstance(u, Airbase):
        arrive = _aim_at(p, s, side, u.pos, planes, o.contact_id, o.aim, s.time)
    else:
        parts = [(c, sum(o.parts[c.name].values())) for c in u.carriers if c.name in o.parts]
        arrive = _aim_ahead(p, s, side, u, _look_ahead(s, side), parts, planes, o.contact_id, o.aim, s.time + timedelta(minutes=deck.ARM_MIN))
    if arrive:
        _judge(p, s, o.contact_id, arrive)
    return p


def _prepared(s: GameState, side: Side, strike_id: str) -> StrikePlan | None:
    """The plan of a strike that carriers prepare."""
    parts = _parts(s, strike_id)
    if not parts:
        return None
    working = [(c, q) for c, q in parts if deck.rate(c)] or parts
    tf = next(t for t in s.task_forces if any(c is parts[0][0] for c in t.carriers))
    a, first = _look_ahead(s, side, strike_id), parts[0][1]
    m = a.mission
    p = StrikePlan(strike_id=strike_id)
    armed = max(q.armed_at for _, q in parts)
    on_deck = max((a.ready[c.name] for c, _ in working if c.name in a.ready), default=None)
    sizes = [(c, sum(m.parts.get(c.name, {}).values()) if m else sum(q.aircraft.values())) for c, q in working]
    launch, lift = (max(deck.move_minutes(c, n) for c, n in sizes),) * 2
    p.ready_at = armed if first.when == "below" and not m else on_deck
    p.legs = [Leg(kind="arm", start=armed - timedelta(minutes=deck.ARM_MIN), end=armed)]
    if on_deck and (m or first.when != "below"):
        p.legs.append(Leg(kind="up", start=max(armed, on_deck - timedelta(minutes=lift)), end=on_deck))
    if m:
        p.away_at, p.arrive_at = m.launched_at, m.arrive_at
        _aim_at(p, s, side, a.launch_from, m.aircraft, m.contact_id, m.aim, m.launched_at)
        begin = m.launched_at - timedelta(minutes=launch)
        if on_deck and on_deck < begin:
            p.legs.append(Leg(kind="turn", start=on_deck, end=begin))
        p.legs += [Leg(kind="launch", start=begin, end=m.launched_at), Leg(kind="fly", start=m.launched_at, end=m.arrive_at)]
        _judge(p, s, m.contact_id, m.arrive_at)
        return p
    left = 0 if first.when == "deck" and on_deck == s.time else lift
    start = on_deck if first.when == "deck" and on_deck else max(s.time, armed) + timedelta(minutes=left)
    planes = add_planes(*(q.aircraft for _, q in working))
    arrive = _aim_ahead(p, s, side, tf, a, sizes, planes, first.contact_id, first.aim, start, lifted=True)
    if arrive:
        _judge(p, s, first.contact_id, arrive)
    if first.when == "below":
        p.minutes_to_leave += lift
    if first.when == "launch":
        p.waits = engine.WHY.get(a.told or "") or f"It will not be away before {s.time + timedelta(minutes=AHEAD_MIN):%H:%M}."
    return p


def _in_the_air(s: GameState, strike_id: str) -> StrikePlan | None:
    m = next((m for m in s.strikes if m.id == strike_id), None)
    if m is None:
        return None
    p = StrikePlan(strike_id=m.id, away_at=m.launched_at, arrive_at=m.arrive_at, home_at=engine.strike_home_at(m),
                   legs=[Leg(kind="fly", start=m.launched_at, end=m.arrive_at)])
    if (u := s.unit(m.source_id)) and m.launched_at == s.time:
        _aim_at(p, s, m.side, u.pos, m.aircraft, m.contact_id, m.aim, s.time)
    p.aim, p.reach_nm = m.aim, min(s.aircraft_types[k].strike_radius_nm for k in m.aircraft)
    if m.phase == "outbound":
        _judge(p, s, m.contact_id, m.arrive_at)
        if (c := next((c for c in s.contacts if c.id == m.contact_id), None)) and m.launched_at < s.time:
            off = distance_nm(estimate(c, m.arrive_at)[0], m.aim)
            ships = [x for tf in s.task_forces for x in tf.carriers if x.name in m.parts]
            launch = max((deck.move_minutes(x, sum(m.parts[x.name].values())) for x in ships if deck.rate(x)), default=0)
            if c.reported_at > m.launched_at - timedelta(minutes=launch):  # the aim was fixed when the first planes left
                p.newest = Newest(reported_at=c.reported_at, off_nm=round(off, 1), inside=off <= p.find_nm)
    return p


def _aim_ahead(p: StrikePlan, s: GameState, side: Side, tf: TaskForce, a: _Ahead, sizes: list[tuple[Ship, int]], planes: Planes,
               contact_id: str | None, point: Pos | None, start: datetime, *, lifted: bool = False) -> datetime | None:
    """Aim a strike that has not left, as if nothing holds it. It starts to come up, or to leave if `lifted`, at `start`."""
    minutes = max((deck.move_minutes(c, n) for c, n in sizes if deck.rate(c)), default=0)
    if not lifted:
        start += timedelta(minutes=minutes)
    place, p.minutes_to_leave = wind.after_launch(a.force(tf.id, s, start), wind.wind_from(s), minutes, start, s.area, s.tick_minutes)
    return _aim_at(p, s, side, place, planes, contact_id, point, start + timedelta(minutes=p.minutes_to_leave))


def _aim_at(p: StrikePlan, s: GameState, side: Side, at: Pos, planes: Planes, contact_id: str | None, point: Pos | None,
            away: datetime) -> datetime | None:
    """Aim a strike that is away from this place at this time. Returns when it arrives, or None with no target."""
    p.launch_from, p.reach_nm = at, min(s.aircraft_types[k].strike_radius_nm for k in planes)
    if point is None and not any(c.id == contact_id for c in s.contacts):
        return None
    p.aim, p.distance_nm, _ = engine._aim(s, side, at, planes, contact_id, point, away - s.time)
    p.in_reach = p.distance_nm <= p.reach_nm
    return away + timedelta(hours=p.distance_nm / min(s.aircraft_types[k].speed_kn for k in planes))


def _judge(p: StrikePlan, s: GameState, contact_id: str | None, arrive: datetime) -> None:
    """How good the aim is when the strike arrives."""
    p.find_nm = engine.find_nm(s, p.aim, arrive)
    if c := next((c for c in s.contacts if c.id == contact_id), None):
        p.uncertainty_nm = round(estimate(c, arrive)[1], 1)
        p.report_age_minutes = round(age_hours(c, arrive) * 60)
        p.chance = "good" if p.uncertainty_nm <= p.find_nm else "fair" if p.uncertainty_nm <= FAIR * p.find_nm else "poor"
    wide = max(p.find_nm, p.uncertainty_nm or 0)
    near = [f.acquire_nm for f in s.weather if (at := f.centre(arrive)) and distance_nm(at, p.aim) < f.radius_nm + wide]
    if near and min(near) < p.find_nm:
        p.cloud_nm = min(near)


# --- who can launch ------------------------------------------------------------------------------


def _can_strike(s: GameState, planes: Planes) -> Planes:
    return {k: n for k, n in planes.items() if n > 0 and k in s.aircraft_types and s.aircraft_types[k].strike_radius_nm > 0}


def _load(s: GameState, planes: Planes, limit: int | None) -> Planes:
    """The bombers, up to the places on deck. Fighters are the player's choice."""
    out: Planes = {}
    for role in BOMBERS:
        for k, n in planes.items():
            room = n if limit is None else min(n, limit - sum(out.values()))
            if s.aircraft_types[k].role == role and room > 0:
                out[k] = room
    return out


def _launchers(s: GameState, side: Side, contact_id: str | None, point: Pos | None) -> list[Launcher]:
    """Each carrier and airfield with planes for a strike, the nearest first. The distance is at the planned launch."""
    a = _look_ahead(s, side)
    out = list(_carriers(s, side, a, contact_id, point))
    for b in s.airbases:
        ready = _can_strike(s, {k: engine._available(s, b, k) for k in b.air})
        if not ready:
            continue
        x = Launcher(unit_id=b.id, name=b.name, ready=ready, load=_load(s, ready, None))
        x.why_not = "The airfield is closed." if not b.can_operate_aircraft else None if s.is_day() else "Airfields launch strikes in daylight only."
        p = StrikePlan()
        _aim_at(p, s, side, b.pos, x.load or ready, contact_id, point, s.time)
        x.distance_nm, x.in_reach = p.distance_nm, p.in_reach
        out.append(x)
    return sorted(out, key=lambda x: x.distance_nm or 0)


def _carriers(s: GameState, side: Side, a: _Ahead, contact_id: str | None, point: Pos | None) -> Iterator[Launcher]:
    for tf in s.task_forces:
        for c in tf.carriers:
            if c.sunk or not c.deck:
                continue
            strike, ready = c.deck.strike, _can_strike(s, c.deck.below)
            if not ready and not strike:
                continue
            x = Launcher(unit_id=tf.id, ship=c.name, name=c.name, ready=ready, load=_load(s, ready, deck.limit(c)), limit=deck.limit(c),
                         strike_id=strike.id if strike else None)
            x.why_not = "Her flight deck is closed." if not deck.rate(c) else "She has a strike in preparation." if strike else None
            planes = x.load or ready or _can_strike(s, strike.aircraft)
            if planes:
                p, n = StrikePlan(), min(sum(planes.values()), x.limit)
                _aim_ahead(p, s, side, tf, a, [(c, n)], planes, contact_id, point, s.time + timedelta(minutes=deck.ARM_MIN))
                x.distance_nm, x.in_reach = p.distance_nm, p.in_reach
            yield x
