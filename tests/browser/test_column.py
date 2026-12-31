"""The column beside the map and the card of the selected force."""

import json
from datetime import timedelta

import pytest
from pages import NEXT, add_strike, morning, next_phase, open_force, orders, select_tf16, type_in
from playwright.sync_api import Page, expect
from test_deck import arm, report, ship
from test_upcoming import flying, sunk

from flattop.geo import destination


@pytest.fixture
def seat(site):
    token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
    site.put(token, morning())
    return token


CARD = "#card"


def row(page: Page, name: str):
    return page.locator(".force-row", has_text=name)


def inside(page: Page, *locators) -> None:
    """Every one of these is fully in the window, and nothing is on top of its middle."""
    size = page.viewport_size
    for x in locators:
        b = x.bounding_box()
        assert b and b["x"] >= 0 and b["y"] >= 0 and b["x"] + b["width"] <= size["width"] and b["y"] + b["height"] <= size["height"], (x, b)
        assert x.evaluate("e => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }"), x


def screen(page: Page, pos) -> tuple[float, float]:
    x, y = page.evaluate("(p) => { const q = px(p), r = map.getContainer().getBoundingClientRect(); return [q.x + r.x, q.y + r.y]; }", {"lat": pos.lat, "lon": pos.lon})
    return x, y


def still(page: Page) -> None:
    page.wait_for_function("!map.isMoving()")


def busy_morning():
    s = morning()
    flying(s)
    arm(s, "Saratoga", {"SBD": 12}, id_="A-K8").contact_id = "A-C9"
    for i in range(6):
        report(s, "KB", off=20 * (i + 1), id_=f"A-C{i + 10}")
        s.contacts[-1].reported_at = s.time - timedelta(minutes=10 * (i + 1))
    return s


def test_the_situation_shows_with_no_scroll(open_page, site, seat):
    site.put(seat, busy_morning())
    page = open_page(f"/?seat={seat}", width=1280, height=720)
    page.locator(".mk[title*='TF 16']").click()  # from the map: a click in the list scrolls the column
    expect(page.locator(CARD)).to_be_visible()
    still(page)
    inside(page, page.get_by_role("button", name="Clouds"), page.get_by_role("button", name="Light sea"), page.get_by_role("button", name="Run until something happens"))
    inside(page, page.locator(".contact-row").first, *(page.locator(".event").nth(i) for i in range(3)), page.get_by_role("button", name=NEXT))
    expect(page.locator(".contact-row").first).to_contain_text("Just seen")
    page.get_by_role("button", name="Show all 7 contacts").click()
    expect(page.locator(".contact-row")).to_have_count(7)


def test_the_card_opens_for_a_force_and_closes(open_page, seat):
    page = open_page(f"/?seat={seat}")
    card, tf = page.locator(CARD), row(page, "TF 16")
    expect(card).to_be_hidden()
    tf.click()
    expect(card.get_by_role("heading", level=3).first).to_contain_text("TF 16")
    expect(tf).to_have_attribute("aria-expanded", "true")
    card.get_by_role("button", name="Close").click()
    expect(card).to_be_hidden()
    expect(tf).to_be_focused()
    tf.click()
    page.keyboard.press("Escape")
    expect(card).to_be_hidden()
    tf.click()
    tf.click()
    expect(card).to_be_hidden()
    page.locator(".mk[title*='TF 16']").click()
    expect(card).to_be_visible()


def test_picking_a_point_shrinks_the_card(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    still(page)
    card = page.locator(CARD)
    tall = card.bounding_box()
    page.get_by_role("button", name="Set waypoint").click()
    small = card.bounding_box()
    assert small["height"] < 60 < tall["height"]
    page.keyboard.press("Escape")
    assert page.evaluate("S.picking") is False
    assert card.bounding_box()["height"] == pytest.approx(tall["height"], abs=2)
    page.get_by_role("button", name="Set waypoint").click()
    page.mouse.click(tall["x"] + tall["width"] / 2, tall["y"] + 20)
    assert len(page.evaluate("S.draft.moves")) == 1
    assert card.bounding_box()["height"] > 60


def test_target_fills_the_strike_of_the_open_force(open_page, site, seat):
    s = morning()
    report(s, "KB", off=30, id_="A-C10")
    site.put(seat, s)
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    for id_ in ("A-C10", "A-C9"):
        page.get_by_role("button", name=f"Target {id_}").click()
        expect(page.get_by_label("Target", exact=True)).to_have_value(id_)


def test_target_with_no_force_waits_for_one(open_page, site, seat):
    s = morning()
    report(s, "KB", off=30, id_="A-C10")
    weak = next(b for b in s.airbases if b.name == "Ndeni")
    assert not any(s.aircraft_types[k].strike_radius_nm for k in weak.air)
    site.put(seat, s)
    page = open_page(f"/?seat={seat}")
    page.get_by_role("button", name="Target A-C10").click()
    expect(page.locator("#toast")).to_have_text("Select a force to launch.")
    row(page, "Ndeni").click()
    assert page.evaluate("S.target") == "A-C10"
    row(page, "TF 16").click()
    expect(page.get_by_label("Target", exact=True)).to_have_value("A-C10")
    assert page.evaluate("S.target") is None


def test_a_half_filled_strike_stays_until_the_phase_ends(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    type_in(page, "Enterprise, SBD", 9)
    page.keyboard.press("Escape")
    row(page, "TF 11").click()
    expect(page.get_by_label("Saratoga, SBD", exact=True)).to_have_value("0")
    row(page, "TF 16").click()
    expect(page.get_by_label("Enterprise, SBD", exact=True)).to_have_value("9")
    next_phase(page)
    expect(page.get_by_label("Enterprise, SBD", exact=True)).to_have_value("0")


def test_a_new_drawing_keeps_the_place(open_page, site, seat):
    site.put(seat, busy_morning())
    page = open_page(f"/?seat={seat}", height=600)
    select_tf16(page)
    page.evaluate("document.querySelector('#scroll').scrollTop = 60")
    type_in(page, "Enterprise, SBD", 9)
    places = "[document.querySelector('#scroll').scrollTop, document.querySelector('#card .body').scrollTop]"
    before = page.evaluate(places)
    assert before[0] == 60 and before[1] > 0
    page.evaluate("render()")
    assert page.evaluate(places) == before
    expect(page.get_by_label("Enterprise, SBD", exact=True)).to_be_focused()
    expect(page.get_by_label("Enterprise, SBD", exact=True)).to_have_value("9")


def test_the_card_of_a_sunk_force(open_page, site, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    s = morning()
    sunk(s)
    site.put(seat, s)
    next_phase(page)
    card = page.locator(CARD)
    expect(card).to_contain_text("All ships of this force have sunk.")
    expect(card.get_by_role("button")).to_have_count(1)  # Close


def test_the_flight_deck_view_hides_the_card(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page).get_by_text("Open the deck view").click()
    expect(page.locator(CARD)).not_to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("link", name="Back to the map").click()
    expect(page.locator(CARD)).to_be_visible()


def give_all_orders(page: Page) -> dict:
    """One order of each kind, as a player gives them. Returns what the server receives."""
    s = morning()
    open_force(page, "TF 11")
    page.get_by_role("button", name="Set waypoint").click()
    still(page)
    page.mouse.click(*screen(page, destination(s.tf("TF11").pos, 180, 60)))
    open_force(page, "TF 16")
    page.get_by_role("button", name="Stop", exact=True).click()
    type_in(page, "Fighters to keep up", 4)
    page.get_by_role("button", name="Set the patrol of Enterprise").click()
    page.get_by_role("button", name="Landings first").click()
    type_in(page, "Search planes", 2)
    page.get_by_role("button", name="Add search").click()
    add_strike(page, SBD=9)
    open_force(page, "Henderson")
    type_in(page, "CAP fighters", 2)
    page.get_by_role("button", name="Set", exact=True).click()
    expect(orders(page).locator("li")).to_have_count(7)
    with page.expect_request("**/orders") as sent:
        page.get_by_role("button", name=NEXT).click()
    return json.loads(sent.value.post_data)["orders"]


def test_all_orders_can_be_given(open_page, seat):
    page = open_page(f"/?seat={seat}")
    got = give_all_orders(page)
    assert {k: len(v) for k, v in got.items()} == {"moves": 2, "cap": 2, "decks": 1, "searches": 1, "strikes": 1}
    expect(orders(page).locator("li")).to_have_count(0)


def test_the_newest_state_shows_in_the_list(open_page, site, seat):
    s = morning()
    c = ship(s, "Enterprise")
    c.damage = c.ratings.deck_out_at
    site.put(seat, s)
    page = open_page(f"/?seat={seat}")
    expect(row(page, "TF 16").locator(".state.urgent")).to_have_text("Deck closed")
