"""A tabletop battle from the form to the ship's record, and the forces page."""

import pytest
from pages import fits_width, morning
from playwright.sync_api import expect
from test_deck import park, planes, strike_on


@pytest.fixture
def battle(site):
    """(seat, engagement id): Enterprise is caught with a full deck."""
    seat = site.new_game(mode="solo", solo_side="allied", resolver="tabletop")["allied"]
    s = morning()
    park(s, "Enterprise", up=planes(36))
    s = strike_on(s, "TF16", {"D3A": 18, "A6M": 6})
    site.put(seat, s)
    return seat, s.pending[0].id


def test_a_battle_from_the_form_to_the_record(open_page, battle):
    seat, _ = battle
    page = open_page(f"/?seat={seat}")
    expect(page.locator("#panel td .deck-warn")).to_contain_text("36 on deck, bombs × 2.00")
    page.get_by_label("Enterprise, bomb").fill("2")
    page.get_by_role("button", name="Enter result").click()
    expect(page.locator("ul.log")).to_contain_text("aircraft burned on deck. 2 more points")
    page = open_page(f"/forces.html?seat={seat}#ship/TF16/Enterprise")
    record = page.locator("article.plate")
    expect(record).to_contain_text("Bomb, 2 points")
    expect(record).to_contain_text("Fire among aircraft, 2 points")
    expect(record.get_by_role("heading", name="Aircraft")).to_be_visible()


def test_print_cards_state_the_planes_caught(open_page, battle):
    seat, engagement = battle
    page = open_page(f"/forces.html?seat={seat}#print/battle/{engagement}")
    expect(page.locator(".card", has_text="Enterprise")).to_contain_text("36 on deck, bombs × 2.00")


def test_the_fleet_opens_a_ship_record_on_a_phone(open_page, battle):
    page = open_page(f"/forces.html?seat={battle[0]}", width=390, height=844)
    page.get_by_role("link", name="Enterprise").first.click()
    expect(page.locator("article.plate")).to_contain_text("Yorktown-class carrier")
    assert fits_width(page)


def test_the_guide_opens_on_a_phone(open_page):
    page = open_page("/guide.html#deck", width=390, height=844)
    expect(page.get_by_role("heading", name="Run the flight decks")).to_be_in_viewport()
    assert fits_width(page)
    page.add_style_tag(content="* { font-family: Verdana, 'DejaVu Sans' !important }")  # some systems have a wide font
    assert fits_width(page)
