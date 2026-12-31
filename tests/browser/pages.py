"""Steps that the browser tests share. Each one works as a player does: real keys and clicks."""

import re
from collections import Counter
from datetime import datetime

from playwright.sync_api import Locator, Page, expect
from test_deck import report

from flattop.geo import destination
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


def add_strike(page: Page, ship: str = "Enterprise", **planes: int) -> None:
    for k, n in planes.items():
        type_in(page, f"{ship}, {k}", n)
    page.get_by_role("button", name="Add strike").click()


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
