"""Search orders: aim on the map, the width of the arc, typed bearings, and a wrong order."""

import re

import pytest
from pages import morning, next_phase, orders, select_tf16, type_in
from playwright.sync_api import Page, expect

from flattop.geo import Pos, bearing_deg, destination


@pytest.fixture
def page(open_page, site) -> Page:
    token = site.new_game(mode="solo", solo_side="allied")["allied"]
    site.put(token, morning())
    page = open_page(f"/?seat={token}")
    page.wait_for_function("map?.getSource('lines') && S.d && S.markers.length")
    page.locator("#panel li.click", has_text="Ndeni").first.click()
    type_in(page, "Search planes", 4)
    return page


def spot(page: Page, p: Pos) -> tuple[float, float]:
    page.evaluate("([lon, lat]) => map.jumpTo({ center: [lon, lat], zoom: 6 })", [p.lon, p.lat])
    return page.evaluate("([lon, lat]) => { const q = px({ lon, lat }), r = map.getContainer().getBoundingClientRect(); return [q.x + r.x, q.y + r.y]; }",
                         [p.lon, p.lat])


def aim(page: Page, p: Pos) -> None:
    page.get_by_role("button", name="Aim on map").click()
    page.mouse.click(*spot(page, p))


def arc(page: Page) -> tuple[int, int]:
    return tuple(int(page.get_by_label(f"Bearing {end}").input_value()) for end in ("from", "to"))


def coverage(page: Page):
    return page.locator(".coverage")


def ndeni() -> Pos:
    return next(b.pos for b in morning().airbases if b.name == "Ndeni")


def test_a_click_on_the_map_aims_the_search(page):
    aim(page, destination(ndeni(), 350, 200))
    assert arc(page) == (330, 10)  # 4 planes cover 40 degrees, and the arc can cross north
    expect(coverage(page)).to_have_text("40° wide, full coverage")
    expect(page.get_by_role("button", name="Aim on map")).to_be_visible()  # the click is used up
    type_in(page, "Search planes", 6)
    assert arc(page) == (320, 20)
    page.get_by_role("button", name="Add search").click()
    expect(orders(page)).to_contain_text("Ndeni: search 6 PBY, 320°–20°")


def test_a_wider_arc_shows_what_it_costs(page):
    aim(page, destination(ndeni(), 270, 200))
    narrower = page.get_by_role("button", name="Narrower")
    expect(narrower).to_be_disabled()
    for _ in range(5):
        page.get_by_role("button", name="Wider").click()
    assert arc(page) == (225, 315)
    expect(coverage(page)).to_have_text("90° wide, 44% coverage")
    narrower.click()
    assert arc(page) == (230, 310)
    expect(coverage(page)).to_have_text("80° wide, 50% coverage")


def test_wider_stops_at_a_full_circle(page):
    for _ in range(40):
        if page.get_by_role("button", name="Wider").is_disabled():
            break
        page.get_by_role("button", name="Wider").click()
    expect(coverage(page)).to_have_text("360° wide, 11% coverage")


def test_the_planes_set_the_width_until_a_bearing_is_typed(page):
    assert arc(page) == (0, 40)
    type_in(page, "Bearing from", 270)
    type_in(page, "Bearing to", 360)
    expect(coverage(page)).to_have_text("90° wide, 44% coverage")
    type_in(page, "Search planes", 9)
    expect(coverage(page)).to_have_text("90° wide, full coverage")
    page.get_by_role("button", name="Add search").click()
    expect(orders(page)).to_contain_text("Ndeni: search 9 PBY, 270°–0°")
    page.wait_for_timeout(600)  # longer than the wait before the page asks the server
    expect(orders(page).locator(".refused")).to_have_count(0)


def test_a_click_on_a_contact_aims_at_it(page):
    s = morning()
    c = page.evaluate("S.d.contacts[0].estimated_pos")
    page.get_by_role("button", name="Aim on map").click()
    page.mouse.click(*spot(page, Pos(**c)))
    a, b = arc(page)
    mid = round(bearing_deg(ndeni(), Pos(**c))) % 360
    assert ((a + 20) % 360, (b - 20) % 360) == (mid, mid) and s.contacts
    expect(page.locator("#toast")).not_to_be_visible()


def test_a_wrong_order_is_named(page):
    page.get_by_role("button", name="Add search").click()
    page.get_by_role("button", name="Add search").click()
    page.evaluate("S.draft.searches[0].count = 0; render()")
    bad = orders(page).locator("li").first
    expect(bad.locator(".refused")).to_have_text(re.compile("^Planes: "))
    expect(orders(page).locator(".refused")).to_have_count(1)
    page.get_by_role("button", name=re.compile("^Next phase")).click()
    expect(page.locator("#toast")).to_contain_text("Ndeni: search 0 PBY")


def test_no_planes_no_search(page):
    type_in(page, "Search planes", 0)
    expect(page.get_by_role("button", name="Add search")).to_be_disabled()


def test_a_carrier_can_aim_a_search(page):
    select_tf16(page)
    aim(page, destination(morning().tf("TF16").pos, 90, 150))
    expect(coverage(page)).to_contain_text("full coverage")


REPEAT = re.compile("^Repeat last searches")


def add_search(page: Page, unit: str, planes: int) -> None:
    if not page.locator("#panel h3", has_text=unit).count():
        page.locator("#panel li.click", has_text=unit).first.click()
    type_in(page, "Search planes", planes)
    page.get_by_role("button", name="Add search").click()


def later(page: Page, site, **time) -> None:
    """Put the game at another hour, with every plane back home."""
    token = re.search("seat=([^#&]+)", page.url)[1]
    s = morning()
    s.time = s.time.replace(**time)
    site.put(token, s)
    page.reload()
    page.wait_for_function("map?.getSource('lines') && S.d && S.markers.length")


def test_repeat_sends_the_last_searches_of_every_force(page, site):
    expect(page.get_by_role("button", name=REPEAT)).to_have_count(0)  # nothing to repeat yet
    add_search(page, "Ndeni", 4)
    next_phase(page)
    add_search(page, "Espiritu Santo", 3)  # in another phase
    next_phase(page)
    later(page, site, day=25, hour=8)
    page.get_by_role("button", name="Repeat last searches (2)").click()
    expect(orders(page)).to_contain_text("Ndeni: search 4 PBY, 0°–40°")
    expect(orders(page)).to_contain_text("Espiritu Santo: search 3")
    expect(page.get_by_role("button", name=REPEAT)).to_have_count(0)  # a second click cannot double them
    next_phase(page)
    assert page.evaluate("S.d.searches.length") == 2


def test_repeat_uses_the_planes_that_are_there(page):
    add_search(page, "Ndeni", 6)  # of 9
    next_phase(page)
    page.get_by_role("button", name="Repeat last searches (1)").click()
    expect(orders(page)).to_contain_text("Ndeni: search 3 PBY")
    expect(page.locator("#toast")).to_contain_text("fewer planes")


def test_repeat_leaves_a_force_that_has_new_searches(page, site):
    add_search(page, "Ndeni", 4)
    next_phase(page)
    later(page, site, day=25, hour=8)
    add_search(page, "Ndeni", 2)
    expect(page.get_by_role("button", name=REPEAT)).to_have_count(0)


def test_repeat_forgets_old_searches_and_waits_for_day(page, site):
    add_search(page, "Ndeni", 4)
    next_phase(page)
    later(page, site, hour=22)
    expect(page.get_by_role("button", name=REPEAT)).to_have_count(0)
    later(page, site, day=25, hour=12)
    expect(page.get_by_role("button", name=REPEAT)).to_have_count(0)


def test_repeat_skips_a_carrier_with_a_closed_deck(page, site):
    page.evaluate("() => { const u = S.d.tfs.find((t) => t.id === 'TF16'); S.draft.searches.push({ source_id: u.id, aircraft: 'SBD', ship: 'Enterprise', count: 4, bearing_from: 0, bearing_to: 40 }); render(); }")
    next_phase(page)
    later(page, site, hour=16)
    expect(page.get_by_role("button", name="Repeat last searches (1)")).to_be_visible()
    page.evaluate("() => { S.body.view.task_forces.find((t) => t.id === 'TF16').ships.find((s) => s.name === 'Enterprise').damage = 5; render(); }")
    expect(page.get_by_role("button", name=REPEAT)).to_have_count(0)
