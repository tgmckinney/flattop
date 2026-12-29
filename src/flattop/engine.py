"""Deterministic phase engine.

`step(state, orders, minutes=..., resolver=...)` applies each side's orders, then advances in
ticks of `state.tick_minutes`. Randomness comes only from `state.seed` and the tick number, so
the same state and orders always produce the same result. Setting `stop_on` ends the phase early
at the first tick that raises one of those events; this is what "advance until something
happens" is built on. A tabletop engagement always stops the phase until `resolve_pending`.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping
from datetime import datetime, timedelta

from pydantic import BaseModel

from flattop.contacts import estimate
from flattop.geo import Pos, bearing_deg, destination, distance_nm, fmt_pos, in_sector, sector_width
from flattop.model import (
    Airbase,
    Contact,
    Engagement,
    EngagementResult,
    Event,
    EventKind,
    GameState,
    Hit,
    HitReport,
    SearchMission,
    Ship,
    Side,
    StrikeMission,
    SurfaceAction,
    SurfaceResult,
    TaskForce,
)
from flattop.orders import CapOrder, MoveOrder, OrderError, Orders, SearchOrder, StrikeOrder
from flattop.resolve import AutoSurfaceResolver, Resolver, SurfaceResolver

SEARCH_DEG_PER_PLANE = 10.0
SEARCH_BASE_P = 0.85
ACQUIRE_NM_DAY = 30.0
ACQUIRE_NM_NIGHT = 8.0
MUTUAL_CAP_NM = 25.0
DIVERT_NM = 200.0
SNOOPER_SPOTTED_P = 0.6  # chance a found group sees the scout that found it (daylight only)
# Surface contact and action
SURFACE_RADAR_P = 0.8  # chance per tick that radar finds a group inside its range
SURFACE_LOOKOUT_P = 0.6  # chance per tick that lookouts find a group inside their range
SURFACE_CHANCE_P = 0.1  # chance per tick of a sighting out to twice lookout range (gun flash, wake, a gap in the rain)
WEATHER_LOOKOUT_FACTOR = 0.4  # lookout range under cloud and rain
GUN_NM_DAY = 15.0  # groups this close that have seen each other fight
GUN_NM_NIGHT = 6.0
SURFACE_REPORT_MINUTES = 60  # a group held in contact reports again only after this gap
ACTION_COOLDOWN_MINUTES = 120  # the same two groups do not fight again sooner
REPAIRABLE_P = 0.5  # chance that one point of damage is something damage control can fix at sea
COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")

DEFAULT_INTERRUPTS: frozenset[EventKind] = frozenset(
    {"dawn", "dusk", "waypoint", "sighting", "snooper", "attack", "engagement_pending", "surface_contact",
     "surface_action"}
)
# Two-player: the clock is shared, so stopping on a private event (one side's sighting) would tell
# the other side something happened. Only events both sides receive may stop the clock.
PUBLIC_INTERRUPTS: frozenset[EventKind] = frozenset({"dawn", "dusk", "attack", "engagement_pending", "surface_action"})

Interrupts = frozenset[EventKind] | Mapping[Side, frozenset[EventKind]]


def two_player_interrupts(kinds: frozenset[EventKind] = PUBLIC_INTERRUPTS) -> dict[Side, frozenset[EventKind]]:
    return {side: kinds for side in Side}


def _should_stop(events: list[Event], stop_on: Interrupts) -> bool:
    if isinstance(stop_on, frozenset):
        return any(e.kind in stop_on for e in events)
    return any(e.kind in stop_on.get(side, frozenset()) for e in events for side in e.visible_to)


class EngineError(RuntimeError):
    pass


class StepResult(BaseModel):
    state: GameState
    events: list[Event]
    interrupted: bool


Unit = TaskForce | Airbase


# --- helpers -----------------------------------------------------------------------------------


def _emit(state: GameState, out: list[Event], kind: EventKind, text: str, *sides: Side,
          refs: dict[str, str] | None = None) -> None:
    ev = Event(time=state.time, kind=kind, visible_to=list(sides), text=text, refs=refs or {})
    state.log.append(ev)
    out.append(ev)


def _rng(state: GameState, salt: str = "") -> random.Random:
    return random.Random(f"{state.seed}:{state.tick}:{salt}")


def _ceil_tick(state: GameState, t: datetime) -> datetime:
    step = timedelta(minutes=state.tick_minutes)
    n = math.ceil((t - state.time) / step)
    return state.time + max(1, n) * step


def _own_unit(state: GameState, side: Side, unit_id: str) -> Unit:
    u = state.unit(unit_id)
    if u is None or u.side is not side:
        raise OrderError(f"{unit_id}: no such {side} unit")
    return u


def _fighter_keys(state: GameState, u: Unit) -> list[str]:
    return [k for k in sorted(u.air) if state.aircraft_types[k].role == "fighter"]


def _available(state: GameState, u: Unit, key: str) -> int:
    n = u.air.get(key, 0)
    if state.aircraft_types[key].role == "fighter":
        held = u.cap
        for k in _fighter_keys(state, u):
            take = min(held, u.air.get(k, 0))
            if k == key:
                return n - take
            held -= take
    return n


def _cap_by_type(state: GameState, u: Unit) -> dict[str, int]:
    out: dict[str, int] = {}
    held = u.cap
    for k in _fighter_keys(state, u):
        take = min(held, u.air.get(k, 0))
        if take:
            out[k] = take
        held -= take
    return out


def _needs_deck(state: GameState, key: str) -> bool:
    return state.aircraft_types[key].role != "search"  # search types are floatplanes or flying boats


def deck_space(state: GameState, u: Unit) -> float:
    """Room for more carrier aircraft. Floatplanes ride on cruisers and do not count."""
    limit = u.hangar
    if limit is None:
        return math.inf
    return limit - sum(n for k, n in u.air.items() if _needs_deck(state, k))


def _land(state: GameState, side: Side, source_id: str, at: Pos, aircraft: dict[str, int], label: str,
          kind: EventKind, out: list[Event]) -> None:
    """Recover aircraft: home deck first, then the nearest friendly decks with room; the rest ditch."""
    src = state.unit(source_id)
    decks: list[Unit] = [src] if src is not None and src.can_operate_aircraft else []
    decks += sorted((u for u in [*state.task_forces, *state.airbases]
                     if u.side is side and u.can_operate_aircraft and u is not src
                     and distance_nm(at, u.pos) <= DIVERT_NM), key=lambda u: distance_nm(at, u.pos))
    left = {k: n for k, n in sorted(aircraft.items()) if n > 0}
    landed: list[tuple[Unit, int]] = []
    for dest in decks:
        space = deck_space(state, dest)
        took = 0
        for k, n in left.items():
            put = n if not _needs_deck(state, k) else int(min(n, max(0, space)))
            if put:
                dest.air[k] = dest.air.get(k, 0) + put
                left[k] -= put
                took += put
                if _needs_deck(state, k):
                    space -= put
        if took:
            landed.append((dest, took))
        if not any(left.values()):
            break
    if landed:
        parts = [f"{n} recovered" if d is src else f"{n} diverted to {d.name}" for d, n in landed]
        _emit(state, out, kind, f"{label}: {'; '.join(parts)}.", side)
    if lost := sum(left.values()):
        why = "no deck or field in reach" if not decks else "no deck space in reach"
        _emit(state, out, "aircraft_lost", f"{label}: {why}, {lost} aircraft lost.", side)


def _describe(tf: TaskForce, rng: random.Random) -> str:
    afloat = tf.afloat
    carriers = sum(1 for s in afloat if s.type in ("CV", "CVL") and rng.random() > 0.2)
    transports = sum(1 for s in afloat if s.type == "AP")
    warships = max(0, len(afloat) - carriers - transports + rng.randint(-2, 2))
    parts = []
    if carriers:
        parts.append(f"{carriers} carrier{'s' if carriers > 1 else ''}")
    if warships:
        parts.append(f"{warships} warship{'s' if warships > 1 else ''}")
    if transports:
        parts.append(f"{transports} transport{'s' if transports > 1 else ''}")
    return ", ".join(parts) or "unidentified ships"


def _course(tf: TaskForce) -> float:
    if tf.waypoint is None or tf.speed_kn == 0:
        return 0.0
    return bearing_deg(tf.pos, tf.waypoint)


# --- orders ------------------------------------------------------------------------------------


def _apply_move(state: GameState, side: Side, o: MoveOrder) -> None:
    tf = _own_unit(state, side, o.tf_id)
    if not isinstance(tf, TaskForce):
        raise OrderError(f"{o.tf_id}: airbases do not move")
    tf.waypoint, tf.speed_kn = o.waypoint, o.speed_kn


def _apply_cap(state: GameState, side: Side, o: CapOrder) -> None:
    u = _own_unit(state, side, o.unit_id)
    have = sum(u.air.get(k, 0) for k in _fighter_keys(state, u))
    if o.fighters > have:
        raise OrderError(f"{u.name}: {o.fighters} CAP requested, {have} fighters ready")
    u.cap = o.fighters


def _apply_search(state: GameState, side: Side, o: SearchOrder, out: list[Event]) -> None:
    u = _own_unit(state, side, o.source_id)
    at = state.aircraft_types.get(o.aircraft)
    if at is None or at.search_radius_nm <= 0:
        raise OrderError(f"{o.aircraft}: not a search aircraft")
    if not state.is_day():
        raise OrderError("searches launch in daylight only")
    if not u.can_operate_aircraft:
        raise OrderError(f"{u.name}: cannot launch aircraft")
    if _available(state, u, o.aircraft) < o.count:
        raise OrderError(f"{u.name}: only {_available(state, u, o.aircraft)} {o.aircraft} available")
    radius = min(o.radius_nm or at.search_radius_nm, at.search_radius_nm)
    u.air[o.aircraft] -= o.count
    m = SearchMission(
        id=state.new_id("S", side), side=side, source_id=u.id, aircraft=o.aircraft, count=o.count,
        origin=u.pos, bearing_from=o.bearing_from, bearing_to=o.bearing_to, radius_nm=radius,
        launched_at=state.time,
    )
    state.searches.append(m)


def _apply_strike(state: GameState, side: Side, o: StrikeOrder, out: list[Event]) -> None:
    u = _own_unit(state, side, o.source_id)
    c = next((c for c in state.contacts if c.id == o.contact_id and c.side is side), None)
    if c is None:
        raise OrderError(f"{o.contact_id}: no such contact")
    if not state.is_day():
        raise OrderError("strikes launch in daylight only")
    if not u.can_operate_aircraft:
        raise OrderError(f"{u.name}: cannot launch aircraft")
    aircraft = {k: n for k, n in o.aircraft.items() if n > 0}
    if not aircraft:
        raise OrderError("strike has no aircraft")
    for k, n in aircraft.items():
        at = state.aircraft_types.get(k)
        if at is None or at.strike_radius_nm <= 0:
            raise OrderError(f"{k}: not a strike aircraft")
        if _available(state, u, k) < n:
            raise OrderError(f"{u.name}: only {_available(state, u, k)} {k} available")
    speed = min(state.aircraft_types[k].speed_kn for k in aircraft)
    reach = min(state.aircraft_types[k].strike_radius_nm for k in aircraft)
    # Aim where the contact should be on arrival (two passes of dead reckoning is plenty).
    aim, _ = estimate(c, state.time)
    for _ in range(2):
        arrive = state.time + timedelta(hours=distance_nm(u.pos, aim) / speed)
        aim, _ = estimate(c, arrive)
    if distance_nm(u.pos, aim) > reach:
        raise OrderError(f"target at {distance_nm(u.pos, aim):.0f} nm, strike radius {reach:.0f} nm")
    for k, n in aircraft.items():
        u.air[k] -= n
    m = StrikeMission(
        id=state.new_id("K", side), side=side, source_id=u.id, contact_id=c.id, aircraft=aircraft, aim=aim,
        launched_at=state.time, arrive_at=_ceil_tick(state, state.time + timedelta(hours=distance_nm(u.pos, aim) / speed)),
    )
    state.strikes.append(m)
    _emit(state, out, "strike_launched",
          f"Strike {m.id} launched from {u.name}: {sum(aircraft.values())} aircraft against contact {c.id}, "
          f"{distance_nm(u.pos, aim):.0f} nm.", side, refs={"strike": m.id, "contact": c.id})


def apply_orders(state: GameState, side: Side, orders: Orders, out: list[Event]) -> None:
    for mo in orders.moves:
        _apply_move(state, side, mo)
    for co in orders.cap:
        _apply_cap(state, side, co)
    for so in orders.searches:
        _apply_search(state, side, so, out)
    for ko in orders.strikes:
        _apply_strike(state, side, ko, out)


# --- per-tick phases ---------------------------------------------------------------------------


def _daylight_events(state: GameState, prev: datetime, out: list[Event]) -> None:
    for t, kind, text in (
        (state.daylight.sunrise, "dawn", "First light."),
        (state.daylight.sunset, "dusk", "Sunset. Air operations end for the night."),
    ):
        mark = datetime.combine(state.time.date(), t, tzinfo=state.time.tzinfo)
        if prev < mark <= state.time:
            _emit(state, out, kind, text, Side.ALLIED, Side.JAPAN)


def _move(state: GameState, hours: float, out: list[Event]) -> None:
    for tf in state.task_forces:
        if tf.waypoint is None or tf.speed_kn == 0 or not tf.afloat:
            continue
        run = tf.speed_kn * hours
        left = distance_nm(tf.pos, tf.waypoint)
        if run >= left:
            tf.pos, tf.waypoint, tf.speed_kn = tf.waypoint, None, 0
            _emit(state, out, "waypoint", f"{tf.name} reached its waypoint at {fmt_pos(tf.pos)}.", tf.side)
        else:
            tf.pos = destination(tf.pos, bearing_deg(tf.pos, tf.waypoint), run)


def _report(state: GameState, m: SearchMission, tf: TaskForce, rng: random.Random, out: list[Event]) -> None:
    err = abs(rng.gauss(0, 12)) + 3
    pos = destination(tf.pos, rng.uniform(0, 360), err)
    course = (_course(tf) + rng.gauss(0, 20)) % 360
    speed = max(0.0, round(tf.speed_kn + rng.gauss(0, 3)))
    desc = _describe(tf, rng)
    c = _set_contact(state, m.side, tf, pos, course, speed, err, desc)
    src = state.unit(m.source_id)
    _emit(state, out, "sighting",
          f"Search {m.id} ({src.name if src else '?'}) reports {desc} at {fmt_pos(pos)}, "
          f"course {course:03.0f}, speed {speed:.0f}. Contact {c.id}.", m.side, refs={"contact": c.id})
    # Snoopers were often seen. Draw from a separate stream so the finder's luck does not change.
    if _rng(state, f"snoop:{m.id}:{tf.id}").random() < SNOOPER_SPOTTED_P:
        came_from = bearing_deg(tf.pos, m.origin)
        _emit(state, out, "snooper",
              f"{tf.name} sighted an enemy scout plane, probably from the {COMPASS[round(came_from / 45) % 8]}. "
              f"Assume we have been reported.", tf.side, refs={"bearing": f"{came_from:.0f}", "tf": tf.id})


def _set_contact(state: GameState, side: Side, tf: TaskForce, pos: Pos, course: float, speed: float, err: float,
                 desc: str) -> Contact:
    c = next((c for c in state.contacts if c.side is side and c.target_id == tf.id), None)
    if c is None:
        c = Contact(id=state.new_id("C", side), side=side, target_id=tf.id, reported_at=state.time,
                    reported_pos=pos, reported_course=course, reported_speed_kn=speed, error_nm=err,
                    description=desc)
        state.contacts.append(c)
    else:
        c.reported_at, c.reported_pos, c.reported_course = state.time, pos, course
        c.reported_speed_kn, c.error_nm, c.description = speed, err, desc
    return c


def search_p(state: GameState, base: float, tf: TaskForce) -> float:
    """Chance a search that passes over `tf` sees it: `base`, cut by any weather over it."""
    f = state.front_over(tf.pos)
    return base * f.search_factor if f else base


def acquire_nm(state: GameState, tf: TaskForce) -> float:
    """How close a strike must come to `tf` to find it."""
    nm = ACQUIRE_NM_DAY if state.is_day() else ACQUIRE_NM_NIGHT
    f = state.front_over(tf.pos)
    return min(nm, f.acquire_nm) if f else nm


def _search(state: GameState, rng: random.Random, out: list[Event]) -> None:
    day = state.is_day()
    for m in list(state.searches):
        at = state.aircraft_types[m.aircraft]
        elapsed_h = (state.time - m.launched_at).total_seconds() / 3600
        reach = min(m.radius_nm, at.speed_kn * elapsed_h)
        if day:
            base = min(1.0, m.count * SEARCH_DEG_PER_PLANE / sector_width(m.bearing_from, m.bearing_to)) * SEARCH_BASE_P
            for tf in state.task_forces:
                if tf.side is m.side or tf.id in m.checked or not tf.afloat:
                    continue
                if distance_nm(m.origin, tf.pos) <= reach and in_sector(
                    bearing_deg(m.origin, tf.pos), m.bearing_from, m.bearing_to
                ):
                    m.checked.append(tf.id)
                    # A miss is silent either way: the searcher must not learn that cloud hid something.
                    if rng.random() < search_p(state, base, tf):
                        _report(state, m, tf, rng, out)
        if elapsed_h >= 2 * m.radius_nm / at.speed_kn:
            state.searches.remove(m)
            _land(state, m.side, m.source_id, m.origin, {m.aircraft: m.count}, f"Search {m.id}", "search_returned", out)


def _cap_over(state: GameState, covering: list[TaskForce]) -> dict[str, int]:
    """CAP fighters by type over a target, from every group that covers it. None at night."""
    cap: dict[str, int] = {}
    for t in covering if state.is_day() else []:
        for k, n in _cap_by_type(state, t).items():
            cap[k] = cap.get(k, 0) + n
    return cap


def _refresh_pending(state: GameState) -> None:
    """Bring battles that still wait for a result up to date: an earlier one can change their ships and CAP."""
    now = {(t.id, s.name): s for t in state.task_forces for s in t.ships}
    for e in state.pending:
        if isinstance(e, SurfaceAction):
            e.ships = {side: [now[e.tfs[side], s.name].model_copy(deep=True) for s in ships] for side, ships in e.ships.items()}
        else:
            e.ships = [now[e.target_tf, s.name].model_copy(deep=True) for s in e.ships]
            e.defender_cap = _cap_over(state, [t for t in state.task_forces if t.id in e.covering_tfs])


def _engage(state: GameState, m: StrikeMission, resolver: Resolver, rng: random.Random, out: list[Event]) -> None:
    targets = [t for t in state.task_forces
               if t.side is m.side.enemy and t.afloat and distance_nm(t.pos, m.aim) <= acquire_nm(state, t)]
    if not targets:
        _emit(state, out, "strike_missed", f"Strike {m.id} found nothing at {fmt_pos(m.aim)} and is returning.", m.side)
        _turn_home(state, m)
        return
    target = min(targets, key=lambda t: distance_nm(t.pos, m.aim))
    covering = [t for t in state.task_forces
                if t.side is target.side and t.afloat and distance_nm(t.pos, target.pos) <= MUTUAL_CAP_NM]
    e = Engagement(
        id=state.new_id("E"), time=state.time, pos=target.pos, daylight=state.is_day(),
        attacker_side=m.side, strike_id=m.id, attackers=dict(m.aircraft), target_tf=target.id,
        covering_tfs=[t.id for t in covering], defender_cap=_cap_over(state, covering),
        ships=[s.model_copy(deep=True) for s in target.afloat],
    )
    result = resolver.resolve(e, state.aircraft_types, rng)
    if result is None:
        state.pending.append(e)
        m.phase = "inbound"  # held over target until resolved
        m.return_at = None
        _emit(state, out, "engagement_pending",
              f"Strike {m.id} has found an enemy group. Awaiting the umpire's result.", m.side)
        _emit(state, out, "engagement_pending",
              f"{target.name} is under air attack. Awaiting the umpire's result.", target.side)
        return
    _apply_result(state, e, result, out)


def _turn_home(state: GameState, m: StrikeMission) -> None:
    src = state.unit(m.source_id)
    home = src.pos if src else m.aim
    speed = min(state.aircraft_types[k].speed_kn for k in m.aircraft) if m.aircraft else 150
    m.phase = "inbound"
    m.return_at = _ceil_tick(state, state.time + timedelta(hours=distance_nm(m.aim, home) / speed))


def _apply_result(state: GameState, e: Engagement, r: EngagementResult, out: list[Event]) -> None:
    m = next(s for s in state.strikes if s.id == e.strike_id)
    for k, n in r.attacker_losses.items():
        m.aircraft[k] = max(0, m.aircraft.get(k, 0) - n)
    for k, n in r.cap_losses.items():
        for tf_id in e.covering_tfs:
            tf = state.tf(tf_id)
            if tf is None or n <= 0:
                continue
            take = min(n, _cap_by_type(state, tf).get(k, 0))
            if not take:  # a group whose carriers have sunk has no aircraft of any type
                continue
            tf.air[k] -= take
            tf.cap -= take
            n -= take
    target = state.tf(e.target_tf)
    assert target is not None
    hit, sunk = _damage_tf(state, target, r.hits, _rng(state, f"hits:{e.id}"), out)

    defender = target.side
    lost_att = sum(r.attacker_losses.values())
    lost_cap = sum(r.cap_losses.values())
    _emit(state, out, "attack",
          f"{target.name} under air attack by {sum(e.attackers.values())} aircraft. "
          f"Hit: {', '.join(hit) or 'none'}. Sunk: {', '.join(sunk) or 'none'}. "
          f"CAP lost {lost_cap}; claimed {lost_att} attackers.", defender)
    _emit(state, out, "attack",
          f"Strike {m.id} attacked an enemy group at {fmt_pos(e.pos)}: "
          f"{len(hit) + len(sunk)} ship{'' if len(hit) + len(sunk) == 1 else 's'} seen hit{', a ship seen sinking' if sunk else ''}. "
          f"{lost_att} of ours lost.", m.side)
    for name in sunk:
        _emit(state, out, "ship_sunk", f"{name} has sunk.", defender)
    _turn_home(state, m)


def _hit(ship: Ship, report: HitReport, at: datetime, rng: random.Random) -> None:
    """Add damage. Each new point is repairable at sea with chance REPAIRABLE_P. A sunk ship has nothing to repair."""
    d = min(report.points, ship.ratings.capacity - ship.damage)
    if d <= 0:
        return
    hit = Hit(time=at, cause=report.cause, points=d)
    ship.hits.append(hit)
    ship.damage += d
    if ship.sunk:
        ship.repairable = 0
        for h in ship.hits:
            h.repairable = 0
        return
    hit.repairable = sum(rng.random() < REPAIRABLE_P for _ in range(d))
    ship.repairable += hit.repairable


def _damage_tf(state: GameState, tf: TaskForce, hits: list[HitReport], rng: random.Random,
               out: list[Event]) -> tuple[list[str], list[str]]:
    """Apply hits by ship name. Returns (hit, sunk) names. Aircraft go down with the last carrier."""
    hit: list[str] = []
    sunk: list[str] = []
    for ship in tf.ships:
        mine = [h for h in hits if h.ship == ship.name]
        if not mine or ship.sunk:
            continue
        for h in mine:
            _hit(ship, h, state.time, rng)
        (sunk if ship.sunk else hit).append(ship.name)
    carrier_lost = any(s.name in sunk and s.type in ("CV", "CVL") for s in tf.ships)
    if carrier_lost and tf.air and not any(s.type in ("CV", "CVL") and not s.sunk for s in tf.ships):
        n = sum(tf.air.values())
        tf.air, tf.cap = {}, 0
        if n:
            _emit(state, out, "aircraft_lost", f"{n} aircraft lost with the carriers of {tf.name}.", tf.side)
    return hit, sunk


def _strikes(state: GameState, resolver: Resolver, rng: random.Random, out: list[Event]) -> None:
    for m in list(state.strikes):
        if m.phase == "outbound" and state.time >= m.arrive_at:
            _engage(state, m, resolver, rng, out)
        elif m.phase == "inbound" and m.return_at is not None and state.time >= m.return_at:
            state.strikes.remove(m)
            src = state.unit(m.source_id)
            _land(state, m.side, m.source_id, src.pos if src else m.aim, m.aircraft, f"Strike {m.id}", "strike_recovered", out)


def _closest(o0: Pos, o1: Pos, t0: Pos, t1: Pos) -> float:
    """Closest distance between two groups moving in straight lines over one tick (flat-earth, fine at these ranges)."""

    def xy(p: Pos) -> tuple[float, float]:
        d, b = distance_nm(o0, p), math.radians(bearing_deg(o0, p))
        return d * math.sin(b), d * math.cos(b)

    (tx0, ty0), (ox1, oy1), (tx1, ty1) = xy(t0), xy(o1), xy(t1)
    rx, ry = tx0, ty0  # target relative to observer at the start of the tick
    dx, dy = (tx1 - ox1) - rx, (ty1 - oy1) - ry
    n = dx * dx + dy * dy
    f = 0.0 if n == 0 else min(1.0, max(0.0, -(rx * dx + ry * dy) / n))
    return math.hypot(rx + f * dx, ry + f * dy)


def radar_nm(tf: TaskForce) -> float:
    return max((s.radar_nm for s in tf.afloat), default=0.0)


def lookout_nm(state: GameState, side: Side, a: TaskForce, b: TaskForce) -> float:
    """Lookout range between two groups: the side's day or night range, cut if cloud covers either group."""
    d = state.doctrine[side]
    nm = d.day_lookout_nm if state.is_day() else d.night_lookout_nm
    return nm * WEATHER_LOOKOUT_FACTOR if state.front_over(a.pos) or state.front_over(b.pos) else nm


def _detect(state: GameState, obs: TaskForce, tgt: TaskForce, dist: float) -> str | None:
    """How `obs` finds `tgt` this tick ("radar", "lookouts", "chance"), or None. Radar ignores dark and weather."""
    radar, look = radar_nm(obs), lookout_nm(state, obs.side, obs, tgt)
    ways = [(w, p) for w, p, rng_nm in (("radar", SURFACE_RADAR_P, radar), ("lookouts", SURFACE_LOOKOUT_P, look),
                                        ("chance", SURFACE_CHANCE_P, 2 * look)) if dist <= rng_nm]
    rng = _rng(state, f"surf:{obs.id}:{tgt.id}")
    for way, p in ways:  # one roll per way, so each form of contact can succeed on its own
        if rng.random() < p:
            return way
    return None


HOW = {"radar": "radar reports", "lookouts": "lookouts report", "chance": "a brief sighting of"}


def _close_contact(state: GameState, side: Side, tgt: TaskForce, err: float, desc: str,
                   rng: random.Random) -> Contact:
    """A contact from close range: small error, never the true position, course or speed."""
    pos = destination(tgt.pos, rng.uniform(0, 360), rng.uniform(0.2, 1) * err)
    course = (_course(tgt) + rng.gauss(0, 10)) % 360
    speed = max(0.0, round(tgt.speed_kn + rng.gauss(0, 2)))
    return _set_contact(state, side, tgt, pos, course, speed, err, desc)


def _surface_contact(state: GameState, obs: TaskForce, tgt: TaskForce, way: str, out: list[Event]) -> None:
    rng = _rng(state, f"surfdesc:{obs.id}:{tgt.id}")
    err = 1.0 if way == "radar" else 2.0
    desc = _describe(tgt, rng)
    c = _close_contact(state, obs.side, tgt, err, desc, rng)
    pos = c.reported_pos
    key = f"{obs.id}|{tgt.id}"
    last = state.surface_seen.get(key)
    state.surface_seen[key] = state.time
    if last is not None and state.time - last < timedelta(minutes=SURFACE_REPORT_MINUTES):
        return
    rng_nm, brg = distance_nm(obs.pos, pos), bearing_deg(obs.pos, pos)
    _emit(state, out, "surface_contact",
          f"{obs.name}: {HOW[way]} enemy ships, {desc}, at {fmt_pos(pos)}, bearing {brg:03.0f}, {rng_nm:.0f} nm. "
          f"Contact {c.id}.", obs.side, refs={"contact": c.id})


def _surface_action(state: GameState, a: TaskForce, b: TaskForce, seen: dict[Side, str | None],
                    resolver: SurfaceResolver, out: list[Event]) -> bool:
    """Start an action between `a` and `b`. Returns True if it resolved now, False if it waits for the tabletop."""
    act = SurfaceAction(
        id=state.new_id("A"), time=state.time, pos=b.pos, daylight=state.is_day(),
        tfs={a.side: a.id, b.side: b.id},
        ships={t.side: [s.model_copy(deep=True) for s in t.afloat] for t in (a, b)},
        surprised=[side for side, way in sorted(seen.items()) if way is None],
    )
    state.surface_fought["|".join(sorted((a.id, b.id)))] = state.time
    for tf, enemy in ((a, b), (b, a)):
        # In contact now, each side knows about where the other is. The action report is the only event.
        state.surface_seen[f"{tf.id}|{enemy.id}"] = state.time
        _close_contact(state, tf.side, enemy, 1.0, _seen_as(state, act, tf.side, enemy),
                       _rng(state, f"actpos:{act.id}:{tf.side}"))
    res = resolver.resolve(act, state.doctrine, _rng(state, f"action:{act.id}"))
    if res is None:
        state.pending.append(act)
        for tf in (a, b):
            _emit(state, out, "engagement_pending",
                  f"{tf.name} is in a surface action. Wait for the umpire's result.", tf.side)
        return False
    _apply_surface(state, act, res, out)
    return True


def _seen_as(state: GameState, act: SurfaceAction, side: Side, enemy: TaskForce) -> str:
    """How `side` describes the enemy group in this action. The same before and after a tabletop pause."""
    return _describe(enemy, _rng(state, f"actdesc:{act.id}:{side}"))


def _apply_surface(state: GameState, act: SurfaceAction, res: SurfaceResult, out: list[Event]) -> None:
    tfs = {side: state.tf(tf_id) for side, tf_id in act.tfs.items()}
    assert all(tfs.values())
    seen_as = {side: _seen_as(state, act, side, tfs[side.enemy]) for side in tfs}  # before damage
    rng = _rng(state, f"hits:{act.id}")
    losses = {side: _damage_tf(state, tf, res.hits.get(side, []), rng, out) for side, tf in sorted(tfs.items())}
    for side, tf in sorted(tfs.items()):
        hit, sunk = losses[side]
        e_hit, e_sunk = losses[side.enemy]
        first = " We opened fire first." if side.enemy in act.surprised else (
            " The enemy opened fire first." if side in act.surprised else "")
        _emit(state, out, "surface_action",
              f"Surface action at {fmt_pos(act.pos)}: {tf.name} engaged enemy ships, {seen_as[side]}.{first} "
              f"Our ships hit: {', '.join(hit) or 'none'}. Sunk: {', '.join(sunk) or 'none'}. "
              f"Enemy ships seen hit: {len(e_hit) + len(e_sunk)}{', a ship seen sinking' if e_sunk else ''}.", side)
        for name in sunk:
            _emit(state, out, "ship_sunk", f"{name} has sunk.", side)


def _surface(state: GameState, start: Mapping[str, Pos], resolver: SurfaceResolver, out: list[Event]) -> set[str]:
    """Surface contact between every pair of enemy groups, then any action. Returns ids of groups that fought."""
    fought: set[str] = set()
    allied = [t for t in state.task_forces if t.side is Side.ALLIED and t.afloat]
    japan = [t for t in state.task_forces if t.side is Side.JAPAN and t.afloat]
    gun_nm = GUN_NM_DAY if state.is_day() else GUN_NM_NIGHT
    for a in allied:
        for b in japan:
            if not (a.afloat and b.afloat):
                continue
            dist = _closest(start.get(a.id, a.pos), a.pos, start.get(b.id, b.pos), b.pos)
            seen = {a.side: _detect(state, a, b, dist), b.side: _detect(state, b, a, dist)}
            for obs, tgt in ((a, b), (b, a)):
                if (way := seen[obs.side]) is not None:
                    _surface_contact(state, obs, tgt, way, out)
            last = state.surface_fought.get("|".join(sorted((a.id, b.id))))
            cooled = last is None or state.time - last >= timedelta(minutes=ACTION_COOLDOWN_MINUTES)
            if any(seen.values()) and dist <= gun_nm and cooled:
                _surface_action(state, a, b, seen, resolver, out)
                fought |= {a.id, b.id}
    return fought


def _damage_control(state: GameState, hours: float, busy: set[str], out: list[Event]) -> None:
    """At sea, each damaged ship may fix one repairable hit per tick. Not in a tick when her group fought."""
    for tf in state.task_forces:
        if tf.id in busy:
            continue
        p = 1 - (1 - state.doctrine[tf.side].damage_control_p) ** hours
        for ship in tf.afloat:
            if ship.repairable <= 0 or _rng(state, f"dc:{tf.id}:{ship.name}").random() >= p:
                continue
            deck_was_out = ship.deck_out
            ship.damage -= 1
            ship.repairable -= 1
            if (h := next((h for h in ship.hits if h.repairable > 0), None)) is not None:  # the oldest first
                h.repairable -= 1
                h.patched += 1
            deck = " Her flight deck is in use again." if deck_was_out and not ship.deck_out else ""
            _emit(state, out, "repaired", f"{ship.name}: damage control repaired one hit.{deck}", tf.side)


# --- public API --------------------------------------------------------------------------------


def step(
    state: GameState,
    orders: Mapping[Side, Orders] | None = None,
    *,
    minutes: int,
    resolver: Resolver,
    stop_on: Interrupts = frozenset(),
    surface_resolver: SurfaceResolver | None = None,
) -> StepResult:
    """Apply orders, then run up to `minutes` of game time. Never mutates the input state."""
    if state.pending:
        raise EngineError("tabletop engagement pending; call resolve_pending first")
    s = state.model_copy(deep=True)
    out: list[Event] = []
    for side in sorted(orders or {}):
        apply_orders(s, side, (orders or {})[side], out)

    hours = s.tick_minutes / 60
    surface = surface_resolver or AutoSurfaceResolver()
    for _ in range(max(0, minutes // s.tick_minutes)):
        if s.time >= s.end:
            break
        prev = s.time
        s.time += timedelta(minutes=s.tick_minutes)
        s.tick += 1
        rng = _rng(s)
        before = len(out)
        _daylight_events(s, prev, out)
        start = {t.id: t.pos for t in s.task_forces}
        _move(s, hours, out)
        fought = _surface(s, start, surface, out)
        _search(s, rng, out)
        _strikes(s, resolver, rng, out)
        _damage_control(s, hours, fought, out)
        _refresh_pending(s)
        if s.pending or _should_stop(out[before:], stop_on):
            return StepResult(state=s, events=out, interrupted=True)
    return StepResult(state=s, events=out, interrupted=False)


def advance(
    state: GameState,
    orders: Mapping[Side, Orders] | None = None,
    *,
    resolver: Resolver,
    max_minutes: int = 24 * 60,
    stop_on: Interrupts = DEFAULT_INTERRUPTS,
    surface_resolver: SurfaceResolver | None = None,
) -> StepResult:
    """Speed-up: run quiet time until something happens that a player should react to.

    `stop_on` is one set of kinds (solo, umpire) or a set per side (two-player): an event stops
    the clock only if a side that can see it has listed its kind.
    """
    return step(state, orders, minutes=max_minutes, resolver=resolver, stop_on=stop_on,
                surface_resolver=surface_resolver)


def _check_result(e: Engagement, r: EngagementResult) -> None:
    problems: list[str] = []
    names = {sh.name for sh in e.ships}
    problems += [f"ship {n!r} not in engagement" for n in r.ship_damage if n not in names]
    problems += [f"ship {n!r}: negative damage" for n, d in r.ship_damage.items() if d < 0]
    for label, losses, flown in (("attacker", r.attacker_losses, e.attackers), ("CAP", r.cap_losses, e.defender_cap)):
        for k, n in losses.items():
            if n < 0 or n > flown.get(k, 0):
                problems.append(f"{label} losses {k}={n}, but {flown.get(k, 0)} flew")
    if problems:
        raise EngineError("tabletop result rejected: " + "; ".join(problems))


def _check_surface_result(a: SurfaceAction, r: SurfaceResult) -> None:
    problems: list[str] = []
    for side, damage in r.ship_damage.items():
        names = {sh.name for sh in a.ships.get(side, [])}
        problems += [f"{side} ship {n!r} not in action" for n in damage if n not in names]
        problems += [f"{side} ship {n!r}: negative damage" for n, d in damage.items() if d < 0]
    if problems:
        raise EngineError("tabletop result rejected: " + "; ".join(problems))


def resolve_pending(state: GameState, engagement_id: str, result: EngagementResult | SurfaceResult) -> StepResult:
    """Feed a tabletop result back in. After an air attack the strike turns for home."""
    s = state.model_copy(deep=True)
    e = next((e for e in s.pending if e.id == engagement_id), None)
    if e is None:
        raise EngineError(f"{engagement_id}: no pending engagement")
    out: list[Event] = []
    if isinstance(e, SurfaceAction):
        if not isinstance(result, SurfaceResult):
            raise EngineError(f"{engagement_id}: surface action; send a surface result")
        _check_surface_result(e, result)
        s.pending.remove(e)
        _apply_surface(s, e, result, out)
    else:
        if not isinstance(result, EngagementResult):
            raise EngineError(f"{engagement_id}: air engagement; send an air result")
        _check_result(e, result)
        s.pending.remove(e)
        _apply_result(s, e, result, out)
    _refresh_pending(s)
    return StepResult(state=s, events=out, interrupted=bool(s.pending))
