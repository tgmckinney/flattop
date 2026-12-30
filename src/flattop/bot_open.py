"""What the solo opponent makes of a list of possible targets in open play. Like `flattop.bot`, it reads only a `SideView`."""

from __future__ import annotations

from functools import lru_cache

from flattop import sea
from flattop.geo import Area, Pos, bearing_deg, distance_nm, wrap_lon
from flattop.model import LandingTarget
from flattop.view import ContactView, SideView

COURSE_DEG = 25  # targets whose courses differ by less than this look the same
REPORT_HOURS = 12  # how long a report of transports says something about their target
AT_TARGET_NM = 15
ON_TARGET_NM = 60  # a base this close to a target gains nothing from a search toward it
SWEEP_DEG = 60
WAIT_NM = 250  # carriers with no bombers stay this far from every target while all are possible
CLOSE_NM = 150  # and this far when a report leaves fewer


def defends(v: SideView) -> bool:
    return bool(v.targets) and v.attacker is not v.side


def fresh_transports(v: SideView, minutes: float) -> list[ContactView]:
    return [c for c in v.contacts if "transport" in c.description and c.age_minutes <= minutes]


def transport_report(v: SideView) -> ContactView | None:
    """The newest report of transports that is still of use."""
    seen = [c for c in v.contacts if "transport" in c.description and c.age_minutes <= REPORT_HOURS * 60]
    return min(seen, key=lambda c: c.age_minutes, default=None)


def likely_targets(v: SideView) -> list[LandingTarget]:
    """The possible targets that fit the newest report of transports, best first. With no such report, all of them."""
    c = transport_report(v)
    if c is None:
        return v.targets
    there = [t for t in v.targets if distance_nm(c.reported_pos, t.pos) <= AT_TARGET_NM]
    if there:
        return there
    leg = {t.key: bearing_deg(c.reported_pos, next((p for p in sea.route(c.reported_pos, t.pos, v.area)
                                                    if distance_nm(c.reported_pos, p) > 5), t.pos)) for t in v.targets}
    order = sorted(v.targets, key=lambda t: turn(leg[t.key], c.reported_course))
    return [t for t in order if turn(leg[t.key], leg[order[0].key]) <= COURSE_DEG]


def own_side(v: SideView) -> float:
    """The direction of our own side, from the middle of the game area to the middle of our airbases."""
    n = len(v.airbases)
    ours = Pos(lat=sum(b.pos.lat for b in v.airbases) / n, lon=sum(b.pos.lon for b in v.airbases) / n)
    return bearing_deg(v.area.centre, ours)


def target_axis(v: SideView, base: Pos, turn_no: int) -> float:
    """Where a defender's unit searches with no fresh report: the likely targets take turns. From a base on a target it
    is the side that the enemy comes from, in three directions."""
    likely = likely_targets(v)
    aim = likely[turn_no % len(likely)].pos
    if distance_nm(base, aim) < ON_TARGET_NM:
        return (own_side(v) + 180 + SWEEP_DEG * (v.time.hour % 3 - 1)) % 360
    return bearing_deg(base, aim)


def turn(a: float, b: float) -> float:
    """Degrees between two courses, 0 to 180."""
    return abs((a - b + 180) % 360 - 180)


def strike_nm(v: SideView) -> float:
    """How far the bombers of our carriers reach: as near to a target as they need to be, and no nearer."""
    return max((v.aircraft_types[k].strike_radius_nm for t in v.task_forces if t.carriers for k, n in t.aboard.items()
                if n > 0 and v.aircraft_types[k].role in ("dive", "torpedo")), default=WAIT_NM)


def waiting_point(v: SideView, targets: list[LandingTarget]) -> Pos:
    """Water from which carriers reach every target of the list soonest, on their own side, and not close to one."""
    return _waiting_point(v.area, tuple(sorted((t.pos for t in targets), key=lambda p: (p.lat, p.lon))), tuple(b.pos for b in v.airbases), own_side(v),
                          strike_nm(v) if len(targets) == len(v.targets) else CLOSE_NM)


@lru_cache(256)
def _waiting_point(area: Area, targets: tuple[Pos, ...], bases: tuple[Pos, ...], ours: float, least: float) -> Pos:
    def cost(p: Pos) -> float:
        return max(distance_nm(p, t) for t in targets) + 0.5 * sum(distance_nm(p, b) for b in bases) / len(bases)
    grid = [Pos(lat=area.south + i, lon=wrap_lon(area.west + j)) for i in range(1, int(area.north - area.south)) for j in range(1, int(area.width))]
    n = len(targets)
    middle = Pos(lat=sum(t.lat for t in targets) / n, lon=sum(t.lon for t in targets) / n)
    return min((p for p in grid if not sea.is_land(p) and turn(bearing_deg(middle, p), ours) <= 90
                and min(distance_nm(p, t) for t in targets) >= least), key=cost)
