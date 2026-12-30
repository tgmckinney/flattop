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
WAIT_NM = 150  # carriers stay at least this far from a possible target, and this far from their landing force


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

    def turn(a: float, b: float) -> float:
        return abs((a - b + 180) % 360 - 180)
    leg = {t.key: bearing_deg(c.reported_pos, next((p for p in sea.route(c.reported_pos, t.pos, v.area)
                                                    if distance_nm(c.reported_pos, p) > 5), t.pos)) for t in v.targets}
    order = sorted(v.targets, key=lambda t: turn(leg[t.key], c.reported_course))
    return [t for t in order if turn(leg[t.key], leg[order[0].key]) <= COURSE_DEG]


def waiting_point(v: SideView, targets: list[LandingTarget]) -> Pos:
    """Water from which carriers reach every target of the list soonest, on their own side, and not close to one."""
    return _waiting_point(v.area, tuple(sorted((t.pos for t in targets), key=lambda p: (p.lat, p.lon))), tuple(b.pos for b in v.airbases))


@lru_cache(256)
def _waiting_point(area: Area, targets: tuple[Pos, ...], bases: tuple[Pos, ...]) -> Pos:
    def cost(p: Pos) -> float:
        return max(distance_nm(p, t) for t in targets) + 0.5 * sum(distance_nm(p, b) for b in bases) / max(1, len(bases))
    grid = [Pos(lat=area.south + i, lon=wrap_lon(area.west + j)) for i in range(1, int(area.north - area.south)) for j in range(1, int(area.width))]
    return min((p for p in grid if not sea.is_land(p) and min(distance_nm(p, t) for t in targets) >= WAIT_NM), key=cost)
