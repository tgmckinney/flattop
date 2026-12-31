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
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from flattop import deck, sea, wind
from flattop.contacts import estimate
from flattop.geo import Pos, bearing_deg, compass, destination, distance_nm, fmt_pos, in_sector, sector_width
from flattop.landing import ANCHOR, LOAD_TIME, LOADS, at_objective, to_land, unloading
from flattop.model import (
    Airbase,
    Contact,
    Deck,
    Engagement,
    EngagementResult,
    Event,
    EventKind,
    GameState,
    Hit,
    HitReport,
    Landing,
    Planes,
    Returning,
    ScoutPrep,
    SearchMission,
    Ship,
    Side,
    StrikeMission,
    StrikePrep,
    SurfaceAction,
    SurfaceResult,
    Target,
    TaskForce,
    Upwind,
    add_planes,
    take_planes,
)
from flattop.orders import CapOrder, DeckOrder, MoveOrder, OrderError, Orders, SearchOrder, StrikeOrder
from flattop.places import where_words
from flattop.resolve import AutoSurfaceResolver, Resolver, SurfaceResolver

SEARCH_DEG_PER_PLANE = 10.0
SEARCH_BASE_P = 0.85
ACQUIRE_NM_DAY = 30.0
ACQUIRE_NM_NIGHT = 8.0
MUTUAL_CAP_NM = 25.0
DIVERT_NM = 200.0
GOOD_LOOK_P = 1 / 3  # chance that scouts see what is on the decks of a carrier group in clear air
SEEN_ON_DECK = 12  # planes on one deck that an enemy notices
PLANES_PER_POINT = 3  # planes aboard destroyed by each point of damage in an air attack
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
BASE_WATCH_NM = 15  # an airbase sees enemy ships this close, by day and in clear air
BASE_REPORT_MINUTES = 60
REPAIRABLE_P = 0.5  # chance that one point of damage is something damage control can fix at sea

DEFAULT_INTERRUPTS: frozenset[EventKind] = frozenset(
    {"dawn", "dusk", "waypoint", "sighting", "snooper", "attack", "engagement_pending", "surface_contact",
     "surface_action", "strike_ready", "strike_waiting", "deck_warning", "aircraft_ditched",
     "unload_started", "unload_stopped", "unload_done"}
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
          refs: dict[str, str] | None = None, facts: dict[str, str] | None = None) -> None:
    ev = Event(time=state.time, kind=kind, visible_to=list(sides), text=text, refs=refs or {}, facts=facts or {})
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


def _fighter_keys(state: GameState, planes: Planes) -> list[str]:
    return [k for k in sorted(planes) if state.aircraft_types[k].role == "fighter"]


def _available(state: GameState, b: Airbase, key: str) -> int:
    """Planes at a base that are not held for CAP."""
    return b.air.get(key, 0) - _cap_by_type(state, b).get(key, 0)


def _cap_by_type(state: GameState, u: Unit) -> Planes:
    """Fighters in the air over a unit."""
    if isinstance(u, TaskForce):
        return add_planes(*(p.aircraft for c in u.carriers if c.deck for p in c.deck.patrols))
    out: Planes = {}
    held = u.cap
    for k in _fighter_keys(state, u.air):
        take = min(held, u.air.get(k, 0))
        if take:
            out[k] = take
        held -= take
    return out


def _carrier(tf: TaskForce, name: str | None) -> tuple[Ship, Deck]:
    c = next((c for c in tf.carriers if c.name == name), None)
    if c is None or c.deck is None:
        raise OrderError(f"{name or 'no carrier named'}: no such carrier in {tf.name}")
    return c, c.deck


def base_room(b: Airbase) -> float:
    return math.inf if b.hangar is None else max(0, b.hangar - sum(b.air.values()))


def _divert(state: GameState, side: Side, at: Pos, aircraft: Planes, label: str, kind: Literal["strike", "search", "patrol"],
            out: list[Event], *, not_to: Unit | None = None, ship: str | None = None) -> None:
    """Send planes to the nearest open carriers and fields in reach. The rest ditch."""
    refs = {"ship": ship} if ship else None
    left = add_planes(aircraft)
    near = sorted((u for u in [*state.task_forces, *state.airbases]
                   if u.side is side and u.can_operate_aircraft and u is not not_to and distance_nm(at, u.pos) <= DIVERT_NM),
                  key=lambda u: distance_nm(at, u.pos))
    went = []
    for u in near:
        if isinstance(u, Airbase):
            took = _take_some(left, base_room(u))
            u.air = add_planes(u.air, took)
            if took:
                went.append(f"{sum(took.values())} diverted to {u.name}")
            continue
        if floats := {k: n for k, n in left.items() if not state.needs_deck(k)}:
            take_planes(left, floats)
            u.air = add_planes(u.air, floats)
            went.append(f"{sum(floats.values())} diverted to {u.name}")
        for c in u.carriers:
            d = deck.deck_of(c)
            if not deck.rate(c) or (d.strike and d.strike.up):
                continue
            if took := _take_some(left, deck.hangar_room(c)):
                d.returning.append(Returning(aircraft=took, label=label, kind=kind, circled=deck.CIRCLE_MIN))
                went.append(f"{sum(took.values())} diverted to {c.name}")
    if went:
        _emit(state, out, "strike_recovered", f"{label}: {'; '.join(went)}.", side, refs=refs)
    if lost := sum(left.values()):
        _emit(state, out, "aircraft_ditched", f"{label}: no open deck or field in reach. {lost} aircraft ditched.", side, refs=refs)


def _take_some(pool: Planes, room: float) -> Planes:
    out: Planes = {}
    for k in sorted(pool):
        if (n := int(min(pool[k], room - sum(out.values())))) > 0:
            out[k] = n
    take_planes(pool, out)
    return out


def _land(state: GameState, side: Side, source_id: str, at: Pos, aircraft: Planes, label: str,
          kind: Literal["strike", "search"], out: list[Event], home: str | None = None) -> None:
    """Planes are back. Carrier planes queue over their ship; floatplanes and base aircraft are down at once."""
    src = state.unit(source_id)
    left = add_planes(aircraft)
    done: EventKind = "strike_recovered" if kind == "strike" else "search_returned"
    if not left:
        return
    if isinstance(src, Airbase):
        took = _take_some(left, base_room(src)) if src.can_operate_aircraft else {}
        src.air = add_planes(src.air, took)
        if took:
            _emit(state, out, done, f"{label}: {sum(took.values())} recovered.", side)
    elif src is not None and src.afloat:
        floats = {k: n for k, n in left.items() if not state.needs_deck(k)}
        if floats:
            take_planes(left, floats)
            src.air = add_planes(src.air, floats)
            _emit(state, out, done, f"{label}: {sum(floats.values())} recovered.", side)
        ship = next((c for c in src.carriers if c.name == home), None)
        if left and ship is not None:
            deck.deck_of(ship).returning.append(Returning(aircraft=left, label=label, kind=kind))
            return
        for c in src.carriers:  # their own ship has sunk
            if took := _take_some(left, deck.hangar_room(c)):
                deck.deck_of(c).returning.append(Returning(aircraft=took, label=label, kind=kind))
    if left:
        _divert(state, side, at, left, label, kind, out, not_to=src)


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


def _motion(state: GameState, tf: TaskForce) -> tuple[float, float]:
    """The course and speed that somebody who sees the force now would see."""
    if tf.upwind is not None and wind.running(tf, state.time):
        return tf.upwind.deg, tf.upwind.speed_kn
    return wind.heading(tf) or 0.0, tf.speed_kn


# --- orders ------------------------------------------------------------------------------------


def _apply_move(state: GameState, side: Side, o: MoveOrder) -> None:
    tf = _own_unit(state, side, o.tf_id)
    if not isinstance(tf, TaskForce):
        raise OrderError(f"{o.tf_id}: airbases do not move")
    if o.waypoint is not None and not sea.on_chart(o.waypoint):
        raise OrderError(f"{tf.name}: the waypoint is outside the chart. "
                         "Set a waypoint between 40°S and 60°N, and between 95°E and 150°W.")
    tf.waypoint, tf.speed_kn, tf.route = o.waypoint, o.speed_kn, []
    _plot(state, tf)


def _plot(state: GameState, tf: TaskForce) -> None:
    """Find the route to the waypoint, unless the force has it. A waypoint on land moves to the nearest water."""
    if tf.waypoint is None:
        tf.route = []
    elif not tf.route or tf.route[-1] != tf.waypoint:
        tf.route = list(sea.route(tf.pos, tf.waypoint, state.area))
        tf.waypoint = tf.route[-1]


def plot(state: GameState) -> None:
    """Give every force under way a route. Saved games from before routes, and scenarios, have only a waypoint."""
    for tf in state.task_forces:
        _plot(state, tf)


def _apply_cap(state: GameState, side: Side, o: CapOrder) -> None:
    u = _own_unit(state, side, o.unit_id)
    if isinstance(u, Airbase):
        have = sum(u.air[k] for k in _fighter_keys(state, u.air))
        if o.fighters > have:
            raise OrderError(f"{u.name}: {o.fighters} CAP requested, {have} fighters ready")
        u.cap = o.fighters
        return
    c, d = _carrier(u, o.ship)
    pool = add_planes(d.below, *(p.aircraft for p in d.patrols), *(x.aircraft for x in d.landed))
    have = sum(pool[k] for k in _fighter_keys(state, pool))
    if o.fighters > have:
        raise OrderError(f"{c.name}: {o.fighters} CAP requested, {have} fighters ready")
    d.want_patrol = o.fighters


def _apply_search(state: GameState, side: Side, o: SearchOrder, out: list[Event]) -> None:
    u = _own_unit(state, side, o.source_id)
    at = state.aircraft_types.get(o.aircraft)
    if at is None or at.search_radius_nm <= 0:
        raise OrderError(f"{o.aircraft}: not a search aircraft")
    if not state.is_day():
        raise OrderError("searches launch in daylight only")
    if not u.can_operate_aircraft:
        raise OrderError(f"{u.name}: cannot launch aircraft")
    radius = min(o.radius_nm or at.search_radius_nm, at.search_radius_nm)
    pool, name, ship = u.air, u.name, None
    if isinstance(u, TaskForce) and state.needs_deck(o.aircraft):
        ship, d = _carrier(u, o.ship)
        if ship.deck_out:
            raise OrderError(f"{ship.name}: cannot launch aircraft")
        pool, name = d.below, ship.name
    have = _available(state, u, o.aircraft) if isinstance(u, Airbase) else pool.get(o.aircraft, 0)
    if have < o.count:
        raise OrderError(f"{name}: only {have} {o.aircraft} available")
    if ship is not None:
        deck.queue_scouts(state, ship, o.aircraft, o.count, o.bearing_from, o.bearing_to, radius)
        return
    take_planes(pool, {o.aircraft: o.count})
    _start_search(state, u, None, ScoutPrep(aircraft=o.aircraft, count=o.count, bearing_from=o.bearing_from,
                                            bearing_to=o.bearing_to, radius_nm=radius))


def _start_search(state: GameState, u: Unit, ship: str | None, q: ScoutPrep) -> None:
    state.searches.append(SearchMission(
        id=state.new_id("S", u.side), side=u.side, source_id=u.id, ship=ship, aircraft=q.aircraft, count=q.count,
        origin=u.pos, bearing_from=q.bearing_from, bearing_to=q.bearing_to, radius_nm=q.radius_nm,
        launched_at=state.time,
    ))


def _aim(state: GameState, side: Side, at: Pos, aircraft: Planes, contact_id: str | None, point: Pos | None,
         delay: timedelta = timedelta(0)) -> tuple[Pos, float, float]:
    """(where to fly, distance, reach) for a strike that leaves after `delay`."""
    speed = min(state.aircraft_types[k].speed_kn for k in aircraft)
    reach = min(state.aircraft_types[k].strike_radius_nm for k in aircraft)
    if point is not None:
        return point, distance_nm(at, point), reach
    c = next((c for c in state.contacts if c.id == contact_id and c.side is side), None)
    if c is None:
        raise OrderError(f"{contact_id}: no such contact")
    # Aim where the contact should be on arrival (two passes of dead reckoning is plenty).
    aim, _ = estimate(c, state.time + delay)
    for _ in range(2):
        arrive = state.time + delay + timedelta(hours=distance_nm(at, aim) / speed)
        aim, _ = estimate(c, arrive)
    return aim, distance_nm(at, aim), reach


def _check_strike_types(state: GameState, aircraft: Planes) -> None:
    for k in aircraft:
        at = state.aircraft_types.get(k)
        if at is None or at.strike_radius_nm <= 0:
            raise OrderError(f"{k}: not a strike aircraft")


def _apply_strike(state: GameState, side: Side, o: StrikeOrder, out: list[Event]) -> None:
    u = _own_unit(state, side, o.source_id)
    if isinstance(u, TaskForce):
        _prepare_strike(state, u, o)
        return
    if not state.is_day():
        raise OrderError("strikes launch in daylight only")
    if not u.can_operate_aircraft:
        raise OrderError(f"{u.name}: cannot launch aircraft")
    aircraft = add_planes(o.aircraft)
    if not aircraft:
        raise OrderError("strike has no aircraft")
    _check_strike_types(state, aircraft)
    for k, n in aircraft.items():
        if _available(state, u, k) < n:
            raise OrderError(f"{u.name}: only {_available(state, u, k)} {k} available")
    aim, d_nm, reach = _aim(state, side, u.pos, aircraft, o.contact_id, o.aim)
    if d_nm > reach:
        raise OrderError(f"target at {d_nm:.0f} nm, strike radius {reach:.0f} nm")
    take_planes(u.air, aircraft)
    _depart(state, u, state.new_id("K", side), aircraft, {}, o.contact_id, aim, out)


def _launch_minutes(sizes: Iterable[tuple[Ship, Planes]]) -> int:
    """How long the carriers of a strike need to launch it, side by side."""
    return max((deck.move_minutes(c, sum(a.values())) for c, a in sizes if deck.rate(c)), default=0)


def _check_target(state: GameState, tf: TaskForce, parts: list[tuple[Ship, Planes]], contact_id: str | None, aim: Pos | None) -> None:
    """A contact out of reach is allowed: the group can close, or a newer report can come in."""
    if contact_id is None and aim is None:
        return
    place, _ = wind.launch_place(state, tf, _launch_minutes(parts))
    _, d_nm, reach = _aim(state, tf.side, place, add_planes(*(a for _, a in parts)), contact_id, aim)
    if aim is not None and d_nm > reach:
        raise OrderError(f"target at {d_nm:.0f} nm, strike radius {reach:.0f} nm")


def _prepare_strike(state: GameState, tf: TaskForce, o: StrikeOrder) -> None:
    parts = {ship: p for ship, x in o.parts.items() if (p := add_planes(x))}
    aircraft = add_planes(*parts.values())
    if not aircraft:
        raise OrderError("strike has no aircraft")
    _check_strike_types(state, aircraft)
    for name, x in parts.items():
        c, d = _carrier(tf, name)
        if c.deck_out:
            raise OrderError(f"{name}: cannot launch aircraft")
        if d.strike is not None:
            raise OrderError(f"{name}: strike {d.strike.id} is already in preparation")
        if (n := sum(x.values())) > deck.limit(c):
            raise OrderError(f"{name}: {n} aircraft requested, {deck.limit(c)} fit on deck")
        for k, n in x.items():
            if d.below.get(k, 0) < n:
                raise OrderError(f"{name}: only {d.below.get(k, 0)} {k} available")
    _check_target(state, tf, [(_carrier(tf, name)[0], x) for name, x in parts.items()], o.contact_id, o.aim)
    strike_id = state.new_id("K", tf.side)
    for name, x in parts.items():
        deck.start_strike(state, _carrier(tf, name)[0], strike_id, x, when=o.when, contact_id=o.contact_id, aim=o.aim)


def _apply_deck(state: GameState, side: Side, o: DeckOrder) -> None:
    tf = _own_unit(state, side, o.tf_id)
    if not isinstance(tf, TaskForce):
        raise OrderError(f"{o.tf_id}: not a task force")
    c, d = _carrier(tf, o.ship)
    if o.action in ("strike_first", "landings_first"):
        d.landings_first = o.action == "landings_first"
        return
    p = d.strike
    if p is None:
        raise OrderError(f"{c.name}: no strike in preparation")
    if p.launching:
        raise OrderError(f"{c.name}: strike {p.id} is launching")
    if o.action == "clear":
        deck.clear(c)
    elif o.action == "stand_down":
        deck.stand_down(state, c)
    elif o.action == "launch_now":
        if not p.up:
            raise OrderError(f"{c.name}: no strike aircraft on deck")
        why = "daylight" if not state.is_day() else strike_block(state, tf, p, only_up=True)
        if why is not None:
            raise OrderError(f"{c.name}: strike {p.id} cannot launch. {WHY[why]}")
        deck.launch_now(state, tf, c)
    else:
        if p.standing_down:
            raise OrderError(f"{c.name}: strike {p.id} is standing down")
        parts = [(x, q.aircraft) for x in tf.carriers if (q := deck.deck_of(x).strike) and q.id == p.id and not q.standing_down]
        _check_target(state, tf, parts, o.contact_id, o.aim)
        for q in deck.parts_of(tf, p.id):
            if q.standing_down:
                continue
            if o.contact_id is not None or o.aim is not None:
                q.contact_id, q.aim = o.contact_id, o.aim
            q.when, q.told = o.when or q.when, None
            q.clearing = q.when == "below" and bool(q.up)


def _depart(state: GameState, u: Unit, strike_id: str, aircraft: Planes, parts: dict[str, Planes],
            contact_id: str | None, aim: Pos, out: list[Event]) -> None:
    speed = min(state.aircraft_types[k].speed_kn for k in aircraft)
    d_nm = distance_nm(u.pos, aim)
    m = StrikeMission(
        id=strike_id, side=u.side, source_id=u.id, contact_id=contact_id, aircraft=aircraft, parts=parts, aim=aim,
        launched_at=state.time, arrive_at=_ceil_tick(state, state.time + timedelta(hours=d_nm / speed)),
    )
    state.strikes.append(m)
    against = f"contact {contact_id}" if contact_id else fmt_pos(aim)
    _emit(state, out, "strike_launched",
          f"Strike {m.id} launched from {u.name}: {sum(aircraft.values())} aircraft against {against}, "
          f"{d_nm:.0f} nm.", u.side, refs={"strike": m.id, **({"contact": contact_id} if contact_id else {})},
          facts={"by": u.name, "planes": str(sum(aircraft.values()))})


WHY = {
    "ready": "It is on deck and waits for your order.",
    "no_target": "It has no target.",
    "range": "The target is out of reach.",
    "daylight": "Strikes launch in daylight only.",
    "room": "It waits for room on deck.",
    "landings": "It waits for planes to land.",
}


def strike_block(state: GameState, tf: TaskForce, p: StrikePrep, at: datetime | None = None, *,
                 only_up: bool = False) -> deck.Reason | None:
    """Why this strike has no target that it can reach after a launch that starts at `at` (now), or None.

    With `only_up`, the planes that are still below stay behind.
    """
    if p.contact_id is None and p.aim is None:
        return "no_target"
    sizes = [(x, q.up if only_up else q.aircraft) for x in tf.carriers
             if (q := deck.deck_of(x).strike) and q.id == p.id and (q is p or not q.standing_down) and not x.deck_out and (q.up or not only_up)]
    planes = add_planes(*(a for _, a in sizes)) or p.aircraft
    place, minutes = wind.launch_place(state, tf, _launch_minutes(sizes), at)
    try:
        _, d_nm, reach = _aim(state, tf.side, place, planes, p.contact_id, p.aim, timedelta(minutes=minutes))
    except OrderError:
        return "no_target"
    return "range" if d_nm > reach else None


def strike_home_at(m: StrikeMission) -> datetime:
    """A strike still on its way out needs the same time to come back."""
    return m.return_at or m.arrive_at + (m.arrive_at - m.launched_at)


def search_home_at(state: GameState, m: SearchMission) -> datetime:
    return m.launched_at + timedelta(hours=2 * m.radius_nm / state.aircraft_types[m.aircraft].speed_kn)


def due_home(state: GameState, tf: TaskForce) -> dict[str, datetime]:
    """When each carrier's next strike or scouts come back."""
    due: dict[str, datetime] = {}
    for m in state.strikes:
        if m.source_id == tf.id:
            t = strike_home_at(m)
            for name in (n for n, p in m.parts.items() if any(p.values())):
                due[name] = min(t, due.get(name, t))
    for q in state.searches:
        if q.source_id == tf.id and q.ship is not None:
            t = search_home_at(state, q)
            due[q.ship] = min(t, due.get(q.ship, t))
    return due


def apply_orders(state: GameState, side: Side, orders: Orders, out: list[Event]) -> None:
    for mo in orders.moves:
        _apply_move(state, side, mo)
    for co in orders.cap:
        _apply_cap(state, side, co)
    for do in orders.decks:
        _apply_deck(state, side, do)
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


def _launch_aim(state: GameState, tf: TaskForce, strike_id: str, to: Target) -> Pos:
    """Where a strike that is taking off will fly, with the rest of its launch time included."""
    left = [(c, p.up) for c in tf.carriers if (p := deck.deck_of(c).strike) and p.id == strike_id and p.launching]
    planes = add_planes(*tf.forming[strike_id].values(), *(up for _, up in left))
    place, minutes = wind.launch_place(state, tf, _launch_minutes(left))
    return _aim(state, tf.side, place, planes, to.contact_id, None, timedelta(minutes=minutes))[0]


def _upwind(state: GameState, out: list[Event]) -> None:
    """Before the ships move: which forces run into the wind in this tick to launch a strike."""
    start = state.time - timedelta(minutes=state.tick_minutes)
    if (deg := wind.wind_from(state, start)) is None:
        return
    for tf in state.task_forces:
        if not tf.carriers or not deck.begin(state, tf, lambda t, p: strike_block(state, t, p, start)):
            continue
        ran, turning = wind.running(tf, start), wind.needs_turn(tf, deg, start)
        tf.upwind = Upwind(deg=deg, speed_kn=wind.run_speed(tf), turning=turning, until=state.time)
        if not ran:
            ids = sorted({p.id for c in tf.carriers if (p := deck.deck_of(c).strike) and p.launching})
            _emit(state, out, "into_wind", f"{tf.name} {'turns' if turning else 'runs'} into the wind ({wind.words(deg)}) "
                  f"to launch strike {' and '.join(ids)}.", tf.side, refs={"tf": tf.id})


def _decks(state: GameState, out: list[Event]) -> None:
    """One tick of crew work on every carrier."""
    deg = wind.wind_from(state)
    for tf in state.task_forces:
        if not tf.carriers and not tf.forming:
            continue
        turn = state.tick_minutes if deg is not None and wind.needs_turn(tf, deg, state.time) else 0
        o = deck.work(state, tf, due=due_home(state, tf), can_launch=lambda t, p: strike_block(state, t, p), turn_minutes=turn)
        for strike_id, to in tf.forming_to.items():
            if to.aim is None:  # the launch has just started: later reports do not reach the pilots
                to.aim = _launch_aim(state, tf, strike_id, to)
        for strike_id in o.departed:
            parts, to = tf.forming.pop(strike_id), tf.forming_to.pop(strike_id)
            aircraft = add_planes(*parts.values())
            assert to.aim is not None
            _depart(state, tf, strike_id, aircraft, parts, to.contact_id, to.aim, out)
        for ship, q in o.scouts_away:
            _start_search(state, tf, ship, q)
        for ship, r in o.landed:
            more = any(x.label == r.label for c in tf.carriers for x in deck.deck_of(c).returning)
            if r.kind != "patrol" and not more:
                _emit(state, out, "strike_recovered" if r.kind == "strike" else "search_returned",
                      f"{r.label}: landed on {ship}.", tf.side)
        for ship, r in o.lost_patience:
            _divert(state, tf.side, tf.pos, r.aircraft, f"{r.label} of {ship}", r.kind, out, not_to=tf, ship=ship)
        for ship, why in o.waiting:
            p = next((deck.deck_of(c).strike for c in tf.carriers if c.name == ship), None)
            if p is not None and p.told != why:
                p.told = why
                _emit(state, out, "strike_ready" if why == "ready" else "strike_waiting",
                      f"{ship}: strike {p.id} is armed. {WHY[why]}", tf.side, refs={"tf": tf.id, "ship": ship})


def _move(state: GameState, hours: float, out: list[Event]) -> None:
    for tf in state.task_forces:
        if tf.upwind is not None and tf.afloat and wind.running(tf, state.time):
            tf.pos = wind.run(tf.pos, tf.upwind.deg, tf.upwind.speed_kn * hours, state.area)
            continue
        if tf.waypoint is None or tf.speed_kn == 0 or not tf.afloat:
            continue
        if wind.running(tf, state.time - timedelta(hours=hours)) and not (tf.route and sea.clear(tf.pos, tf.route[0])):
            tf.route = []  # the run took it off its route
        _plot(state, tf)
        run = tf.speed_kn * hours
        was_inside = state.area is not None and state.area.contains(tf.pos)
        while tf.route and run >= (left := distance_nm(tf.pos, tf.route[0])):
            run -= left
            tf.pos = tf.route.pop(0)
        if not tf.route:
            tf.waypoint, tf.speed_kn = None, 0
            _emit(state, out, "waypoint", f"{tf.name} reached its waypoint at {fmt_pos(tf.pos)}.", tf.side)
        else:
            tf.pos = destination(tf.pos, bearing_deg(tf.pos, tf.route[0]), run)
        if was_inside and not state.area.contains(tf.pos):
            _emit(state, out, "left_area", f"{tf.name} left the game area at {fmt_pos(tf.pos)}.", tf.side, refs={"tf": tf.id})


def _report(state: GameState, m: SearchMission, tf: TaskForce, rng: random.Random, out: list[Event]) -> None:
    err = abs(rng.gauss(0, 12)) + 3
    pos = destination(tf.pos, rng.uniform(0, 360), err)
    course, speed = _motion(state, tf)
    course = (course + rng.gauss(0, 20)) % 360
    speed = max(0.0, round(speed + rng.gauss(0, 3)))
    desc = _describe(tf, rng)
    c = _set_contact(state, m.side, tf, pos, course, speed, err, desc)
    src = state.unit(m.source_id)
    _emit(state, out, "sighting",
          f"Search {m.id} ({src.name if src else '?'}) reports {desc} at {fmt_pos(pos)}{where_words(pos)}, "
          f"course {course:03.0f}, speed {speed:.0f}. Contact {c.id}.{_good_look(state, m, tf, desc)}{_at_work(state, tf)}", m.side,
          refs={"contact": c.id}, facts={"by": src.name if src else "?", "seen": desc})
    # Snoopers were often seen. Draw from a separate stream so the finder's luck does not change.
    if _rng(state, f"snoop:{m.id}:{tf.id}").random() < SNOOPER_SPOTTED_P:
        came_from = bearing_deg(tf.pos, m.origin)
        _emit(state, out, "snooper",
              f"{tf.name} sighted an enemy scout plane, probably from the {compass(came_from)}. "
              f"Assume we have been reported.", tf.side, refs={"bearing": f"{came_from:.0f}", "tf": tf.id},
              facts={"group": tf.name})


def _full_deck(tf: TaskForce) -> bool:
    return any(deck.on_deck(c) >= SEEN_ON_DECK for c in tf.carriers if c.deck)


def _good_look(state: GameState, m: SearchMission, tf: TaskForce, desc: str) -> str:
    """What scouts say about the decks. Says nothing unless they reported carriers."""
    if "carrier" not in desc or state.front_over(tf.pos) or _rng(state, f"look:{m.id}:{tf.id}").random() >= GOOD_LOOK_P:
        return ""
    return " Planes on deck." if _full_deck(tf) else " Decks clear."


def _at_work(state: GameState, tf: TaskForce) -> str:
    """What a sighting adds about transports. Cloud hides it."""
    return " Unloading." if at_objective(tf) and unloading(tf, state.time) and not state.front_over(tf.pos) else ""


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
    return find_nm(state, tf.pos, state.time)


def find_nm(state: GameState, pos: Pos, at: datetime) -> float:
    """How close a strike must come to a group at this place and time to find it."""
    nm = ACQUIRE_NM_DAY if state.is_day(at) else ACQUIRE_NM_NIGHT
    f = state.front_over(pos, at)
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
            _land(state, m.side, m.source_id, m.origin, {m.aircraft: m.count}, f"Search {m.id}", "search", out, home=m.ship)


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
        _emit(state, out, "strike_missed", f"Strike {m.id} found nothing at {fmt_pos(m.aim)} and is returning.", m.side,
              facts={"by": _sender(state, m)})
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


def _sender(state: GameState, m: StrikeMission) -> str:
    """The name of the force that a strike left from."""
    src = state.unit(m.source_id)
    return src.name if src else m.source_id


def _turn_home(state: GameState, m: StrikeMission) -> None:
    src = state.unit(m.source_id)
    home = src.pos if src else m.aim
    speed = min(state.aircraft_types[k].speed_kn for k in m.aircraft) if m.aircraft else 150
    m.phase = "inbound"
    m.return_at = _ceil_tick(state, state.time + timedelta(hours=distance_nm(m.aim, home) / speed))


def _apply_result(state: GameState, e: Engagement, r: EngagementResult, out: list[Event], tell: Side | None = None) -> None:
    m = next(s for s in state.strikes if s.id == e.strike_id)
    for k, n in r.attacker_losses.items():
        n = min(n, m.aircraft.get(k, 0))
        m.aircraft[k] = m.aircraft.get(k, 0) - n
        for _ in range(n if m.parts else 0):  # one at a time, from the carrier with the most of that type
            take_planes(max(m.parts.values(), key=lambda p: p.get(k, 0)), {k: 1})
    for k, n in r.cap_losses.items():
        for tf_id in e.covering_tfs:
            tf = state.tf(tf_id)
            if tf is None or n <= 0:
                continue
            for c in tf.carriers:
                for p in c.deck.patrols if c.deck else []:
                    take = min(n, p.aircraft.get(k, 0))
                    take_planes(p.aircraft, {k: take})
                    n -= take
    target = state.tf(e.target_tf)
    assert target is not None
    full = _full_deck(target)
    hit, sunk = _damage_tf(state, target, r.hits, _rng(state, f"hits:{e.id}"), out, battle=e.id, tell=tell)

    defender = target.side
    lost_att = sum(r.attacker_losses.values())
    lost_cap = sum(r.cap_losses.values())
    _emit(state, out, "attack",
          f"{target.name} under air attack by {sum(e.attackers.values())} aircraft. "
          f"Hit: {', '.join(hit) or 'none'}. Sunk: {', '.join(sunk) or 'none'}. "
          f"CAP lost {lost_cap}; claimed {lost_att} attackers.", defender,
          facts={"role": "defender", "group": target.name, "planes": str(sum(e.attackers.values())),
                 "hit": ", ".join(hit), "sunk": ", ".join(sunk)})
    _emit(state, out, "attack",
          f"Strike {m.id} attacked an enemy group at {fmt_pos(e.pos)}: "
          f"{len(hit) + len(sunk)} ship{'' if len(hit) + len(sunk) == 1 else 's'} seen hit{', a ship seen sinking' if sunk else ''}. "
          f"{lost_att} of ours lost.{' Planes seen on deck.' if full else ''}", m.side,
          facts={"role": "attacker", "by": _sender(state, m), "hits": str(len(hit) + len(sunk)),
                 "sinking": "yes" if sunk else "no", "lost": str(lost_att)})
    for name in sunk:
        _emit(state, out, "ship_sunk", f"{name} has sunk.", defender, facts={"ship": name})
    if any(m.aircraft.values()):
        _turn_home(state, m)
    else:
        state.strikes.remove(m)


def _hit(ship: Ship, report: HitReport | Hit, at: datetime, rng: random.Random) -> None:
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


def _burn(state: GameState, tf: TaskForce, ship: Ship, points: dict[str, int], battle: str, out: list[Event],
          *, tell: Side | None = None) -> None:
    """Planes caught aboard burn: more damage to the ship, and planes destroyed."""
    rng = _rng(state, f"fire:{battle}:{ship.name}")
    room = ship.ratings.capacity
    on_deck, armed = deck.caught(ship)
    fire = 0
    fires = []
    for cause, planes, where in (("bomb", on_deck, "aircraft burned on deck"), ("torpedo", armed, "armed aircraft burned below")):
        before = ship.damage
        extra = deck.fire_points(points.get(cause, 0), planes, deck.limit(ship))
        if extra and before < room:
            _hit(ship, Hit(cause="fire", points=extra), state.time, rng)
            fire += ship.damage - before
            fires.append(f"{ship.name}: {where}. {_points(ship.damage - before)} of damage.")
    for text in fires:
        _emit(state, out, "attack", text, *dict.fromkeys([tf.side, *([tell] if tell else [])]),
              facts={"role": "fire", "ship": ship.name})
    if ship.sunk:
        return  # the rest go down with her
    torpedo = points.get("torpedo", 0)
    lost = _destroy(ship, PLANES_PER_POINT * (sum(points.values()) - torpedo + fire), ("deck", "armed", "below"), rng)
    lost += _destroy(ship, PLANES_PER_POINT * torpedo, ("armed", "below", "deck"), rng)
    if lost:
        _emit(state, out, "aircraft_lost", f"{lost} aircraft destroyed aboard {ship.name}.", tf.side)


def _points(n: int) -> str:
    return f"{n} more point{'' if n == 1 else 's'}"


def _destroy(ship: Ship, n: int, order: tuple[str, ...], rng: random.Random) -> int:
    """Destroy up to `n` planes, one place aboard after another. Returns how many."""
    d = deck.deck_of(ship)
    lost = 0
    for place in order:
        while lost < n:
            p = d.strike
            below = add_planes(p.aircraft) if p else {}
            take_planes(below, p.up if p else {})
            scouts = [{q.aircraft: q.count - q.up} for q in d.scouts]
            pools = {"deck": [*([p.up] if p else []), *(x.aircraft for x in d.landed)], "armed": [below],
                     "below": [d.below, *scouts]}[place]
            there = [(pool, k) for pool in pools for k in sorted(pool) for _ in range(pool[k])]
            if not there:
                break
            pool, k = rng.choice(there)
            take_planes(pool, {k: 1})
            if p and (pool is p.up or pool is below):
                take_planes(p.aircraft, {k: 1})
            for q, waiting in zip(d.scouts, scouts, strict=True):
                q.count -= pool is waiting
            lost += 1
    d.scouts = [q for q in d.scouts if q.count]
    d.landed = [x for x in d.landed if x.aircraft]
    if d.strike and not d.strike.aircraft:
        d.strike = None
    elif d.strike and not d.strike.up and not d.strike.launching:
        d.strike.ready_at = None
    return lost


def _damage_tf(state: GameState, tf: TaskForce, hits: list[HitReport], rng: random.Random,
               out: list[Event], *, battle: str | None = None, tell: Side | None = None) -> tuple[list[str], list[str]]:
    """Apply hits by ship name. Returns (hit, sunk) names. Aircraft go down with their carrier.

    `battle` is the id of an air battle: only there do planes aboard burn. `tell` also hears of the fires.
    """
    hit: list[str] = []
    sunk: list[str] = []
    for ship in tf.ships:
        mine = [h for h in hits if h.ship == ship.name]
        if not mine or ship.sunk:
            continue
        for h in mine:
            _hit(ship, h, state.time, rng)
        if battle and ship.deck:
            points: dict[str, int] = {}
            for h in mine:
                points[h.cause] = points.get(h.cause, 0) + h.points
            _burn(state, tf, ship, points, battle, out, tell=tell)
        (sunk if ship.sunk else hit).append(ship.name)
    for c in (s for s in tf.ships if s.name in sunk and s.deck):
        assert c.deck is not None
        lost, up = sum(c.deck.aboard.values()), c.deck.in_air
        c.deck = Deck()
        if lost:
            _emit(state, out, "aircraft_lost", f"{lost} aircraft lost with {c.name}.", tf.side)
        _land(state, tf.side, tf.id, tf.pos, up, f"Aircraft of {c.name}", "strike", out)
    return hit, sunk


def _strikes(state: GameState, resolver: Resolver, rng: random.Random, out: list[Event]) -> None:
    for m in list(state.strikes):
        if m.phase == "outbound" and state.time >= m.arrive_at:
            _engage(state, m, resolver, rng, out)
        elif m.phase == "inbound" and m.return_at is not None and state.time >= m.return_at:
            state.strikes.remove(m)
            src = state.unit(m.source_id)
            for home, planes in m.parts.items() or [(None, m.aircraft)]:
                _land(state, m.side, m.source_id, src.pos if src else m.aim, planes, f"Strike {m.id}", "strike", out, home=home)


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
    course, speed = _motion(state, tgt)
    course = (course + rng.gauss(0, 10)) % 360
    speed = max(0.0, round(speed + rng.gauss(0, 2)))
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
          f"{obs.name}: {HOW[way]} enemy ships, {desc}, at {fmt_pos(pos)}{where_words(pos)}, bearing {brg:03.0f}, {rng_nm:.0f} nm. "
          f"Contact {c.id}.{_at_work(state, tgt)}", obs.side, refs={"contact": c.id}, facts={"group": obs.name, "seen": desc})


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
              f"Enemy ships seen hit: {len(e_hit) + len(e_sunk)}{', a ship seen sinking' if e_sunk else ''}.", side,
              facts={"group": tf.name, "seen": seen_as[side]})
        for name in sunk:
            _emit(state, out, "ship_sunk", f"{name} has sunk.", side, facts={"ship": name})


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


def _unload(state: GameState, fought: set[str], out: list[Event]) -> None:
    """Transports at anchor at their objective put loads ashore. It needs no order."""
    for tf in state.task_forces:
        was = tf.landing is not None and state.time >= tf.landing.anchored_at + ANCHOR
        if tf.id in fought or not at_objective(tf) or not to_land(tf):
            if was:
                _emit(state, out, "unload_stopped", f"{tf.name} stopped unloading. {_ashore(tf)}",
                      tf.side, refs={"tf": tf.id}, facts={"group": tf.name})
            tf.landing = None
        elif tf.landing is None:
            tf.landing = Landing(anchored_at=state.time, next_load_at=state.time + ANCHOR + LOAD_TIME)
        elif state.time >= tf.landing.next_load_at:
            for ship in to_land(tf):
                ship.loads += 1
            tf.landing.next_load_at += LOAD_TIME
            if not to_land(tf):
                tf.landing = None
                _emit(state, out, "unload_done", f"{tf.name} has unloaded. {_ashore(tf)}",
                      tf.side, refs={"tf": tf.id}, facts={"group": tf.name})
        elif state.time - timedelta(minutes=state.tick_minutes) < tf.landing.anchored_at + ANCHOR <= state.time:
            _emit(state, out, "unload_started", f"{tf.name} started to unload.",
                  tf.side, refs={"tf": tf.id}, facts={"group": tf.name})


def _ashore(tf: TaskForce) -> str:
    boats = [s for s in tf.afloat if s.type == "AP"]
    return " ".join(f"{s.name}: {s.loads} of {LOADS} loads ashore." for s in boats)


def _base_watch(state: GameState, out: list[Event]) -> None:
    """An airbase reports enemy ships close by. The words are the same if they unload or not."""
    if not state.is_day():
        return
    for b in state.airbases:
        for tf in state.task_forces:
            if tf.side is b.side or not tf.afloat or distance_nm(b.pos, tf.pos) > BASE_WATCH_NM or state.front_over(tf.pos):
                continue
            key = f"{b.id}|{tf.id}"
            last = state.surface_seen.get(key)
            if last is not None and state.time - last < timedelta(minutes=BASE_REPORT_MINUTES):
                continue
            state.surface_seen[key] = state.time
            rng = _rng(state, f"base:{b.id}:{tf.id}")
            desc = _describe(tf, rng)
            c = _close_contact(state, b.side, tf, 1.0, desc, rng)
            _emit(state, out, "sighting", f"{b.name} reports {desc} at {fmt_pos(c.reported_pos)}{where_words(c.reported_pos)}. "
                  f"Contact {c.id}.", b.side, refs={"contact": c.id}, facts={"by": b.name, "seen": desc})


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
    on_tick: Callable[[GameState], None] | None = None,
) -> StepResult:
    """Apply orders, then run up to `minutes` of game time. Never mutates the input state.

    `on_tick` sees the live state after each tick. It must not keep or change it.
    """
    if state.pending:
        raise EngineError("tabletop engagement pending; call resolve_pending first")
    from flattop.forecast import deck_warnings  # the forecast runs this module's own code

    s = state.model_copy(deep=True)
    out: list[Event] = []
    for side in sorted(orders or {}):
        apply_orders(s, side, (orders or {})[side], out)
    plot(s)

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
        _upwind(s, out)
        _move(s, hours, out)
        fought = _surface(s, start, surface, out)
        _unload(s, fought, out)
        _base_watch(s, out)
        _decks(s, out)
        for tf, ship, text in deck_warnings(s):
            _emit(s, out, "deck_warning", text, tf.side, refs={"tf": tf.id, "ship": ship.name})
        _search(s, rng, out)
        _strikes(s, resolver, rng, out)
        _damage_control(s, hours, fought, out)
        _refresh_pending(s)
        if on_tick:
            on_tick(s)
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


def resolve_pending(state: GameState, engagement_id: str, result: EngagementResult | SurfaceResult,
                    *, tell: Side | None = None) -> StepResult:
    """Feed a tabletop result back in. After an air attack the strike turns for home.

    `tell` is the player who fought the battle alone: that side also learns of the fires it caused.
    """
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
        _apply_result(s, e, result, out, tell)
    _refresh_pending(s)
    return StepResult(state=s, events=out, interrupted=bool(s.pending))
