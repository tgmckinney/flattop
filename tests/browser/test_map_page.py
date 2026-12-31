"""The map page: setup, the deck panel, and orders that are not sent yet."""

import pytest
from pages import NEXT, add_strike, fits_width, morning, next_phase, orders, select_tf16, type_in
from playwright.sync_api import expect
from replays import finish, ready
from test_deck import park


@pytest.fixture
def seat(site):
    token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
    site.put(token, morning())
    return token


def test_setup_form_makes_a_game(open_page):
    page = open_page("/")
    page.get_by_role("button", name="Create game").click()
    page.locator("#seat-links a").first.click()
    expect(page.locator("#panel")).to_contain_text("Your forces")


def test_create_waits_until_the_form_is_ready(open_page):
    """A press before that would send the bare form: the page loads again and no game is made."""
    page, held = open_page("/"), []
    page.route("**/api/open-play", held.append)
    with page.expect_request("**/api/open-play"):
        page.reload()
    button = page.get_by_role("button", name="Create game")
    expect(button).to_be_disabled()
    page.wait_for_timeout(50)
    held.pop().continue_()
    expect(button).to_be_enabled()


def test_a_strike_from_draft_to_launch(open_page, seat):
    page = open_page(f"/?seat={seat}")
    panel = select_tf16(page)
    add_strike(page, F4F=9, SBD=18, TBF=9)
    expect(panel).to_contain_text("arming until 10:30. Ready 11:00. Away by 11:30.")  # before the order is sent
    next_phase(page, 3)
    full = panel.locator(".slots i.up")
    expect(full).to_have_count(0)
    for n in (12, 24, 36):
        next_phase(page)
        expect(full).to_have_count(n)
    expect(panel).to_contain_text("Bomb hits count 2.0 times")
    panel.get_by_role("button", name="Landings first").click()
    expect(panel.get_by_role("button", name="Landings first")).to_have_attribute("aria-pressed", "true")
    expect(orders(page)).to_contain_text("Enterprise: landings first")
    next_phase(page, 3)
    expect(full).to_have_count(0)
    expect(panel).to_contain_text("None in preparation")
    expect(page.locator("#panel")).to_contain_text("A-K1 strike")


def test_one_click_adds_the_strike_right_after_typing(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    add = page.get_by_role("button", name="Add strike")
    expect(add).to_be_disabled()
    type_in(page, "Enterprise, SBD", 40)
    expect(page.locator("#panel")).to_contain_text("Only 36 fit on deck")
    expect(add).to_be_disabled()
    type_in(page, "Enterprise, SBD", 18)
    expect(add).to_be_enabled()
    page.keyboard.press("Tab")
    expect(page.get_by_label("Enterprise, TBF")).to_be_focused()
    type_in(page, "Enterprise, TBF", 6)
    add.click()
    expect(orders(page)).to_contain_text("18 SBD, 6 TBF from Enterprise")


def test_a_strike_at_a_map_point_waits_on_deck_for_launch_now(open_page, seat):
    page = open_page(f"/?seat={seat}")
    panel = select_tf16(page)
    page.get_by_label("Target", exact=True).select_option("point")
    page.get_by_label("When armed").select_option("deck")
    type_in(page, "Enterprise, SBD", 12)
    page.get_by_role("button", name="Pick the point").click()
    page.wait_for_function("!map.isMoving()")
    x, y = page.evaluate("""() => { const p = unit("TF16").pos, q = px({ lat: p.lat + 1.5, lon: p.lon }), r = map.getContainer().getBoundingClientRect();
        return [q.x + r.x, q.y + r.y]; }""")  # 90 nm north, inside the strike radius
    page.mouse.click(x, y)
    page.get_by_role("button", name="Add strike").click()
    expect(orders(page)).to_contain_text("a map point")
    next_phase(page, 4)
    panel.get_by_role("button", name="Launch 12 now").click()
    expect(orders(page)).to_contain_text("Enterprise: launch what is on deck")
    next_phase(page)
    expect(page.locator("#panel")).to_contain_text("A-K1 strike")


def test_patrol(open_page, seat):
    page = open_page(f"/?seat={seat}")
    panel = select_tf16(page)
    panel.get_by_label("Fighters to keep up").fill("6")
    panel.get_by_role("button", name="Set the patrol of Enterprise").click()
    expect(orders(page)).to_contain_text("Enterprise: 6 on CAP")
    next_phase(page)
    expect(panel).to_contain_text("6 up until 12:10")


def test_a_refused_order_shows_its_reason_and_the_draft_stays(open_page, site, seat):
    page = open_page(f"/?seat={seat}")
    panel = select_tf16(page)
    add_strike(page, SBD=24)
    expect(panel).to_contain_text("Ready 10:50")
    changed = morning()
    park(changed, "Enterprise", up={"SBD": 12})  # the deck changes after the order was drafted
    site.put(seat, changed)
    panel.get_by_role("button", name="Landings first").click()
    expect(orders(page).locator(".refused")).to_contain_text("already in preparation")
    page.get_by_role("button", name=NEXT).click()
    expect(page.locator("#toast")).to_contain_text("already in preparation")
    expect(orders(page)).to_contain_text("24 SBD from Enterprise")
    site.put(seat, morning())
    panel.get_by_role("button", name="Strike first").click()
    expect(orders(page).locator(".refused")).to_have_count(0)


def test_a_failed_preview_keeps_the_last_schedule_and_recovers(open_page, seat):
    page = open_page(f"/?seat={seat}")
    panel = select_tf16(page)
    add_strike(page, SBD=24)
    expect(panel).to_contain_text("Ready 10:50")
    page.route("**/preview", lambda r: r.fulfill(status=500, body="{}"))
    with page.expect_response("**/preview"):
        panel.get_by_role("button", name="Landings first").click()
    expect(panel).to_contain_text("Not current")
    expect(panel).to_contain_text("Ready 10:50")
    page.unroute("**/preview")
    expect(panel).not_to_contain_text("Not current")


def test_an_old_preview_that_comes_late_is_ignored(open_page, seat):
    page = open_page(f"/?seat={seat}")
    panel = select_tf16(page)
    add_strike(page, SBD=24)
    expect(panel).to_contain_text("Ready 10:50")
    held = []
    page.route("**/preview", lambda r: r.continue_() if held else held.append(r))
    with page.expect_request("**/preview"):
        panel.get_by_role("button", name="Landings first").click()
    expect(panel).to_contain_text("Not current")
    panel.get_by_role("button", name="Strike first").click()
    expect(panel).not_to_contain_text("Not current")
    held[0].fulfill(json={"forecast": {}, "decks": {}})
    page.wait_for_timeout(200)  # time for the old answer to do harm
    expect(panel).to_contain_text("Ready 10:50")


def test_phone_width(open_page, seat):
    page = open_page(f"/?seat={seat}", width=390, height=844)
    select_tf16(page)
    assert fits_width(page)


@pytest.mark.parametrize("side", ["allied", "japan"])
def test_a_solo_game_runs_to_the_end(open_page, site, side):
    token = site.new_game(mode="solo", solo_side=side, phase_minutes=60)[side]
    page = open_page(f"/?seat={token}")
    run = page.get_by_role("button", name="Run until something happens")
    status = page.locator("#status")
    for _ in range(150):
        expect(run).to_be_visible()
        if run.is_disabled():
            break
        before = status.inner_text()
        run.click()
        expect(status).not_to_have_text(before)
    expect(status).to_contain_text("scenario ended")
    expect(page.locator("#report-link")).to_be_visible()


def test_the_replay_opens_from_a_finished_game(open_page, site):
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    page = open_page(f"/?seat={seat}")
    expect(page.locator("#status")).not_to_be_empty()
    replay = page.locator("#replay-link")
    expect(replay).to_be_hidden()
    finish(site, seat)
    page.reload()
    expect(page.locator("#report-link")).to_be_visible()
    expect(replay).to_be_visible()
    expect(replay).to_have_attribute("href", f"/replay.html?seat={seat}")
    page.goto(site.url + replay.get_attribute("href"))
    ready(page)
