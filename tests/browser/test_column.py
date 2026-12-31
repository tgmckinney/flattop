"""The column beside the map and the card of the selected force."""

import json
import sqlite3
from datetime import timedelta

import pytest
from pages import NEXT, add_strike, fits_width, morning, next_phase, open_force, orders, select_tf16, type_in
from playwright.sync_api import Page, expect
from test_deck import arm, report, ship, strike_on
from test_upcoming import flying, sunk

from flattop.engine import step
from flattop.geo import destination
from flattop.resolve import AutoResolver, TabletopSurfaceResolver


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
    for x in locators:
        for tries_left in range(20, -1, -1):  # a new drawing can replace the element between the search and the look
            found = x.evaluate("""e => { const r = e.getBoundingClientRect(), top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                return { there: e.isConnected, box: [r.left, r.top, r.right, r.bottom], window: [innerWidth, innerHeight],
                    fits: r.width > 0 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight, clear: e.contains(top) }; }""")
            if found["there"] or not tries_left:
                break
        assert found["there"] and found["fits"] and found["clear"], (x, found)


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


# --- the layouts -------------------------------------------------------------------------------

LAYOUTS = {"situation": "Situation", "sections": "Color sections", "tabs": "Tabs"}


def use(page: Page, layout: str) -> None:
    page.get_by_label("Layout", exact=True).select_option(label=LAYOUTS[layout])
    assert page.evaluate("Column.layout") == layout


def test_each_layout_sends_the_same_orders(open_page, site):
    sent = {}
    for layout in LAYOUTS:
        token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
        site.put(token, morning())
        page = open_page(f"/?seat={token}")
        use(page, layout)
        sent[layout] = give_all_orders(page)
    waypoint = [round(v, 1) for s in sent.values() for v in s["moves"][0].pop("waypoint").values()]
    assert waypoint == waypoint[:2] * 3
    assert sent["situation"] == sent["sections"] == sent["tabs"]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_next_phase_is_always_in_the_window(open_page, site, seat, layout):
    site.put(seat, busy_morning())
    page = open_page(f"/?seat={seat}", width=1280, height=720)
    use(page, layout)
    open_force(page, "TF 16")
    page.evaluate("for (let i = 0; i < 9; i++) S.draft.searches.push({ source_id: 'TF16', ship: null, aircraft: 'SOC', count: 1, bearing_from: 0, bearing_to: 10 }); render()")
    inside(page, page.get_by_role("button", name=NEXT), page.get_by_role("button", name="Run until something happens"))


def test_a_change_of_layout_keeps_the_work(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    page.get_by_role("button", name="Stop", exact=True).click()
    type_in(page, "Enterprise, SBD", 9)
    for layout in ("sections", "tabs", "situation", "tabs"):
        use(page, layout)
        expect(page.get_by_label("Enterprise, SBD", exact=True)).to_have_count(1)
        expect(page.get_by_label("Enterprise, SBD", exact=True)).to_have_value("9")
        expect(orders(page).locator("li")).to_have_count(1)
    page.reload()
    expect(page.get_by_label("Layout", exact=True)).to_have_value("tabs")
    expect(page.get_by_role("tab")).to_have_count(4)


def tab(page: Page, name: str):
    return page.get_by_role("tab", name=name)


@pytest.mark.parametrize("first", ["TF 16", None])
def test_target_in_tabs_goes_to_the_forces_tab(open_page, seat, first):
    page = open_page(f"/?seat={seat}")
    use(page, "tabs")
    if first:
        open_force(page, first)
    tab(page, "Enemy").click()
    page.get_by_role("button", name="Target A-C9").click()
    expect(tab(page, "Forces")).to_have_attribute("aria-selected", "true")
    open_force(page, "TF 16")
    expect(page.get_by_label("Target", exact=True)).to_have_value("A-C9")


def test_a_tab_marks_news(open_page, site, seat):
    page = open_page(f"/?seat={seat}")
    use(page, "tabs")
    expect(tab(page, "Enemy 1")).not_to_contain_text("new")
    s = morning()
    s.time += timedelta(minutes=10)
    report(s, "KB", off=30, id_="A-C10")
    site.put(seat, s)
    next_phase(page)
    expect(tab(page, "Enemy")).to_contain_text("new")
    expect(tab(page, "Weather")).not_to_contain_text("new")
    tab(page, "Enemy").click()
    expect(tab(page, "Enemy")).not_to_contain_text("new")
    tab(page, "Forces").click()
    expect(tab(page, "Enemy")).not_to_contain_text("new")


def test_tabs_work_with_the_keyboard(open_page, seat):
    page = open_page(f"/?seat={seat}")
    use(page, "tabs")
    tab(page, "Forces").focus()
    for key, name in (("ArrowRight", "Enemy"), ("ArrowRight", "In the air"), ("ArrowLeft", "Enemy"), ("ArrowLeft", "Forces"), ("ArrowLeft", "Weather")):
        page.keyboard.press(key)
        expect(tab(page, name)).to_be_focused()
        expect(tab(page, name)).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Tab")
    assert page.evaluate("!document.activeElement.matches('[role=tab]')")


def test_a_battle_result_is_on_top_in_each_layout(open_page, site):
    seat = site.new_game(mode="solo", solo_side="allied", resolver="tabletop")["allied"]
    site.put(seat, strike_on(morning(), "TF16", {"D3A": 18}))
    page = open_page(f"/?seat={seat}")
    box = page.get_by_label("Enterprise, bomb", exact=True)
    box.fill("2")
    page.get_by_label("Layout", exact=True).focus()
    for layout in LAYOUTS:
        use(page, layout)
        expect(box).to_have_value("2")
        assert page.evaluate("document.querySelector('#scroll').firstElementChild.textContent").startswith("Battle awaiting result")
    open_force(page, "TF 16")
    expect(box).to_have_value("2")


@pytest.mark.parametrize("script", ["Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } })", "localStorage.setItem('flattop.layout', 'broken')"])
def test_a_blocked_or_broken_storage_gives_the_default(open_page, seat, script):
    page = open_page("/guide.html")
    page.add_init_script(script)
    page.goto(page.url.replace("guide.html", f"?seat={seat}"))
    expect(page.get_by_label("Layout", exact=True)).to_have_value("situation")
    use(page, "sections")
    open_force(page, "TF 16")


# --- the umpire, the setup page and phones -----------------------------------------------------

def test_the_umpire_has_one_layout(open_page, site):
    seats = site.new_game(mode="umpire", resolver="tabletop")
    s = strike_on(busy_morning(), "TF16", {"D3A": 18})
    site.put(seats["umpire"], s)
    page = open_page(f"/?seat={seats['umpire']}")
    expect(page.get_by_label("Enterprise, bomb", exact=True)).to_be_visible()
    expect(page.get_by_label("Layout", exact=True)).to_be_hidden()
    heads = page.locator("#scroll > section > h2").all_text_contents()
    assert [h.rstrip("0123456789") for h in heads] == ["Battle awaiting result", "Umpire", "Coming up", "Contacts of both sides", "Weather"]
    dock = page.locator("#dock")
    expect(dock.get_by_role("button", name="Advance one phase now")).to_be_disabled()
    expect(dock.get_by_role("button", name="Run", exact=True)).to_be_disabled()
    expect(page.locator("#log")).to_be_visible()
    page.locator(".mk[title*='TF 16']").click()
    expect(page.locator(CARD)).to_be_hidden()


def test_numbers_for_a_battle_stay_while_the_umpire_waits(open_page, site):
    seats = site.new_game(mode="umpire", resolver="tabletop")
    site.put(seats["umpire"], strike_on(morning(), "TF16", {"D3A": 18}))
    page = open_page(f"/?seat={seats['umpire']}")
    box = page.get_by_label("Enterprise, bomb", exact=True)
    box.fill("3")
    with page.expect_response("**/api/seats/*", timeout=8000):
        pass
    page.evaluate("render()")
    expect(box).to_have_value("3")
    expect(box).to_be_focused()


def test_the_setup_page_of_open_play_has_no_log_and_no_switch(open_page, site):
    seats = site.new_game(mode="two_player", open={"attacker": "japan"})
    page = open_page(f"/?seat={seats['japan']}")
    expect(page.locator("#scroll section").first).to_be_visible()
    expect(page.locator("#log")).to_be_hidden()
    expect(page.locator(CARD)).to_be_hidden()
    expect(page.locator("#dock")).to_be_hidden()
    expect(page.get_by_label("Layout", exact=True)).to_be_hidden()


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_phone_has_no_sideways_scroll(open_page, site, seat, layout):
    site.put(seat, busy_morning())
    page = open_page(f"/?seat={seat}", width=390, height=844)
    use(page, layout)
    open_force(page, "TF 16")
    page.evaluate("document.querySelector('#game').scrollTop = 0")
    assert fits_width(page)
    assert page.evaluate("[...document.querySelectorAll('#game, #scroll, #dock, #card, #log')].every(e => e.scrollWidth <= e.clientWidth + 1)")
    m = page.locator("#map").bounding_box()
    assert m["height"] >= 300
    for part in ("#card", "#column", "#log"):
        b = page.locator(part).bounding_box()
        assert b is None or b["y"] >= m["y"] + m["height"] - 1, part


def in_view(page: Page, selector: str) -> bool:
    return page.evaluate("s => { const r = document.querySelector(s).getBoundingClientRect(), g = document.querySelector('#game').getBoundingClientRect(); return r.top >= g.top - 1 && r.top < g.bottom - 40; }", selector)


def test_a_phone_shows_what_the_player_asked_for(open_page, seat):
    page = open_page(f"/?seat={seat}", width=390, height=844)
    page.evaluate("document.querySelector('#game').scrollTop = 1e5")
    page.locator(".force-row", has_text="Espiritu").click()
    page.evaluate("document.querySelector('#game').scrollTop = 1e5")
    page.locator(".force-row", has_text="TF 16").click()
    page.wait_for_timeout(100)
    assert in_view(page, CARD)
    expect(page.locator("#log ul")).to_be_visible()  # the card does not take its place
    page.evaluate("document.querySelector('#game').scrollTop = 400")
    page.get_by_role("button", name="Set waypoint").click()
    page.wait_for_timeout(100)
    assert in_view(page, "#map")


# --- feedback ----------------------------------------------------------------------------------

def feedback_box(page: Page):
    page.get_by_role("button", name="Send feedback").click()
    box = page.get_by_role("dialog", name="Send feedback")
    expect(box).to_be_visible()
    return box


def kept(site) -> list[tuple]:
    with sqlite3.connect(site.db) as c:
        return c.execute("SELECT text, layout, width, height, role, phase FROM feedback ORDER BY id").fetchall()


def test_feedback_goes_with_the_layout(open_page, site, seat):
    page = open_page(f"/?seat={seat}", width=1280, height=800)
    use(page, "tabs")
    box = feedback_box(page)
    expect(box.get_by_role("button", name="Send", exact=True)).to_be_disabled()
    box.get_by_label("Your message").fill("The tabs hide <b>too</b> much.")
    box.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator("#toast")).to_have_text("Thank you. Your message is sent.")
    expect(box).to_be_hidden()
    assert kept(site)[-1] == ("The tabs hide <b>too</b> much.", "tabs", 1280, 800, "allied", 1)
    expect(feedback_box(page).get_by_label("Your message")).to_have_value("")


def test_the_box_says_what_it_sends(open_page, seat):
    page = open_page(f"/?seat={seat}", width=1280, height=800)
    use(page, "sections")
    box = feedback_box(page)
    for part in ("Color sections", "1280 × 800", "Allied", "phase 1"):
        expect(box).to_contain_text(part)
    assert box.get_by_label("Your message").get_attribute("maxlength") == "1000"


@pytest.mark.parametrize(("status", "body", "reason"), [(503, "{}", "Service Unavailable"), (429, '{"detail": "Limit reached."}', "Limit reached.")])
def test_feedback_that_fails_keeps_the_text(open_page, site, seat, status, body, reason):
    page = open_page(f"/?seat={seat}")
    before = len(kept(site))
    page.route("**/feedback", lambda r: r.fulfill(status=status, body=body, content_type="application/json"))
    box = feedback_box(page)
    box.get_by_label("Your message").fill("Keep me.")
    box.get_by_role("button", name="Send", exact=True).click()
    expect(box.get_by_role("alert")).to_contain_text(reason)
    expect(box.get_by_label("Your message")).to_have_value("Keep me.")
    page.unroute("**/feedback")
    box.get_by_role("button", name="Send", exact=True).click()
    expect(box).to_be_hidden()
    assert len(kept(site)) == before + 1


def test_escape_closes_the_box_and_keeps_the_text(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    box = feedback_box(page)
    box.get_by_label("Your message").fill("Half a thought")
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()
    expect(page.locator(CARD)).to_be_visible()  # Escape closes one thing
    expect(feedback_box(page).get_by_label("Your message")).to_have_value("Half a thought")


def test_the_umpire_can_send_feedback(open_page, site):
    page = open_page(f"/?seat={site.new_game(mode='umpire')['umpire']}")
    box = feedback_box(page)
    box.get_by_label("Your message").fill("From the umpire")
    box.get_by_role("button", name="Send", exact=True).click()
    expect(box).to_be_hidden()
    assert kept(site)[-1][1] == "umpire"


# --- found in the review -----------------------------------------------------------------------

@pytest.mark.parametrize("end", ["click", "Escape"])
def test_the_card_keeps_its_place_after_a_pick(open_page, seat, end):
    page = open_page(f"/?seat={seat}", height=640)
    select_tf16(page)
    still(page)
    place = "document.querySelector('#card .body').scrollTop"
    page.evaluate(f"{place} = 200")
    before = page.evaluate(place)
    assert before > 100
    page.evaluate("pickOnMap('search')")
    page.evaluate("render()")
    if end == "click":
        page.mouse.click(700, 200)
    else:
        page.keyboard.press("Escape")
    assert page.evaluate("S.picking") is False
    assert page.evaluate(place) == before


@pytest.fixture
def two_battles(open_page, site):
    """The umpire's page with two strikes on the same ship in one phase."""
    seats = site.new_game(mode="umpire", resolver="tabletop")
    s = strike_on(morning(), "TF16", {"D3A": 18})
    other = s.pending[0].model_copy(deep=True)
    other.id = "X-E2"
    s.pending.append(other)
    site.put(seats["umpire"], s)
    page = open_page(f"/?seat={seats['umpire']}")
    expect(page.get_by_label("Enterprise, bomb", exact=True)).to_have_count(2)
    return page


def test_a_number_stays_in_its_own_battle(two_battles):
    page = two_battles
    boxes = page.get_by_label("Enterprise, bomb", exact=True)
    boxes.nth(1).fill("3")
    page.evaluate("render()")
    expect(boxes.nth(0)).to_have_value("0")
    expect(boxes.nth(1)).to_have_value("3")
    expect(boxes.nth(1)).to_be_focused()


def test_a_result_does_not_clear_the_other_battle(two_battles):
    page = two_battles
    boxes = page.get_by_label("Enterprise, bomb", exact=True)
    boxes.nth(0).fill("1")
    boxes.nth(1).fill("4")
    page.get_by_role("button", name="Enter result").first.click()
    expect(boxes).to_have_count(1)
    expect(boxes).to_have_value("4")


def test_the_loss_and_speed_boxes_keep_the_focus(two_battles, open_page, seat):
    page = two_battles
    losses = page.get_by_label("Attackers lost, D3A", exact=True).last
    losses.fill("1")
    page.evaluate("render()")
    page.keyboard.press("End")
    page.keyboard.type("2")
    expect(losses).to_have_value("12")
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    page.locator("#speed").focus()
    page.evaluate("render()")
    expect(page.locator("#speed")).to_be_focused()


@pytest.mark.parametrize("width", [1024, 1280])
def test_the_card_does_not_hide_what_the_map_moves_to(open_page, seat, width):
    page = open_page(f"/?seat={seat}", width=width, height=720)
    row(page, "TF 16").click()
    still(page)
    inside(page, page.locator(".mk[title*='TF 16']"))
    page.locator(".contact-row .plain").first.click()
    still(page)
    x, _ = page.evaluate("(() => { const q = px(S.d.contacts[0].estimated_pos), r = map.getContainer().getBoundingClientRect(); return [q.x + r.x, q.y + r.y]; })()")
    card = page.locator(CARD).bounding_box()
    assert x > card["x"] + card["width"]


def test_a_pick_ends_with_the_phase(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    page.evaluate("pickOnMap('search')")
    next_phase(page)
    assert page.evaluate("S.picking") is False
    expect(page.locator("#card .body")).to_be_visible()


def test_a_surface_action_keeps_its_numbers_and_takes_a_result(open_page, site):
    s = morning()
    s.weather = []
    s.tf("TAN").pos = destination(s.tf("TF16").pos, 0, 3)
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    s = step(s, minutes=10, resolver=AutoResolver(), surface_resolver=TabletopSurfaceResolver()).state
    assert [p.kind for p in s.pending] == ["surface"]
    seats = site.new_game(mode="umpire", resolver="tabletop")
    site.put(seats["umpire"], s)
    page = open_page(f"/?seat={seats['umpire']}")
    box = page.locator("#scroll section").first.locator("input").first
    name = box.get_attribute("aria-label")
    box.fill("1")
    page.evaluate("render()")
    expect(page.get_by_label(name, exact=True)).to_have_value("1")
    page.get_by_role("button", name="Enter result").click()
    expect(page.get_by_text("Battle awaiting result")).to_have_count(0)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("width", [390, 1280])
def test_a_wide_font_does_not_push_anything_out(open_page, site, seat, layout, width):
    """Windows and Linux have wider system fonts than a Mac."""
    site.put(seat, busy_morning())
    page = open_page(f"/?seat={seat}", width=width, height=720)
    use(page, layout)
    page.add_style_tag(content="body, button, input, select { font-family: Verdana, 'DejaVu Sans', sans-serif !important; }")
    open_force(page, "TF 16")
    assert fits_width(page)
    wide = page.evaluate("['#scroll', '#dock', '#tabs', '#card .body', '#log'].filter(s => { const e = document.querySelector(s); return e && e.scrollWidth > e.clientWidth + 1; })")
    assert wide == []
    page.get_by_role("button", name="Run until something happens").scroll_into_view_if_needed()
    inside(page, page.get_by_role("button", name=NEXT), page.get_by_role("button", name="Run until something happens"))


@pytest.mark.parametrize("label", ["Search planes", "Enterprise, SBD", "Fighters to keep up"])
def test_a_redraw_while_the_player_types_keeps_the_place(open_page, site, seat, label):
    """The preview of draft orders can arrive between two keys, and the page draws itself again."""
    site.put(seat, morning())
    page = open_page(f"/?seat={seat}")
    open_force(page, "TF 16")
    box = page.get_by_label(label, exact=True)
    box.click()
    page.keyboard.press("ControlOrMeta+A")
    page.evaluate("render()")
    page.keyboard.type("1")
    page.evaluate("render()")
    page.keyboard.type("2")
    expect(box).to_have_value("12")
