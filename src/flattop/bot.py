"""Solo opponent. It reads only its own `SideView`, exactly what a human on that side would see.

Doctrine, kept deliberately simple:
- Carriers hold a third of their fighters on CAP.
- With no fresh carrier contact, each unit keeps one search aloft, aimed at its best guess of the enemy.
- With a fresh contact in range, launch every bomber that can reach it, escorted by half the free fighters.
- Flight decks: at night, each carrier group arms one deckload on one carrier and keeps it below,
  without the types that would reach much less far than the others. By day a fresh
  contact in reach brings it up and out, and the free carriers arm for the same target. A strike whose report goes
  stale goes back below. Decks take landings first while no enemy carrier is known, and strikes first after that,
  except on a carrier with a warning that planes are due to a closed deck.
- Floatplanes search first. Carrier planes search only from a group that has none.
- Carrier groups close on a known enemy carrier until it is inside strike range (by day, and overnight to
  open the next morning at about strike range), and retire away from the enemy once half their decks are out.
- Weather: a threatened carrier group with nothing to close on slips under nearby cloud and keeps pace
  with it; a crippled group retires into cloud if there is some on the way out. Old reports of a group
  under cloud are not worth a strike (it will not be found), so the scouts go back instead, and with no
  other lead they look into nearby fronts first.
- Carrier groups avoid night surface action: after dark, any fresh contact within two hours' steaming
  (about 60 nm) sends them directly away from it.
- Surface groups (warships, no carrier decks):
  - At dusk and at night, a group of warships only goes after the best fresh contact it can reach before
    dawn at full speed, aimed at the intercept point.
  - A group with transports keeps its mission instead: it runs for its scenario `objective` at transport
    speed, by day and by night, unless enemy carriers threaten it. With no objective it keeps its orders.
  - By day, a surface group inside enemy carrier air reach (the longest dive or torpedo bomber radius)
    hides under nearby cloud, else steams directly out of reach. Otherwise it keeps its orders.
  - A crippled surface group (more than half its ships hit or sunk) retires as a crippled carrier group does.
- Wind: the reach of a carrier strike counts from where the group will be after its run into the wind. The bot does not
  plan its course for the wind.
- Land: every course goes around it, as for a player. A group that runs from a threat with land behind it takes the
  open course that ends farthest from the threat.
- Landings: transports stay at their objective to unload. Carriers that can reach them by day drive them off, unless
  STAY_HOURS or less remain. When all is ashore they go home. With no enemy carrier known, carrier groups cover a
  landing of their own side, and close on enemy transports as they do on carriers.
- Open play (a view with a list of possible targets):
  - A defender works out the likely targets from the newest report of transports. Its carriers wait where they can reach
    all of them soonest, its searches take turns over them, and surface groups go for the best one, to be there at night.
    It searches until it finds the transports, also when it knows carriers, and its carriers close on them first.
  - An attacker's carriers keep on the enemy's side of the landing force until its cover starts. Surface groups sail
    ahead of it, guard the beach, and go home when it has landed all or can land no more.
- No group leaves the game area. A retreat that would leave it turns along the edge, and a group with the enemy
  close in a corner stops there. A group that goes after ships outside waits at the edge; aircraft do not.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import pairwise
from math import ceil

from flattop import sea
from flattop.bot_open import (
    ON_TARGET_NM,
    defends,
    fresh_transports,
    likely_targets,
    own_side,
    sweep,
    target_axis,
    transport_report,
    waiting_point,
)
from flattop.contacts import intercept
from flattop.deck import limit, move_minutes
from flattop.geo import Area, Pos, bearing_deg, destination, distance_nm
from flattop.landing import hours_left, to_land, unloading
from flattop.model import Airbase, AircraftType, EventKind, Planes, Ship, TaskForce, add_planes, share_planes
from flattop.orders import CapOrder, DeckOrder, MoveOrder, Orders, SearchOrder, StrikeOrder
from flattop.view import ContactView, SideView, WeatherView
from flattop.wind import after_launch

# Events that make the bot re-plan mid-run. They never stop the player's clock (see `Store.interrupts`).
WAKE_ON: frozenset[EventKind] = frozenset(
    {"sighting", "snooper", "strike_recovered", "search_returned", "strike_missed", "surface_contact", "surface_action",
     "strike_waiting", "deck_warning", "dusk", "dawn", "unload_done"}
)
SNOOPER_MEMORY_MINUTES = 180
FRESH_MINUTES = 180  # older contacts are too vague to strike
CAP_SHARE = 1 / 3
ESCORT_SHARE = 0.5
RANGE_MARGIN = 0.95  # stay inside the strike radius; contacts drift
MIN_STRIKE = 6  # do not dribble out penny packets
SEARCH_SHARE = 0.25  # of scout-bombers, when no dedicated search aircraft are aboard
SEARCH_DEG_PER_PLANE = 10
DASH_KN = 24
CLOSE_TO = 0.8  # of strike radius: where a closing carrier group aims to sit
NIGHT_MEMORY_MINUTES = 12 * 60  # how old a carrier report may be and still be worth closing on overnight
RETIRE_NM = 300
HIDE_NM = 150  # how far beyond a front's edge a group will steam to get under it
HIDE_KN = 20
HIDE_MARGIN_NM = 15  # inside the edge by this much counts as hidden
KEEP_PACE_HOURS = 3  # a group under a drifting front aims where the centre will be this far ahead
CLOUD_STRIKE_MAX_AGE = 30  # minutes: an older report of a group under cloud is not worth a strike
SURFACE_KN = 30  # a warship group at full speed
TRANSPORT_KN = 10  # a group held to the speed of its transports
FAST_TRANSPORT_KN = 15  # in open play, when every transport is rated for FAST_RATED_KN or more
FAST_RATED_KN = 17
NIGHT_AVOID_NM = 2 * SURFACE_KN  # carriers keep at least two hours' steaming from enemy ships after dark
NIGHT_AVOID_RUN_NM = 100
WAY_OUT_NM = 30  # with the direct way blocked, look at least this far along the edge or the coast
OUT_OF_REACH_MARGIN_NM = 30
STAY_HOURS = 1  # a landing with no more than this to go is finished under threat
COVER_NM = 200  # how far from a landing its carriers wait
COVER_BAND_NM = 20
COVER_HOURS = 24  # how long before the landing they take their place
WAIT_BAND_NM = 30
GUARD_NM = 150  # how far from its landing force a carrier group waits, on the enemy's side
AHEAD_NM = 20  # how far a surface group sails ahead of its landing force
STATION_NM = 10  # this close to its place counts as in its place
NEAR_CARRIERS_NM = 60
EDGE_DEG = 0.1  # a course along the edge curves a little, so stay this far inside

Unit = TaskForce | Airbase
BOMBER_ROLES = ("dive", "torpedo", "level")


def _score(c: ContactView) -> float:
    d = c.description
    return ("carrier" in d) * 100 + ("transport" in d) * 20 - c.age_minutes / 10


def _front_at(w: WeatherView, v: SideView, hours: float) -> Pos | None:
    """Where the front's centre will be in `hours`, or None if it will have cleared."""
    if w.end and v.time + timedelta(hours=hours) >= w.end:
        return None
    return destination(w.centre, w.drift_deg, w.drift_kn * hours)


def _cloud_over(p: Pos, v: SideView, margin: float = 0) -> WeatherView | None:
    return next((w for w in v.weather if distance_nm(w.centre, p) <= w.radius_nm - margin), None)


def _recent_snoopers(v: SideView) -> list:
    return [e for e in v.log if e.kind == "snooper"
            and (v.time - e.time).total_seconds() <= SNOOPER_MEMORY_MINUTES * 60]


def _area(v: SideView) -> Area | None:
    return v.area and v.area.shrunk(EDGE_DEG)


def _run_from(tf: TaskForce, threat: Pos, goal: Pos, v: SideView, speed: float) -> MoveOrder:
    """Go to `goal`, straight away from `threat`. If that is outside the game area or land is in the way, go along the
    edge or the coast to the point that is farthest from the threat, and never by a course that closes on it. With no
    such point, stop."""
    area = _area(v)
    if sea.is_land(tf.pos) or (area is None or area.contains(goal)) and sea.clear(tf.pos, goal):
        return MoveOrder(tf_id=tf.id, waypoint=goal, speed_kn=speed)
    away, run = bearing_deg(threat, tf.pos), distance_nm(tf.pos, goal)
    points = [destination(tf.pos, b, max(run, WAY_OUT_NM)) for b in range(0, 360, 10)]
    points = [sea.reach(tf.pos, area.clamp(p) if area else p) for p in points]
    points = [p for p in points if distance_nm(tf.pos, p) > 10 and abs((bearing_deg(tf.pos, p) - away + 180) % 360 - 180) <= 90]
    if not points:
        return MoveOrder(tf_id=tf.id, waypoint=None, speed_kn=0)
    return MoveOrder(tf_id=tf.id, waypoint=max(points, key=lambda p: distance_nm(threat, p)), speed_kn=speed)


def _shelter(tf: TaskForce, v: SideView, ok=lambda p: True) -> MoveOrder | None:
    """Get under (or stay under) the nearest usable front. `ok` vetoes goals, e.g. out of strike range."""
    area = _area(v)
    for w in sorted(v.weather, key=lambda w: distance_nm(tf.pos, w.centre) - w.radius_nm):
        d = distance_nm(tf.pos, w.centre)
        if d > w.radius_nm + HIDE_NM:
            break
        if d <= w.radius_nm - HIDE_MARGIN_NM:  # hidden: keep pace with it
            if _front_at(w, v, 1) is None:
                continue  # clearing within the hour: look for another
            goal = _front_at(w, v, KEEP_PACE_HOURS) or w.centre
            if area and not area.contains(goal):
                return None
            if not w.drift_kn:
                return MoveOrder(tf_id=tf.id, waypoint=None, speed_kn=0)
            if not ok(goal):
                return None
            return MoveOrder(tf_id=tf.id, waypoint=goal, speed_kn=min(32, round(distance_nm(tf.pos, goal) / KEEP_PACE_HOURS, 1)))
        goal = w.centre
        for _ in range(2):  # lead a drifting front
            hours = max(0.0, distance_nm(tf.pos, goal) - w.radius_nm / 2) / HIDE_KN
            goal = _front_at(w, v, hours + 2)  # it must still be there two hours after we arrive
            if goal is None:
                break
        if goal is not None and ok(goal) and (area is None or area.contains(goal)):
            return MoveOrder(tf_id=tf.id, waypoint=goal, speed_kn=HIDE_KN)
    return None


def _search_axis(u: Unit, v: SideView, radius_nm: float = 0) -> float:
    """Best guess at where the enemy is. A defender in open play looks for the convoy: fresh transports, else the likely
    targets, whatever else is known. For all others: any contact, else where a recent snooper came from,
    else the nearest front within reach (where we would hide), else the way we are heading,
    else rotate by the hour."""
    if known := fresh_transports(v, FRESH_MINUTES) if defends(v) else _fresh(v) if v.targets else v.contacts:
        c = min(known, key=lambda c: distance_nm(u.pos, c.estimated_pos))
        return bearing_deg(u.pos, c.estimated_pos)
    if defends(v):
        return target_axis(v, u.pos, [x.id for x in [*v.task_forces, *v.airbases]].index(u.id) + v.time.hour)
    if snoops := _recent_snoopers(v):
        return float(snoops[-1].refs["bearing"])
    if v.targets and not isinstance(u, TaskForce) and any(
            t.objective and distance_nm(u.pos, t.objective) < ON_TARGET_NM for t in v.task_forces):
        return sweep(v, 2 * v.time.day + (v.time.hour + 1) // 3)  # another direction at dawn, at noon, at dusk and the next day
    if v.targets and (land := _landing_force(v)):  # the enemy comes to our landing
        return bearing_deg(u.pos, land.objective)
    fronts = [w for w in v.weather if 0 < distance_nm(u.pos, w.centre) <= radius_nm]
    if fronts:
        return bearing_deg(u.pos, min(fronts, key=lambda w: distance_nm(u.pos, w.centre)).centre)
    if isinstance(u, TaskForce) and u.waypoint and distance_nm(u.pos, u.waypoint) > 20:
        return bearing_deg(u.pos, u.waypoint)
    return (v.time.hour * 90) % 360


def _planes(u: Unit) -> Planes:
    return u.aboard if isinstance(u, TaskForce) else u.air


def _search(u: Unit, v: SideView, types: dict[str, AircraftType]) -> SearchOrder | None:
    ship = None
    planes = _planes(u)
    dedicated = [k for k, n in planes.items() if n > 0 and types[k].role == "search"]
    scouts = [k for k, n in planes.items() if n > 0 and types[k].role in BOMBER_ROLES and types[k].search_radius_nm > 0]
    if dedicated:
        k = max(dedicated, key=lambda k: types[k].search_radius_nm)
        count = planes[k]
    elif scouts:
        k = max(scouts, key=lambda k: planes[k])
        count = min(planes[k], max(2, round(planes[k] * SEARCH_SHARE)))
        if isinstance(u, TaskForce):
            home = max((c for c in u.carriers if c.deck and not c.deck_out), key=lambda c: c.deck.below.get(k, 0), default=None)
            if home is None or not home.deck.below.get(k):
                return None
            ship, count = home.name, min(count, home.deck.below[k])
    else:
        return None
    width = min(359, count * SEARCH_DEG_PER_PLANE)  # 359, not 360: equal bearings mean all-round
    axis = _search_axis(u, v, types[k].search_radius_nm)
    return SearchOrder(source_id=u.id, ship=ship, aircraft=k, count=count,
                       bearing_from=round(axis - width / 2) % 360, bearing_to=round(axis + width / 2) % 360)


def _ready(u: Unit) -> Planes:
    """Planes that a strike can take: only from decks that work."""
    if isinstance(u, TaskForce):
        return add_planes(*(c.deck.below for c in _free_decks(u)))
    return u.air


def _free_decks(tf: TaskForce) -> list[Ship]:
    """Carriers that work and have no strike in preparation."""
    return [c for c in tf.carriers if c.deck and not c.deck_out and c.deck.strike is None]


def _parts(tf: TaskForce, aircraft: Planes) -> dict[str, Planes]:
    """Share a strike among the carriers by what each one has."""
    decks = _free_decks(tf)
    out: dict[str, Planes] = {}
    for k, n in aircraft.items():
        for c, x in zip(decks, share_planes(n, [c.deck.below.get(k, 0) for c in decks]), strict=True):
            if x:
                out.setdefault(c.name, {})[k] = x
    for c in decks:
        if c.name in out:
            out[c.name] = _mix(out[c.name], limit(c))
    return out


def _leaves_from(u: Unit, v: SideView, planes: int) -> tuple[Pos, int]:
    """Where the last of these planes takes off, and in how many minutes, if all working carriers share them.

    With no wind: here and now, as the bot has always counted.
    """
    decks = [c for c in u.carriers if c.deck and not c.deck_out] if isinstance(u, TaskForce) else []
    if not decks or v.wind is None:
        return u.pos, 0
    each = ceil(planes / len(decks))
    return after_launch(u, v.wind.from_deg, max(move_minutes(c, min(each, limit(c))) for c in decks), v.time, v.area)


def _later(c: ContactView, minutes: int) -> Pos:
    """Where the contact is then, if it holds its course."""
    return destination(c.estimated_pos, c.reported_course, c.reported_speed_kn * minutes / 60) if minutes else c.estimated_pos


def _strike(u: Unit, c: ContactView, free_fighters: dict[str, int], v: SideView) -> StrikeOrder | None:
    types = v.aircraft_types
    bombers = {k: n for k, n in _ready(u).items() if n > 0 and types[k].role in BOMBER_ROLES and types[k].strike_radius_nm > 0}
    for _ in range(3):  # dropping slow or short-legged types changes the intercept; settle it
        if not bombers:
            return None
        speed = min(types[k].speed_kn for k in bombers)
        start, wait = _leaves_from(u, v, sum(bombers.values()) + int(sum(free_fighters.values()) * ESCORT_SHARE))
        aim = intercept(start, _later(c, wait), c.reported_course, c.reported_speed_kn, speed)
        d = distance_nm(start, aim)
        keep = {k: n for k, n in bombers.items() if d <= types[k].strike_radius_nm * RANGE_MARGIN}
        if keep == bombers:
            break
        bombers = keep
    else:
        return None
    if sum(bombers.values()) < MIN_STRIKE:
        return None
    escort = {k: int(n * ESCORT_SHARE) for k, n in free_fighters.items()
              if d <= types[k].strike_radius_nm * RANGE_MARGIN and types[k].speed_kn >= speed}
    aircraft = {**bombers, **{k: n for k, n in escort.items() if n}}
    if isinstance(u, TaskForce):
        return StrikeOrder(source_id=u.id, contact_id=c.id, parts=_parts(u, aircraft))
    return StrikeOrder(source_id=u.id, contact_id=c.id, aircraft=aircraft)


def _carriers(tf: TaskForce) -> tuple[int, int]:
    """(carrier decks we started with, decks still working)."""
    cv = [s for s in tf.ships if s.type in ("CV", "CVL")]
    return len(cv), sum(1 for s in cv if not s.sunk and not s.deck_out)


def _retire(tf: TaskForce, v: SideView, speed: float = DASH_KN) -> MoveOrder | None:
    """Into cloud on the way out, else away from the nearest known enemy, else toward the nearest friendly field."""
    if v.contacts:
        c = min(v.contacts, key=lambda c: distance_nm(tf.pos, c.estimated_pos))
        away = (bearing_deg(c.estimated_pos, tf.pos)) % 360
        if m := _shelter(tf, v, ok=lambda p: distance_nm(p, c.estimated_pos) > distance_nm(tf.pos, c.estimated_pos)):
            return m
        return _run_from(tf, c.estimated_pos, destination(tf.pos, away, RETIRE_NM), v, speed)
    if v.airbases:
        away = bearing_deg(tf.pos, min(v.airbases, key=lambda b: distance_nm(tf.pos, b.pos)).pos)
        return MoveOrder(tf_id=tf.id, waypoint=destination(tf.pos, away, RETIRE_NM), speed_kn=speed)
    return None


def _hours_to_dawn(v: SideView) -> float:
    dawn = datetime.combine(v.time.date(), v.daylight.sunrise, tzinfo=v.time.tzinfo)
    if dawn <= v.time:
        dawn += timedelta(days=1)
    return (dawn - v.time).total_seconds() / 3600


def _fresh(v: SideView) -> list[ContactView]:
    return [c for c in v.contacts if c.age_minutes <= FRESH_MINUTES]


def _avoid_at_night(tf: TaskForce, v: SideView) -> MoveOrder | None:
    """After dark, steam directly away from the nearest fresh contact inside NIGHT_AVOID_NM."""
    near = [c for c in _fresh(v) if distance_nm(tf.pos, c.estimated_pos) <= NIGHT_AVOID_NM]
    if v.is_day or not near:
        return None
    c = min(near, key=lambda c: distance_nm(tf.pos, c.estimated_pos))
    away = bearing_deg(c.estimated_pos, tf.pos)
    return _run_from(tf, c.estimated_pos, destination(tf.pos, away, NIGHT_AVOID_RUN_NM), v, DASH_KN)


def _crippled(tf: TaskForce) -> bool:
    return sum(1 for s in tf.ships if s.sunk or s.damage > 0) * 2 > len(tf.ships)


def _home(tf: TaskForce, v: SideView, speed: float) -> MoveOrder | None:
    home = min((b.pos for b in v.airbases), key=lambda p: distance_nm(tf.pos, p), default=None)
    if home is None or distance_nm(tf.pos, home) < 1:
        return None
    return MoveOrder(tf_id=tf.id, waypoint=home, speed_kn=speed)


def _transport_kn(tf: TaskForce, v: SideView) -> int:
    fast = v.targets and all(s.ratings.speed_kn >= FAST_RATED_KN for s in tf.afloat if s.type == "AP")
    return FAST_TRANSPORT_KN if fast else TRANSPORT_KN


def _surface_move(tf: TaskForce, v: SideView, types: dict[str, AircraftType]) -> MoveOrder | None:
    """Orders for a group with no carrier decks. None keeps its current orders."""
    transports = any(s.type == "AP" for s in tf.afloat)
    speed = _transport_kn(tf, v) if transports else SURFACE_KN
    if _crippled(tf):
        return _retire(tf, v, speed)
    if v.is_day:
        reach = max((t.strike_radius_nm for t in types.values() if t.role in ("dive", "torpedo")), default=0)
        threats = [c for c in _fresh(v) if "carrier" in c.description
                   and distance_nm(tf.pos, c.estimated_pos) <= reach + OUT_OF_REACH_MARGIN_NM]
        if threats and not (transports and unloading(tf, v.time) and hours_left(tf, v.time) <= STAY_HOURS):
            c = min(threats, key=lambda c: distance_nm(tf.pos, c.estimated_pos))
            if m := _shelter(tf, v):
                return m
            goal = destination(c.estimated_pos, bearing_deg(c.estimated_pos, tf.pos), reach + OUT_OF_REACH_MARGIN_NM)
            return _run_from(tf, c.estimated_pos, goal, v, speed)
        if not transports:
            return _open_surface(tf, v)
    if transports:
        if tf.objective is None:
            return None
        if not to_land(tf):
            return _home(tf, v, speed)
        if distance_nm(tf.pos, tf.objective) < 1:
            return MoveOrder(tf_id=tf.id, waypoint=None, speed_kn=0) if tf.waypoint and tf.speed_kn else None
        return MoveOrder(tf_id=tf.id, waypoint=tf.objective, speed_kn=speed)
    run = SURFACE_KN * _hours_to_dawn(v)
    reachable = []
    for c in _fresh(v):
        aim = intercept(tf.pos, c.estimated_pos, c.reported_course, c.reported_speed_kn, SURFACE_KN)
        if distance_nm(tf.pos, aim) <= run:
            reachable.append((c, aim))
    if not reachable:
        return _open_surface(tf, v)
    _, aim = max(reachable, key=lambda ca: (_score(ca[0]), -distance_nm(tf.pos, ca[1])))
    return MoveOrder(tf_id=tf.id, waypoint=aim, speed_kn=SURFACE_KN)


def _cover(tf: TaskForce, v: SideView) -> MoveOrder | None:
    """Wait near a landing of our own side, on the side that the group comes from."""
    goals = [t.objective for t in v.task_forces if t.objective and to_land(t) and not _crippled(t)
             and distance_nm(t.pos, t.objective) <= COVER_HOURS * _transport_kn(t, v)]
    if not goals:
        return None
    goal = min(goals, key=lambda p: distance_nm(tf.pos, p))
    if abs(distance_nm(tf.pos, goal) - COVER_NM) <= COVER_BAND_NM:
        return MoveOrder(tf_id=tf.id, waypoint=None, speed_kn=0) if tf.waypoint and tf.speed_kn else None
    return MoveOrder(tf_id=tf.id, waypoint=destination(goal, bearing_deg(goal, tf.pos), COVER_NM), speed_kn=HIDE_KN)


# --- open play ------------------------------------------------------------------------------------------------------

def _landing_force(v: SideView) -> TaskForce | None:
    """Our own force that still has something to land and can do it."""
    return next((t for t in v.task_forces if t.objective and to_land(t) and not _crippled(t)), None)


def _stop(tf: TaskForce) -> MoveOrder | None:
    return MoveOrder(tf_id=tf.id, waypoint=None, speed_kn=0) if tf.waypoint and tf.speed_kn else None


def _open_station(tf: TaskForce, v: SideView) -> MoveOrder | None:
    """Where a carrier group waits in open play with no enemy to go for and no landing to cover yet."""
    if not v.targets or v.area is None or not v.airbases:
        return None
    if v.attacker is not v.side:
        goal = waiting_point(v, likely_targets(v))
    else:
        land = _landing_force(v)
        if land is None or distance_nm(land.pos, land.objective) <= COVER_HOURS * _transport_kn(land, v):
            return None
        goal = destination(land.pos, own_side(v) + 180, GUARD_NM)  # the enemy is across the area
    if distance_nm(tf.pos, goal) <= WAIT_BAND_NM:
        return _stop(tf)
    return MoveOrder(tf_id=tf.id, waypoint=goal, speed_kn=HIDE_KN)


def _along(start: Pos, way: tuple[Pos, ...], nm: float) -> Pos:
    for a, b in pairwise([start, *way]):
        d = distance_nm(a, b)
        if d >= nm:
            return destination(a, bearing_deg(a, b), nm)
        nm -= d
    return way[-1]


def _escort(tf: TaskForce, v: SideView) -> MoveOrder | None:
    """Ahead of the landing force on its way, then at the beach."""
    land = _landing_force(v)
    if land is None:
        return _home(tf, v, HIDE_KN)
    way = sea.route(land.pos, land.objective, v.area)
    place = _along(land.pos, way, AHEAD_NM)
    if place == way[-1]:
        return _stop(tf) if distance_nm(tf.pos, place) < 1 else MoveOrder(tf_id=tf.id, waypoint=place, speed_kn=SURFACE_KN)
    if distance_nm(tf.pos, place) <= STATION_NM:
        return MoveOrder(tf_id=tf.id, waypoint=way[-1], speed_kn=_transport_kn(land, v))
    for _ in range(2):  # lead the place, which moves
        hours = distance_nm(tf.pos, place) / SURFACE_KN
        place = _along(land.pos, way, AHEAD_NM + _transport_kn(land, v) * hours)
    return MoveOrder(tf_id=tf.id, waypoint=place, speed_kn=SURFACE_KN)


def _is_day(v: SideView, t: datetime) -> bool:
    return v.daylight.sunrise <= t.time() < v.daylight.sunset


def _night_run(tf: TaskForce, v: SideView, goal: Pos) -> MoveOrder | None:
    """To `goal` at a speed that brings the group there in the dark."""
    nm = sea.length_nm(tf.pos, sea.route(tf.pos, goal, v.area))
    if nm < 1:
        return _stop(tf)
    at = v.time + timedelta(hours=nm / SURFACE_KN)
    if _is_day(v, at):
        at = datetime.combine(at.date(), v.daylight.sunset, tzinfo=at.tzinfo)
    return MoveOrder(tf_id=tf.id, waypoint=goal, speed_kn=round(nm / ((at - v.time).total_seconds() / 3600), 1))


def _open_surface(tf: TaskForce, v: SideView) -> MoveOrder | None:
    """What a surface group does in open play when the enemy leaves it free. None in other games."""
    if not v.targets:
        return None
    if v.attacker is v.side:
        return _escort(tf, v)
    if transport_report(v):
        return _night_run(tf, v, likely_targets(v)[0].pos)
    carriers = min((t for t in v.task_forces if t.carriers), key=lambda t: distance_nm(t.pos, tf.pos), default=None)
    if carriers is None:
        return _home(tf, v, HIDE_KN)
    d = distance_nm(tf.pos, carriers.pos)
    if d > NEAR_CARRIERS_NM:
        return MoveOrder(tf_id=tf.id, waypoint=carriers.pos, speed_kn=HIDE_KN)
    return _stop(tf) if d <= NEAR_CARRIERS_NM / 2 else None


def _move(tf: TaskForce, v: SideView, types: dict[str, AircraftType]) -> MoveOrder | None:
    total, working = _carriers(tf)
    if not total:
        return _surface_move(tf, v, types) if tf.afloat else None
    if working * 2 < total:
        return _retire(tf, v)
    if m := _avoid_at_night(tf, v):
        return m
    reach = max((types[k].strike_radius_nm for k, n in tf.aboard.items()
                 if n > 0 and types[k].role in BOMBER_ROLES), default=0)
    memory = FRESH_MINUTES if v.is_day else NIGHT_MEMORY_MINUTES
    carriers = [c for c in v.contacts if "carrier" in c.description and c.age_minutes <= memory]
    threatened = bool(carriers or _recent_snoopers(v))
    if threatened and not (reach and carriers) and (m := _shelter(tf, v)):
        return m
    landings = [c for c in v.contacts if "transport" in c.description and c.age_minutes <= memory]
    if not carriers and not (reach and landings):
        return _cover(tf, v) or _open_station(tf, v)
    if not reach:
        return None
    c = min((landings or carriers) if defends(v) else (carriers or landings), key=lambda c: distance_nm(tf.pos, c.estimated_pos))
    ready = sum(n for k, n in _ready(tf).items() if types[k].strike_radius_nm > 0)
    d = max(distance_nm(p, c.estimated_pos) for p in (tf.pos, _leaves_from(tf, v, ready)[0]))
    if d <= reach * RANGE_MARGIN:  # in range: hide if cloud is near enough to keep the target in range
        return _shelter(tf, v, ok=lambda p: distance_nm(p, c.estimated_pos) <= reach * RANGE_MARGIN)
    stand_off = reach * CLOSE_TO
    goal = destination(tf.pos, bearing_deg(tf.pos, c.estimated_pos), d - stand_off)
    return MoveOrder(tf_id=tf.id, waypoint=goal, speed_kn=DASH_KN)


def _mix(planes: Planes, n: int) -> Planes:
    """At most `n` planes, in the same proportions."""
    keys = sorted(planes)
    if sum(planes.values()) <= n:
        return add_planes(planes)
    return add_planes(dict(zip(keys, share_planes(n, [planes[k] for k in keys]), strict=True)))


def _night_deckload(tf: TaskForce, types: dict[str, AircraftType]) -> StrikeOrder | None:
    """Arm one deckload on one carrier in the dark, so that it can leave soon after the first report."""
    if any(c.deck and c.deck.strike for c in tf.carriers):
        return None
    reach = {k: types[k].strike_radius_nm for k, n in tf.aboard.items() if n > 0 and types[k].role in BOMBER_ROLES}
    least = max(reach.values(), default=0) * CLOSE_TO / RANGE_MARGIN  # planes with less would hold back the others
    best: tuple[int, str, Planes] | None = None
    for c in _free_decks(tf):
        bombers = {k: n for k, n in c.deck.below.items() if reach.get(k, 0) >= least > 0}
        fighters = {k: int(n * ESCORT_SHARE) for k, n in c.deck.below.items() if types[k].role == "fighter"}
        n = sum(bombers.values())
        if n >= MIN_STRIKE and (best is None or n > best[0]):
            best = (n, c.name, _mix({**bombers, **fighters}, limit(c)))
    return StrikeOrder(source_id=tf.id, parts={best[1]: best[2]}, when="below") if best else None


def _in_reach(u: Unit, c: ContactView, planes: Planes, v: SideView) -> bool:
    types, (start, wait) = v.aircraft_types, _leaves_from(u, v, sum(planes.values()))
    speed = min(types[k].speed_kn for k in planes)
    aim = intercept(start, _later(c, wait), c.reported_course, c.reported_speed_kn, speed)
    return distance_nm(start, aim) <= min(types[k].strike_radius_nm for k in planes) * RANGE_MARGIN


def _armed_strikes(tf: TaskForce, v: SideView, targets: list[ContactView]) -> list[DeckOrder]:
    """Send armed strikes at the best target in reach. Take one below when its report is stale."""
    out = []
    seen = set()
    fresh = {c.id for c in _fresh(v)}
    for ship in tf.carriers:
        p = ship.deck.strike if ship.deck else None
        if p is None or p.launching or p.standing_down or p.id in seen:
            continue
        seen.add(p.id)
        planes = add_planes(*(c.deck.strike.aircraft for c in tf.carriers if c.deck and c.deck.strike and c.deck.strike.id == p.id))
        if p.when == "launch" and p.contact_id in fresh and v.is_day:
            continue  # on its way; the crew aims at the newest report
        target = next((c for c in targets if _in_reach(tf, c, planes, v)), None) if v.is_day else None
        if target is not None:
            out.append(DeckOrder(tf_id=tf.id, ship=ship.name, action="retarget", contact_id=target.id, when="launch"))
        elif p.when != "below":
            out.append(DeckOrder(tf_id=tf.id, ship=ship.name, action="retarget", when="below"))
    return out


def _patrols(tf: TaskForce, types: dict[str, AircraftType]) -> list[CapOrder]:
    """Each carrier keeps CAP_SHARE of her fighters up, whatever they do now."""
    out = []
    for c in tf.carriers:
        if c.deck is None or c.deck_out:
            continue
        def fighters(planes: Planes) -> int:
            return sum(n for k, n in planes.items() if types[k].role == "fighter")
        ready = fighters(add_planes(c.deck.below, *(p.aircraft for p in c.deck.patrols), *(x.aircraft for x in c.deck.landed)))
        want = min(ready, round(fighters(add_planes(c.deck.aboard, c.deck.in_air)) * CAP_SHARE))
        if want != c.deck.want_patrol:
            out.append(CapOrder(unit_id=tf.id, ship=c.name, fighters=want))
    return out


def _free_fighters(u: Unit, types: dict[str, AircraftType]) -> Planes:
    """Fighters that an escort can take, after the patrol has its share."""
    held = u.cap if isinstance(u, Airbase) else 0
    for c in _free_decks(u) if isinstance(u, TaskForce) else []:
        up = sum(n for p in c.deck.patrols for n in p.aircraft.values())
        held += max(0, c.deck.want_patrol - up)
    free = {k: n for k, n in _ready(u).items() if types[k].role == "fighter" and n > 0}
    for k in sorted(free):
        take = min(held, free[k])
        free[k] -= take
        held -= take
    return free


def bot_orders(v: SideView) -> Orders:
    o = Orders()
    types = v.aircraft_types
    searching = {m.source_id for m in v.searches} | {t.id for t in v.task_forces for c in t.carriers if c.deck and c.deck.scouts}
    # A report we have already struck is spent: strike again only after a newer sighting.
    last_struck: dict[str, datetime] = {}
    for e in v.log:
        if e.kind == "strike_launched" and (cid := e.refs.get("contact")):
            last_struck[cid] = e.time
    arming = {p.contact_id for tf in v.task_forces for c in tf.carriers if c.deck and (p := c.deck.strike) and p.when != "below"}
    targets = sorted((c for c in v.contacts if c.age_minutes <= FRESH_MINUTES and c.id not in arming
                      and (c.id not in last_struck or c.reported_at > last_struck[c.id])
                      and not (c.age_minutes > CLOUD_STRIKE_MAX_AGE and _cloud_over(c.estimated_pos, v))),
                     key=_score, reverse=True)
    carrier_known = any("carrier" in c.description for c in targets)  # a spent report sends the scouts out again
    if defends(v) and not fresh_transports(v, FRESH_MINUTES):
        carrier_known = False  # the convoy decides the game: look for it whatever else is known
    landings_first = not any("carrier" in c.description for c in _fresh(v))
    area = _area(v)
    for tf in v.task_forces:
        if (m := _move(tf, v, types)) is not None:
            if area and m.waypoint and not area.contains(m.waypoint):
                m.waypoint = area.clamp(m.waypoint)
            if m.waypoint and not sea.on_chart(m.waypoint):
                m.waypoint = sea.nearest_water(m.waypoint)
            if m.waypoint and distance_nm(tf.pos, sea.nearest_water(m.waypoint)) < 1:  # it is there
                if not (tf.waypoint and tf.speed_kn):
                    continue
                m = MoveOrder(tf_id=tf.id, waypoint=None, speed_kn=0)
            o.moves.append(m)
    for u in [*v.task_forces, *v.airbases]:
        if not u.can_operate_aircraft:
            continue
        struck = False
        if isinstance(u, TaskForce):
            o.cap += _patrols(u, types)
            for c in u.carriers:
                land = landings_first or bool(c.deck and (c.deck.warned or c.deck.returning))
                if c.deck and c.deck.landings_first is not land:
                    o.decks.append(DeckOrder(tf_id=u.id, ship=c.name, action="landings_first" if land else "strike_first"))
            sent = _armed_strikes(u, v, targets)
            struck = any(d.contact_id for d in sent)
            o.decks += sent
        if not v.is_day:
            if isinstance(u, TaskForce) and (k := _night_deckload(u, types)):
                o.strikes.append(k)
            continue
        free = _free_fighters(u, types)
        for c in targets:
            if (k := _strike(u, c, free, v)) is not None:
                o.strikes.append(k)
                struck = True
                break
        if not struck and not carrier_known and u.id not in searching and (s := _search(u, v, types)):
            o.searches.append(s)
    return o
