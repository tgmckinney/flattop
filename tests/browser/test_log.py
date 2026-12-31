"""The log on the map."""

from datetime import timedelta

import pytest
from pages import morning, open_force
from playwright.sync_api import Page, expect

from flattop.model import Event, Side


@pytest.fixture
def seat(site):
    token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
    s = morning()
    for i in range(50):
        s.log.append(Event(time=s.time - timedelta(minutes=50 - i), kind="search_returned", visible_to=[Side.ALLIED], text=f"Entry {i}."))
    s.log.append(Event(time=s.time, kind="sighting", visible_to=[Side.ALLIED], text="Carriers to the north.", refs={"contact": "A-C9"}))
    s.log.append(Event(time=s.time, kind="sighting", visible_to=[Side.ALLIED], text="An old report.", refs={"contact": "A-C1"}))
    site.put(token, s)
    return token


def log(page: Page):
    return page.locator("#log")


def box(page: Page, selector: str) -> dict:
    expect(page.locator(selector)).to_be_visible()  # the game can still be loading
    return page.locator(selector).bounding_box()


def in_map(page: Page) -> None:
    m, b = box(page, "#map"), box(page, "#log")
    assert b["x"] >= m["x"] and b["y"] >= m["y"], (m, b)
    assert b["x"] + b["width"] <= m["x"] + m["width"] + 1 and b["y"] + b["height"] <= m["y"] + m["height"] + 1, (m, b)


def apart(page: Page, a: str, b: str) -> bool:
    p, q = box(page, a), box(page, b)
    return p["x"] + p["width"] <= q["x"] or q["x"] + q["width"] <= p["x"] or p["y"] + p["height"] <= q["y"] or q["y"] + q["height"] <= p["y"]


def test_the_log_is_at_the_bottom_right_newest_first(open_page, seat):
    page = open_page(f"/?seat={seat}")
    entries = log(page).locator("li")
    expect(entries).to_have_count(40)
    expect(entries.first).to_contain_text("An old report.")
    m, b = box(page, "#map"), box(page, "#log")
    assert m["x"] + m["width"] - b["x"] - b["width"] < 20 and m["y"] + m["height"] - b["y"] - b["height"] < 45
    in_map(page)
    assert apart(page, "#log", ".maplibregl-ctrl-attrib")


def test_shrink_leaves_the_newest_entry(open_page, seat):
    page = open_page(f"/?seat={seat}")
    log(page).get_by_role("button", name="Shrink").click()
    expect(log(page).locator("ul")).to_be_hidden()
    expect(log(page)).to_contain_text("An old report.")
    assert box(page, "#log")["height"] < 45
    page.reload()
    expect(log(page).locator("ul")).to_be_hidden()
    log(page).get_by_role("button", name="Open").click()
    expect(log(page).locator("li").first).to_be_visible()


def drag(page: Page, dx: float, dy: float) -> None:
    b = box(page, "#log .title")
    x, y = b["x"] + 60, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)
    page.mouse.up()


def test_float_drag_and_fix(open_page, seat):
    page = open_page(f"/?seat={seat}")
    home = box(page, "#log")
    drag(page, -100, -100)
    assert box(page, "#log") == home  # fixed
    log(page).get_by_role("button", name="Float").click()
    assert box(page, "#log") == home
    drag(page, -150, -120)
    moved = box(page, "#log")
    assert (moved["x"], moved["y"]) == pytest.approx((home["x"] - 150, home["y"] - 120), abs=1)
    page.locator("#log .title").focus()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowUp")
    keys = box(page, "#log")
    assert keys["x"] < moved["x"] and keys["y"] < moved["y"]
    page.reload()
    expect(log(page)).to_be_visible()
    assert box(page, "#log") == pytest.approx(keys, abs=1)
    log(page).get_by_role("button", name="Fix").click()
    assert box(page, "#log") == home


def test_the_log_stays_inside_a_smaller_window(open_page, seat):
    page = open_page(f"/?seat={seat}", width=1600, height=1000)
    log(page).get_by_role("button", name="Float").click()
    drag(page, 900, 900)
    in_map(page)
    page.set_viewport_size({"width": 1024, "height": 700})
    page.wait_for_timeout(200)
    in_map(page)
    drag(page, -2000, -2000)
    in_map(page)


def test_a_new_drawing_does_not_stop_a_drag(open_page, seat):
    page = open_page(f"/?seat={seat}")
    log(page).get_by_role("button", name="Float").click()
    a = box(page, "#log")
    x, y = a["x"] + 60, a["y"] + 12
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 50, y - 50)
    page.evaluate("render()")
    page.mouse.move(x - 100, y - 100)
    page.mouse.up()
    assert box(page, "#log")["x"] == pytest.approx(a["x"] - 100, abs=1)


def test_a_click_moves_the_map_to_a_contact(open_page, seat):
    page = open_page(f"/?seat={seat}")
    expect(log(page).locator("li button")).to_have_count(1)  # the other contact is lost
    page.evaluate("map.jumpTo({ center: [150, 0] })")
    log(page).get_by_role("button", name="Carriers to the north.").click()
    page.wait_for_function("!map.isMoving()")
    c = page.evaluate("[map.getCenter().lng, S.d.contacts[0].estimated_pos.lon]")
    assert c[0] == pytest.approx(c[1], abs=0.05)


@pytest.mark.parametrize("width", [1024, 1280, 1600])
def test_the_log_and_the_card_do_not_overlap(open_page, seat, width):
    page = open_page(f"/?seat={seat}", width=width, height=768)
    entries = log(page).locator("ul")
    expect(entries).to_be_visible()
    open_force(page, "TF 16")
    assert apart(page, "#log", "#card")
    in_map(page)
    if width == 1024:
        expect(entries).to_be_hidden()
        page.keyboard.press("Escape")
        expect(entries).to_be_visible()
    else:
        expect(entries).to_be_visible()


def test_the_log_does_not_block_the_map(open_page, seat):
    page = open_page(f"/?seat={seat}")
    b = box(page, "#log")
    before = page.evaluate("map.getCenter().lng")
    x, y = b["x"] - 30, b["y"] + 40
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 80, y, steps=4)
    page.mouse.up()
    assert page.evaluate("map.getCenter().lng") > before
    zoom = page.evaluate("map.getZoom()")
    page.mouse.move(b["x"] + 40, b["y"] - 20)
    page.mouse.wheel(0, -300)
    page.wait_for_function("z => map.getZoom() > z", arg=zoom)
    expect(page.locator(".maplibregl-ctrl-attrib")).to_be_visible()


def test_an_empty_log_says_so(open_page, site):
    token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
    s = morning()
    s.log.clear()
    site.put(token, s)
    expect(log(open_page(f"/?seat={token}"))).to_contain_text("Nothing yet.")


def test_the_flight_deck_view_has_one_log(open_page, seat):
    page = open_page(f"/?seat={seat}#deck/TF16/Enterprise")
    expect(page.locator("#deck-view ul.log li")).to_have_count(40)
    expect(page.locator("ul.log")).to_have_count(1)
