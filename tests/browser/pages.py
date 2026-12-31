"""Steps that the browser tests share. Each one works as a player does: real keys and clicks."""

import re
from collections import Counter
from datetime import datetime

from playwright.sync_api import Locator, Page, expect
from test_deck import report

from flattop.geo import Pos, destination
from flattop.model import GameState
from flattop.scenario import load_scenario

NEXT = re.compile("^Next phase")


def morning() -> GameState:
    """24 August, 10:00, clear, everybody stopped. TF 16 has a contact on Kido Butai, 120 nm north."""
    s = load_scenario("eastern_solomons")
    s.time, s.weather = datetime(1942, 8, 24, 10, 0), []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    s.tf("KB").pos = destination(s.tf("TF16").pos, 0, 120)
    report(s, "KB")
    return s


def open_force(page: Page, name: str) -> None:
    """Open a force from the list, if it is not open."""
    row = page.locator(".force-row", has_text=name)
    if row.get_attribute("aria-expanded") != "true":
        row.click()
    expect(row).to_have_attribute("aria-expanded", "true")


def select_tf16(page: Page) -> Locator:
    """Select TF 16 in the list and return the deck panel of Enterprise."""
    open_force(page, "TF 16")
    panel = page.locator(".deck-panel[data-ship=Enterprise]")
    expect(panel).to_be_visible()
    return panel


def type_in(page: Page, label: str, value: object) -> None:
    page.get_by_label(label, exact=True).click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type(str(value))


def card(page: Page) -> Locator:
    return page.locator("#card.strike")


def settled(page: Page) -> None:
    """Wait until the server has answered for what the strike card shows."""
    page.wait_for_function("Strike.at && !Strike.stale && Strike.answer")


def open_strike(page: Page, contact: str = "A-C9", by: str | None = None) -> Locator:
    """Click a contact in the column, or, where the column shows none, the button on the deck or the force. Pick who launches."""
    target, own = page.get_by_role("button", name=f"Target {contact}"), page.get_by_role("button", name="Ready a strike")
    expect(target.or_(own).first).to_be_attached()
    (target if target.is_visible() else own).click()
    settled(page)
    if by:
        row = card(page).locator(".who", has_text=by)
        if row.get_attribute("aria-checked") != "true":
            row.click()
        settled(page)
    return card(page)


def fill_strike(page: Page, ship: str, **planes: int) -> None:
    """Set the load of one carrier or airfield: these planes and no others."""
    for box in card(page).locator(f"input[aria-label^='{ship}, ']").all():
        kind = box.get_attribute("aria-label").split(", ")[1]
        type_in(page, f"{ship}, {kind}", planes.get(kind, 0))
    settled(page)


def add_strike(page: Page, ship: str = "Enterprise", contact: str = "A-C9", **planes: int) -> None:
    """Order a strike from the contact, and go back to the force or the deck that was open."""
    page.wait_for_function("S.d && S.body")
    before, deck = page.evaluate("[S.selected, deckRoute() && location.hash]")
    open_strike(page, contact, ship)
    fill_strike(page, ship, **planes)
    page.get_by_role("button", name="Ready strike").click()
    page.get_by_role("button", name="Close", exact=True).click()
    if deck:
        page.evaluate("(hash) => { location.hash = hash; }", deck)
        expect(page.locator("#deck-view")).to_be_visible()
    elif before:
        page.locator(f".force-row[data-id='{before}']").click()


def aim_on_map(page: Page, at: Pos) -> None:
    """Click this place on the map."""
    page.evaluate("([lon, lat]) => map.jumpTo({ center: [lon - 2, lat], zoom: 6 })", [at.lon, at.lat])
    page.mouse.click(*page.evaluate("""([lon, lat]) => { const p = map.project([lon, lat]), b = map.getContainer().getBoundingClientRect();
        return [p.x + b.left, p.y + b.top]; }""", [at.lon, at.lat]))


def next_phase(page: Page, times: int = 1) -> None:
    for _ in range(times):
        before = page.locator("#clock").inner_text()
        page.get_by_role("button", name=NEXT).click()
        expect(page.locator("#clock")).not_to_have_text(before)


def orders(page: Page) -> Locator:
    """The list of orders that are not sent yet."""
    return page.locator("section", has=page.get_by_role("heading", name="Orders this phase"))


def drawn(page: Page, state: str) -> dict[str, int]:
    """Planes that the deck view draws in one state, by type."""
    return dict(Counter(page.locator(f"#deck-view [data-state={state}]").evaluate_all("els => els.map(e => e.dataset.type)")))


def focused(page: Page) -> str:
    return page.evaluate("document.activeElement.getAttribute('aria-label') || document.activeElement.textContent")


def fits_width(page: Page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def on_top(page: Page, selector: str) -> bool:
    """Can the player see the middle of this element?"""
    return page.evaluate("""s => { const e = document.querySelector(s), r = e.getBoundingClientRect();
        return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }""", selector)
