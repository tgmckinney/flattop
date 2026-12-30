"""Where ships can go: water, courses that touch no land, and routes around land."""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterator, Sequence
from functools import cache, lru_cache
from itertools import pairwise

from flattop.geo import EARTH_RADIUS_NM, Area, Pos, bearing_deg, destination, distance_nm, wrap_lon
from flattop.landgrid import COLS, PER_DEG, ROWS, SOUTH, WEST, load_grid

STEP_NM = 60 / PER_DEG  # north to south
SAMPLE_NM = 1.0  # how closely a course is checked
COS = [math.cos(math.radians(SOUTH + (row + 0.5) / PER_DEG)) for row in range(ROWS)]

Square = tuple[int, int]  # row, column


@cache
def _grid() -> bytes:
    return load_grid()


def _on_scale(lat: float, lon: float) -> tuple[float, float]:
    """Row and column, with the fraction."""
    return (lat - SOUTH) * PER_DEG, (lon - WEST) % 360 * PER_DEG


def _square(lat: float, lon: float) -> Square:
    y, x = _on_scale(lat, lon)
    return math.floor(y), math.floor(x)


def _middle(s: Square) -> Pos:
    return Pos(lat=SOUTH + (s[0] + 0.5) / PER_DEG, lon=wrap_lon(WEST + (s[1] + 0.5) / PER_DEG))


def _on_grid(s: Square) -> bool:
    return 0 <= s[0] < ROWS and 0 <= s[1] < COLS


def _land(s: Square) -> bool:
    return _on_grid(s) and bool(_grid()[s[0] * COLS + s[1]])


def is_land(p: Pos) -> bool:
    return _land(_square(p.lat, p.lon))


def on_chart(p: Pos) -> bool:
    """Off the chart we do not know where the land is."""
    return _on_grid(_square(p.lat, p.lon))


def _to_chart(p: Pos) -> Pos:
    """The middle of the square of the chart nearest to `p` in latitude and in longitude."""
    row, col = _square(p.lat, p.lon)
    if col >= COLS:  # east or west of the chart: take the closer edge
        col = COLS - 1 if col - COLS < 360 * PER_DEG - col else 0
    return _middle((min(max(row, 0), ROWS - 1), col))


def length_nm(a: Pos, points: Sequence[Pos]) -> float:
    return sum(distance_nm(x, y) for x, y in pairwise([a, *points]))


@lru_cache(4096)
def nearest_water(p: Pos) -> Pos:
    """`p` itself if it is on water. If not, or if it is off the chart, the middle of the nearest water square."""
    if not on_chart(p):
        p = _to_chart(p)
    if not is_land(p):
        return p
    row, col = _square(p.lat, p.lon)
    best: tuple[float, Pos] | None = None
    for r in range(1, ROWS):
        # A square in this ring or a later one is at least this far away.
        if best and (r - 1) * STEP_NM * math.cos(math.radians(abs(p.lat) + r / PER_DEG)) > best[0]:
            break
        for a in range(-r, r + 1):
            for b in range(-r, r + 1) if abs(a) == r else (-r, r):
                s = (row + a, col + b)
                if _on_grid(s) and not _land(s):
                    q = _middle(s)
                    d = distance_nm(p, q)
                    if best is None or d < best[0]:
                        best = (d, q)
    return best[1] if best else p


def _course(a: Pos, b: Pos) -> Iterator[tuple[float, bool]]:
    """Distances along the great circle from `a` to `b`, and whether the course touches land there.

    No square is missed: two points in a row are in the same square, in neighbours, or across a corner, and then
    the square that the course cuts at the corner counts too. The ends use their own positions, because a computed
    point can fall on the other side of the edge of a square.
    """
    grid = _grid()
    dist, bearing = distance_nm(a, b), math.radians(bearing_deg(a, b))
    lat, lon = math.radians(a.lat), math.radians(a.lon)
    sin_lat, cos_lat, sin_b, cos_b = math.sin(lat), math.cos(lat), math.sin(bearing), math.cos(bearing)
    n = max(1, math.ceil(dist / SAMPLE_NM))
    y0, x0 = _on_scale(a.lat, a.lon)
    row0, col0 = math.floor(y0), math.floor(x0)
    yield 0.0, _land((row0, col0))
    for k in range(1, n + 1):
        d = dist * k / n
        if k == n:
            y, x = _on_scale(b.lat, b.lon)
        else:
            sin_d, cos_d = math.sin(d / EARTH_RADIUS_NM), math.cos(d / EARTH_RADIUS_NM)
            s = sin_lat * cos_d + cos_lat * sin_d * cos_b
            to = lon + math.atan2(sin_b * sin_d * cos_lat, cos_d - sin_lat * s)
            y, x = _on_scale(math.degrees(math.asin(s)), math.degrees(to))
        row, col = math.floor(y), math.floor(x)
        land = 0 <= row < ROWS and 0 <= col < COLS and grid[row * COLS + col] == 1
        if not land and row != row0 and col != col0:
            row_first = (max(row, row0) - y0) / (y - y0) < (max(col, col0) - x0) / (x - x0)
            land = _land((row, col0) if row_first else (row0, col))
        yield d, land
        y0, x0, row0, col0 = y, x, row, col


def clear(a: Pos, b: Pos) -> bool:
    """True if the straight course from `a` to `b` touches no land."""
    return not any(land for _, land in _course(a, b))


def reach(a: Pos, b: Pos) -> Pos:
    """How far a force can go from `a` straight toward `b`: `b`, or the last water before land."""
    last = 0.0
    for d, land in _course(a, b):
        if land:
            return destination(a, bearing_deg(a, b), last) if last else a
        last = d
    return b


@lru_cache(4096)
def route(a: Pos, b: Pos, area: Area | None = None) -> tuple[Pos, ...]:
    """The turns on the shortest way by sea from `a`, then the destination: `b`, or the water nearest to it.

    With `area`, the route stays in it if both ends are in it and there is such a route.
    """
    start, end = nearest_water(a), nearest_water(b)
    first = () if start == a else (start,)
    if clear(start, end):
        return (*first, end)
    keep_in = area if area is not None and area.contains(start) and area.contains(end) else None
    path = _search(start, end, keep_in)
    if path is None and keep_in is not None:
        keep_in, path = None, _search(start, end, None)
    if path is None:  # does not occur: all water on the chart connects
        return (*first, end)
    there = _tight(path, keep_in)
    back = _tight(path[::-1], keep_in)[::-1]
    return (*first, *min(there, back, key=lambda p: length_nm(p[0], p[1:]))[1:])


def _search(a: Pos, b: Pos, area: Area | None) -> list[Pos] | None:
    """The shortest way through water squares, with both ends (A*). None if there is no way."""
    grid = _grid()
    start, goal = _square(a.lat, a.lon), _square(b.lat, b.lon)
    rows, cols = range(ROWS), range(COLS)
    if area is not None:  # squares with their middle in the area
        west = (area.west - WEST) % 360
        rows = range(max(0, math.ceil((area.south - SOUTH) * PER_DEG - 0.5)), min(ROWS, math.ceil((area.north - SOUTH) * PER_DEG - 0.5)))
        cols = range(math.ceil(west * PER_DEG - 0.5), min(COLS, math.ceil((west + area.width) * PER_DEG - 0.5)))
    goal_cos = COS[goal[0]]

    def left(row: int, col: int) -> float:
        dy, dx, c = abs(row - goal[0]), abs(col - goal[1]), min(COS[row], goal_cos)
        both = min(dx, dy)
        return STEP_NM * (both * math.hypot(1, c) + (dy - both) + (dx - both) * c)

    def water(row: int, col: int) -> bool:
        return (row in rows and col in cols and not grid[row * COLS + col]) or (row, col) == goal

    best, came = {start: 0.0}, {}
    todo, done = [(left(*start), 0.0, start)], set()
    while todo:
        _, so_far, here = heapq.heappop(todo)
        if here in done:
            continue
        if here == goal:
            break
        done.add(here)
        row, col = here
        c = COS[row]
        diagonal = math.hypot(1, c)
        n, s, e, w = water(row + 1, col), water(row - 1, col), water(row, col + 1), water(row, col - 1)
        for is_open, r, k, cost in (
            (n, row + 1, col, 1), (s, row - 1, col, 1), (e, row, col + 1, c), (w, row, col - 1, c),
            # A diagonal step needs water on both sides of the corner.
            (n and e and water(row + 1, col + 1), row + 1, col + 1, diagonal),
            (n and w and water(row + 1, col - 1), row + 1, col - 1, diagonal),
            (s and e and water(row - 1, col + 1), row - 1, col + 1, diagonal),
            (s and w and water(row - 1, col - 1), row - 1, col - 1, diagonal),
        ):
            total = so_far + cost * STEP_NM
            if is_open and (r, k) not in done and total < best.get((r, k), math.inf):
                best[r, k], came[r, k] = total, here
                heapq.heappush(todo, (total + left(r, k), total, (r, k)))
    else:
        return None
    squares = [goal]
    while squares[-1] != start:
        squares.append(came[squares[-1]])
    return [a, *map(_middle, reversed(squares)), b]


def _inside(a: Pos, b: Pos, area: Area) -> bool:
    """True if the course stays in the area. A long course curves toward the nearer pole."""
    dist, bearing = distance_nm(a, b), bearing_deg(a, b)
    n = math.ceil(dist / 30)
    return all(area.contains(destination(a, bearing, dist * k / n)) for k in range(1, n))


def _tight(path: list[Pos], area: Area | None) -> list[Pos]:
    """The path without the turns that it does not need. Each course goes as far along the path as it can, over
    water and in `area`."""
    def good(a: Pos, b: Pos) -> bool:
        return (area is None or _inside(a, b, area)) and clear(a, b)

    out, i, end = [path[0]], 0, len(path) - 1
    while i < end:
        low, step = i + 1, 1
        while low < end and good(path[i], path[min(end, low + step)]):
            low, step = min(end, low + step), step * 2
        high = min(end, low + step)
        while high - low > 1:
            mid = (low + high) // 2
            if good(path[i], path[mid]):
                low = mid
            else:
                high = mid
        out.append(path[low])
        i = low
    return out
