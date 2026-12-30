"""Land and water squares for the Pacific, made from the coastline that the map draws.

The squares are in `data/land.bin`. To make that file again, download `land-50m.json` of world-atlas 2.0.2
(the file that `web/app.js` loads), then run `uv run python -m flattop.landgrid land-50m.json`.
"""

from __future__ import annotations

import json
import math
import sys
import zlib
from collections.abc import Iterable, Iterator
from importlib.resources import files
from itertools import pairwise
from pathlib import Path

SOUTH, WEST = -40, 95  # the south-west corner
PER_DEG = 20  # squares in a degree: 3 nm north to south
ROWS, COLS = 2000, 2300  # to 60° N and to 150° W, across the 180° line

Ring = list[tuple[float, float]]  # longitude, latitude


def rings(topology: dict) -> Iterator[Ring]:
    """The outlines in the `land` object of a TopoJSON file, holes included."""
    (sx, sy), (tx, ty) = topology["transform"]["scale"], topology["transform"]["translate"]
    arcs: list[Ring] = []
    for deltas in topology["arcs"]:
        x = y = 0
        arc = []
        for dx, dy in deltas:
            x, y = x + dx, y + dy
            arc.append((x * sx + tx, y * sy + ty))
        arcs.append(arc)
    for g in topology["objects"]["land"]["geometries"]:
        for polygon in g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]:
            for ring in polygon:
                yield [p for i in ring for p in (arcs[i] if i >= 0 else reversed(arcs[~i]))]


def _unwrapped(ring: Ring) -> Ring:
    """The ring with no jump at the 180° line. Longitudes can go past 180."""
    out = [ring[0]]
    for lon, lat in ring[1:]:
        out.append((lon + 360 * round((out[-1][0] - lon) / 360), lat))
    return out


def rasterize(outlines: Iterable[Ring]) -> bytearray:
    """One byte for each square, from the south-west, row by row: 1 if the middle of the square is on land."""
    crossings: list[list[float]] = [[] for _ in range(ROWS)]
    for ring in map(_unwrapped, outlines):
        for (x1, y1), (x2, y2) in pairwise(ring):
            if y1 == y2:
                continue
            low, high = sorted((y1, y2))
            for row in range(max(0, _first(low - SOUTH)), min(ROWS, _first(high - SOUTH))):
                lat = SOUTH + (row + 0.5) / PER_DEG
                crossings[row].append(x1 + (lat - y1) / (y2 - y1) * (x2 - x1))
    grid = bytearray(ROWS * COLS)
    for row, xs in enumerate(crossings):
        xs.sort()
        for a, b in zip(xs[::2], xs[1::2], strict=True):
            for turn in (-360, 0, 360):
                start, end = max(0, _first(a + turn - WEST)), min(COLS, _first(b + turn - WEST))
                if end > start:
                    grid[row * COLS + start:row * COLS + end] = b"\1" * (end - start)
    return grid


def _first(deg: float) -> int:
    """The first square whose middle is at or past `deg` degrees from the edge."""
    return math.ceil(deg * PER_DEG - 0.5)


def close_lakes(grid: bytearray) -> None:
    """Make land of all water that does not connect to the ocean, which is the largest body of water."""
    seen = bytearray(grid)
    ocean: list[int] = []
    for start in range(len(grid)):
        if seen[start]:
            continue
        seen[start] = 1
        body = [start]
        for n in body:  # grows while we read it
            col = n % COLS
            for m in (n - 1 if col else -1, n + 1 if col < COLS - 1 else -1, n - COLS, n + COLS):
                if 0 <= m < len(grid) and not seen[m]:
                    seen[m] = 1
                    body.append(m)
        if len(body) > len(ocean):
            ocean = body
    grid[:] = b"\1" * len(grid)
    for n in ocean:
        grid[n] = 0


def load_grid() -> bytes:
    return zlib.decompress(files("flattop.data").joinpath("land.bin").read_bytes())


def main() -> None:
    grid = rasterize(rings(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
    close_lakes(grid)
    out = Path(__file__).parent / "data" / "land.bin"
    out.write_bytes(zlib.compress(bytes(grid), 9))
    print(f"{out}: {sum(grid) / len(grid):.1%} land, {out.stat().st_size} bytes")


if __name__ == "__main__":
    main()
