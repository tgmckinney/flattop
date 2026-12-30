"""Land and water squares, and routes around land."""

from flattop.landgrid import COLS, PER_DEG, ROWS, SOUTH, WEST, close_lakes, load_grid, rasterize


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
