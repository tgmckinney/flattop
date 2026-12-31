"""The game area and the names of places on the map."""

import re

import pytest
from pages import morning, select_tf16
from playwright.sync_api import Page, expect

from flattop.geo import Area, Pos, destination
from flattop.model import Front, GameState

ZOOMS = (4.7, 5.8, 7.2)


@pytest.fixture
def game(site):
    """Start a solo game as the Allies from a staged position, and return its path."""
    def start(state: GameState | None = None) -> str:
        token = site.new_game(mode="solo", solo_side="allied", phase_minutes=60)["allied"]
        site.put(token, state or morning())
        return f"/?seat={token}"
    return start


def ready(page: Page) -> Page:
    """Wait until the map has drawn its area and the names are on it."""
    page.wait_for_function("map && map.getLayer('area-edge') && Places.all.length && S.markers.length")
    return page


def look(page: Page, lon: float, lat: float, zoom: float) -> None:
    page.evaluate("([lon, lat, zoom]) => map.jumpTo({ center: [lon, lat], zoom })", [lon, lat, zoom])


def names(page: Page) -> set[str]:
    return set(page.locator(".place.shown span").all_inner_texts())


def test_map_opens_on_the_area_with_its_major_places(open_page, game):
    page = ready(open_page(game()))
    b = page.evaluate("(({ _sw, _ne }) => [_sw.lng, _sw.lat, _ne.lng, _ne.lat])(map.getBounds())")
    assert b[0] <= 146 and b[1] <= -18 and b[2] >= 170 and b[3] >= 0
    assert b[2] - b[0] < 40 and b[3] - b[1] < 40  # and not much more
    assert {"Rabaul", "Port Moresby", "Shortland"} <= names(page)
    assert not {"Henderson Field", "Espiritu Santo"} & names(page)  # own bases show their own names
    assert not {"Truk", "Nouméa", "Townsville", "Kokoda"} & names(page)  # outside, or too small for this zoom
    expect(page.locator("#map")).not_to_contain_text("base", ignore_case=True)


def test_an_old_game_opens_as_before(open_page, game):
    s = morning()
    s.area = None
    page = ready(open_page(game(s)))
    assert page.evaluate("[map.getCenter().lng, map.getCenter().lat, map.getZoom()]") == pytest.approx([161, -9, 5.2])
    assert page.evaluate("map.getSource('outside').serialize().data.features.length") == 0
    look(page, 152, 5, 5)
    assert "Truk" in names(page)


def test_more_names_as_the_map_comes_closer(open_page, game):
    page = ready(open_page(game()))
    seen = []
    for zoom in ZOOMS:
        look(page, 147.6, -8.2, zoom)
        seen.append(names(page))
    assert "Buna" in seen[0] and "Kokoda" not in seen[0]
    assert "Kokoda" in seen[1] and "Gona" not in seen[1]
    assert {"Buna", "Kokoda", "Gona"} <= seen[2]


OVERLAPS = """() => {
  const box = (e) => e.getBoundingClientRect(), map = document.querySelector("#map").getBoundingClientRect();
  const labels = [...document.querySelectorAll(".place.shown span, .mk .tag")].map((e) => [e.textContent, box(e), e.closest(".mk")]);
  const solid = [...document.querySelectorAll(".mk .sym, .maplibregl-ctrl-top-left")].map((e) => [e.className, box(e), e]);
  const hit = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  const bad = [];
  labels.forEach(([n, a, unit], i) => {
    if (unit) return;
    for (const [m, b] of [...labels.filter((_, j) => j !== i), ...solid]) if (hit(a, b)) bad.push(`${n} on ${m}`);
  });
  return bad;
}"""


@pytest.mark.parametrize("zoom", ZOOMS)
def test_names_hide_nothing(open_page, game, zoom):
    page = ready(open_page(game()))
    for lon, lat in ((150, -6), (156, -8), (160.5, -9.3), (166, -12)):
        look(page, lon, lat, zoom)
        assert names(page)
        assert page.evaluate(OVERLAPS) == []


def test_names_stay_on_a_narrow_map(open_page, game):
    page = ready(open_page(game(), width=375, height=800))
    boxes = """() => { const m = map.getContainer().getBoundingClientRect(); return [...document.querySelectorAll(".place.shown span")]
      .map((e) => [e.textContent, e.getBoundingClientRect()]).filter(([, r]) => r.x < m.x || r.right > m.right || r.y < m.y || r.bottom > m.bottom).map(([n]) => n); }"""
    assert names(page) and page.evaluate(boxes) == []
    look(page, 147.6, -8.2, 6)
    assert names(page) and page.evaluate(boxes) == []


def test_a_large_screen_opens_with_major_places_only(open_page, game):
    page = ready(open_page(game(), width=2560, height=1440))
    assert page.locator(".place.shown.r1").count() >= 10
    expect(page.locator(".place.shown.r2")).to_have_count(0)
    page.evaluate("map.jumpTo({ center: [158, -8], zoom: map.getZoom() + 1 })")
    assert page.locator(".place.shown.r2").count() >= 5


def test_an_area_can_be_the_whole_world_round(open_page, game):
    s = morning()
    s.area = Area(south=-60, north=60, west=-180, east=180)
    page = ready(open_page(game(s)))
    look(page, 156, -6, 5)
    assert "Rabaul" in names(page)


def test_the_button_is_remembered(open_page, game):
    page = ready(open_page(game()))
    button = page.get_by_role("button", name="Places")
    expect(button).to_have_attribute("aria-pressed", "true")
    button.click()
    expect(page.locator("[data-place=rabaul] span")).to_be_hidden()
    page.reload()
    ready(page)
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(page.locator(".places")).to_be_hidden()
    button.click()
    expect(page.locator("[data-place=rabaul] span")).to_be_visible()


def test_a_click_on_a_name_reaches_the_map(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    page.get_by_role("button", name="Set waypoint").click()
    name = page.locator("[data-place=rabaul] span")
    assert name.evaluate("e => { const r = e.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === e; }")
    name.click()
    p = page.evaluate("S.draft.moves[0].waypoint")
    assert abs(p["lat"] + 4.2) < 0.6 and 151 < p["lon"] < 154
    expect(page.locator("#panel")).not_to_contain_text("outside the game area")


def test_modern_name_is_one_hover_away(open_page, game):
    page = ready(open_page(game()))
    look(page, 162, -8.4, 6)
    expect(page.locator("[data-place=stewart]")).to_have_attribute("title", "Stewart Islands (now Sikaiana)")


def test_a_waypoint_outside_the_area_is_marked(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    look(page, 168, -10, 5)
    page.get_by_role("button", name="Set waypoint").click()
    x, y = page.evaluate("(() => { const p = px({ lon: 172, lat: -10 }), r = map.getContainer().getBoundingClientRect(); return [p.x + r.x, p.y + r.y]; })()")
    page.mouse.click(x, y)
    expect(page.locator("#panel")).to_contain_text("This waypoint is outside the game area.")


def test_contacts_say_where(open_page, game, site):
    path = game()
    page = ready(open_page(path))
    words = site.view(path.partition("=")[2])["contacts"][0]["near"]
    assert re.match(r"\d+ nm [a-z-]+ of ", words)
    expect(page.locator("#panel li", has_text="A-C")).to_contain_text(words)


def test_a_game_across_the_date_line(open_page, game, site):
    """Midway: TF 16 just east of 180°, a search and a course that cross it, and a waypoint clicked on the far side."""
    s = morning()
    s.area = Area(south=20, north=36, west=170, east=-170)
    for i, u in enumerate([*s.task_forces, *s.airbases]):
        u.pos = Pos(lat=24 + i, lon=-179.5 if i % 2 else 179.5)
    s.contacts = []
    tf = s.tf("TF16")
    tf.waypoint, tf.speed_kn = destination(tf.pos, 270, 120), 10
    path = game(s)
    page = ready(open_page(path))
    assert "Midway" in names(page)
    on_map = """() => { const m = map.getContainer().getBoundingClientRect();
      return S.markers.every((k) => { const r = k.getElement().getBoundingClientRect(); return r.x > m.x && r.right < m.right && r.y > m.y && r.bottom < m.bottom; }); }"""
    assert page.evaluate(on_map)
    select_tf16(page)
    assert "Midway" in names(page)  # selecting TF 16 moves the map, and its middle is now -180 and not 180
    assert page.evaluate(on_map)
    page.get_by_role("button", name="Add search").first.click()
    spans = """() => ["areas", "lines"].flatMap((id) => map.getSource(id).serialize().data.features.map((f) => {
      const xs = f.geometry.coordinates.flat(f.geometry.type === "Polygon" ? 1 : 0).map((c) => c[0]);
      return Math.max(...xs) - Math.min(...xs); }))"""
    widths = page.evaluate(spans)
    assert len(widths) >= 2 and max(widths) < 25
    page.get_by_role("button", name="Set waypoint").click()
    page.wait_for_function("!map.isMoving()")  # selecting TF 16 set it gliding
    x, y = page.evaluate("(() => { const p = px({ lon: -175, lat: 30 }), r = map.getContainer().getBoundingClientRect(); return [p.x + r.x, p.y + r.y]; })()")
    page.mouse.click(x, y)
    p = page.evaluate("S.draft.moves[0].waypoint")
    assert p["lon"] == pytest.approx(-175, abs=0.1) and p["lat"] == pytest.approx(30, abs=0.1)
    expect(page.locator("#panel")).not_to_contain_text("outside the game area")
    expect(page.locator(".gl.lon", has_text="180°")).to_have_text("180°")
    expect(page.locator(".gl.lon", has_text="175°W")).to_be_visible()


def test_names_and_clouds_stay_when_the_map_goes_past_the_date_line(open_page, game):
    s = morning()
    s.weather = [Front(id="W", name="Front", pos=Pos(lat=-8, lon=165), at=s.time, radius_nm=60)]
    page = ready(open_page(game(s)))
    look(page, 178, -9, 3)
    before = names(page)
    cloud = page.locator(".clouds img")
    expect(cloud).to_be_visible()
    x = cloud.bounding_box()["x"]
    page.mouse.move(700, 500)  # drag the map to the left, as a player does
    page.mouse.down()
    page.mouse.move(640, 500, steps=6)
    page.wait_for_timeout(200)  # hold still, so that the map does not glide on
    page.mouse.up()
    page.wait_for_function("map.getCenter().lng < 0 && !map.isMoving()")
    assert "Bougainville" in before & names(page)
    assert 0 < x - cloud.bounding_box()["x"] < 200
    expect(page.locator(".gl.lon", has_text="170°E")).to_be_visible()
    expect(page.locator(".gl.lon", has_text="170°W")).to_be_visible()


CONTRAST = """(sea) => {
  const lum = (c) => { const v = c.map((x) => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
  const hex = (s) => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16)), t = SEA_THEMES[sea];
  return [...document.querySelectorAll(".place.shown")].flatMap((e) => [t.sea, t.land].map((bg) => {
    const a = lum(getComputedStyle(e).color.match(/\\d+/g).slice(0, 3).map(Number)), b = lum(hex(bg));
    return (Math.max(a, b) + .05) / (Math.min(a, b) + .05); }));
}"""


def test_names_are_readable_on_both_seas(open_page, game):
    page = ready(open_page(game()))
    look(page, 156, -8, 7)
    assert min(page.evaluate(CONTRAST, "dark")) >= 4.5
    page.get_by_role("button", name="Light sea").click()
    assert min(page.evaluate(CONTRAST, "light")) >= 4.5
