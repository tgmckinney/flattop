"""Land and water squares, and routes around land."""

import random
import time
from itertools import pairwise

import pytest

from flattop.geo import Area, Pos, bearing_deg, destination, distance_nm
from flattop.landgrid import COLS, PER_DEG, ROWS, SOUTH, WEST, close_lakes, load_grid, rasterize
from flattop.places import places
from flattop.scenario import load_scenario
from flattop.sea import clear, is_land, length_nm, nearest_water, on_chart, reach, route


def land_at(grid, lat: float, lon: float) -> int:
    return grid[int((lat - SOUTH) * PER_DEG) * COLS + int((lon - WEST) % 360 * PER_DEG)]


def box(west: float, south: float, east: float, north: float) -> list[tuple[float, float]]:
    return [(west, south), (east, south), (east, north), (west, north), (west, south)]


# --- the grid ----------------------------------------------------------------------------------


def test_an_outline_across_180_does_not_fill_the_ocean():
    g = rasterize([box(179, -17, -179, -16)])
    assert land_at(g, -16.5, 179.5) and land_at(g, -16.5, -179.5)
    assert not land_at(g, -16.5, 170) and not land_at(g, -16.5, -170)
    assert sum(g) == 40 * 20


def test_a_hole_is_water_until_lakes_are_closed():
    g = rasterize([box(150, -10, 154, -6), box(151, -9, 152, -8)])
    assert land_at(g, -9.5, 150.5) and not land_at(g, -8.5, 151.5)
    close_lakes(g)
    assert land_at(g, -8.5, 151.5) and not land_at(g, 0, 170)


def test_the_file_in_the_project():
    g = load_grid()
    assert len(g) == ROWS * COLS
    for lat, lon in ((-9.6, 160.2), (-6.2, 155.3), (-9.5, 148.5), (36, 138)):
        assert land_at(g, lat, lon), (lat, lon)
    for lat, lon in ((-9.2, 159.9), (0, 170), (-16.5, 172), (-16.5, -160)):
        assert not land_at(g, lat, lon), (lat, lon)


# --- routes ------------------------------------------------------------------------------------

STRAITS = {  # from, to, longest route that we accept (nm)
    "Bougainville Strait": ((-6.6, 156.9), (-7.4, 155.9), 95),
    "Buka Passage": ((-5.45, 154.4), (-5.45, 155.0), 42),
    "Manning Strait": ((-7.1, 157.9), (-7.6, 158.3), 42),
    "St George's Channel": ((-4.2, 152.4), (-5.3, 152.6), 72),
    "Milne Bay": ((-10.38, 150.55), (-10.8, 150.4), 50),
    "Vitiaz Strait": ((-5.2, 147.6), (-6.9, 148.0), 112),
    "Ironbottom Sound, west": ((-9.2, 160.0), (-9.9, 159.6), 70),
    "Ironbottom Sound, east": ((-9.2, 160.0), (-9.4, 161.0), 66),
}
GUADALCANAL = Pos(lat=-9.6, lon=160.2)  # inland


def at(lat: float, lon: float) -> Pos:
    return Pos(lat=lat, lon=lon)


def place(name: str) -> Pos:
    return next(p.pos for p in places() if p.name == name)


def all_water(a: Pos, points) -> bool:
    return all(clear(x, y) for x, y in pairwise([a, *points]))


@pytest.mark.parametrize("name", STRAITS)
def test_straits_are_open(name):
    a, b, most = STRAITS[name]
    for x, y in ((at(*a), at(*b)), (at(*b), at(*a))):
        r = route(x, y)
        assert r[-1] == y and all_water(x, r)
        assert length_nm(x, r) <= most


def test_rabaul_to_port_moresby_goes_round_new_guinea():
    a, b = nearest_water(place("Rabaul")), nearest_water(place("Port Moresby"))
    for x, y in ((a, b), (b, a)):
        r = route(x, y)
        assert all_water(x, r) and 640 <= length_nm(x, r) <= 690
    assert not clear(a, b)


def test_open_water_is_one_course():
    assert route(at(-5, 165), at(-8, 168)) == (at(-8, 168),)


def test_a_point_on_land_moves_to_the_nearest_water():
    w = nearest_water(GUADALCANAL)
    assert is_land(GUADALCANAL) and not is_land(w) and distance_nm(GUADALCANAL, w) < 25
    assert route(at(-9.0, 161.5), GUADALCANAL)[-1] == w
    assert nearest_water(at(-5, 165)) == at(-5, 165)


def test_a_force_on_land_sails_to_the_water_first():
    r = route(GUADALCANAL, at(-5, 165))
    assert r[0] == nearest_water(GUADALCANAL) and all_water(r[0], r[1:])


def test_stays_in_the_area_when_it_can():
    area = load_scenario("eastern_solomons").area
    a = nearest_water(place("Tulagi"))
    r = route(a, place("Shortland"), area)
    assert all(area.contains(p) for p in r) and all_water(a, r) and length_nm(a, r) < 310


def test_an_area_changes_the_way_round():
    a, b = at(-9.2, 160.0), at(-10.1, 160.2)
    west, east = Area(south=-11, north=-8, west=158.5, east=160.5), Area(south=-11, north=-8, west=159.8, east=162.5)
    for area in (west, east):
        r = route(a, b, area)
        assert all_water(a, r) and all(area.contains(p) for p in r)


def test_leaves_the_area_when_it_must():
    area = Area(south=-10.2, north=-9.1, west=159.9, east=160.4)
    a, b = at(-9.2, 160.0), at(-10.1, 160.2)
    r = route(a, b, area)
    assert area.contains(a) and area.contains(b) and r[-1] == b and all_water(a, r)
    assert not all(area.contains(p) for p in r)


def test_the_same_question_gives_the_same_route():
    a, b = at(-9.2, 160.0), at(-9.9, 159.6)
    first = route(a, b)
    route.cache_clear()
    assert route(a, b) == first


def test_reach_stops_at_the_coast():
    a, b = at(-9.2, 160.0), at(-10.3, 160.2)
    r = reach(a, b)
    assert not is_land(r) and clear(a, r) and 5 < distance_nm(a, r) < 30
    assert reach(a, at(-9.2, 159.95)) == at(-9.2, 159.95)
    assert reach(GUADALCANAL, b) == GUADALCANAL


def test_a_point_on_the_edge_of_a_square_has_one_answer():
    for k in range(400):
        p = at(-10.4, 147 + k / PER_DEG)
        assert clear(p, p) is not is_land(p)
        assert clear(p, at(-10.9, p.lon)) is False or not is_land(p)


def test_a_course_does_not_clip_the_corner_of_a_land_square():
    """Points close together on a clear course are all on water."""
    area = load_scenario("eastern_solomons").area
    rng = random.Random(1)
    for _ in range(150):
        a, b = (nearest_water(at(rng.uniform(area.south, area.north), rng.uniform(area.west, area.east))) for _ in "ab")
        for x, y in pairwise([a, *route(a, b, area)]):
            assert clear(x, y)
            n = int(distance_nm(x, y) / 0.1) + 1
            on_land = sum(is_land(destination(x, bearing_deg(x, y), distance_nm(x, y) * k / n)) for k in range(1, n))
            assert on_land <= 1  # a point exactly on a corner can be read as either square


def test_across_180():
    a, b = at(-19.5, 175), at(-19.5, -175)
    assert route(a, b) == (b,) and length_nm(a, (b,)) < 600
    a, b = at(-16.8, 178), at(-16.8, -178)  # Vanua Levu and Taveuni are in the way
    r = route(a, b)
    assert not clear(a, b) and all_water(a, r) and length_nm(a, r) < 350


def test_a_route_is_quick():
    a, b = nearest_water(place("Rabaul")), nearest_water(place("Port Moresby"))
    route(a, b)
    route.cache_clear()
    start = time.perf_counter()
    route(a, b)
    assert time.perf_counter() - start < 1  # about 0.1 s on a desk; CI is slower


# --- the edges ---------------------------------------------------------------------------------


@pytest.mark.parametrize("p", [(-15, -149), (-41, 135), (-45, 140), (0, 90)])
def test_a_point_off_the_chart_moves_to_the_chart(p):
    a, b = at(-9.0, 160.55), at(*p)
    assert on_chart(a) and not on_chart(b)
    r = route(a, b)
    assert on_chart(r[-1]) and all_water(a, r) and distance_nm(r[-1], b) < 420


def test_routes_along_the_south_edge_stay_in_the_area():
    area = load_scenario("eastern_solomons").area
    rng = random.Random(2)
    for _ in range(60):
        a, b = (nearest_water(at(area.south + rng.uniform(0.03, 0.3), rng.uniform(area.west, area.east))) for _ in "ab")
        if clear(a, b) or not (area.contains(a) and area.contains(b)):
            continue
        for x, y in pairwise([a, *route(a, b, area)]):
            assert all(area.contains(destination(x, bearing_deg(x, y), distance_nm(x, y) * k / 20)) for k in range(1, 20))
