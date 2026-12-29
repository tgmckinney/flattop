"""The deck view: the deck from above, its orders, and the schedule."""

from datetime import datetime, timedelta

import pytest
from pages import (
    NEXT,
    add_strike,
    drawn,
    fits_width,
    focused,
    morning,
    next_phase,
    on_top,
    orders,
    select_tf16,
    type_in,
)
from playwright.sync_api import Page, expect
from test_deck import park, planes, ship, strike_on

from flattop import deck

ENTERPRISE = "#deck/TF16/Enterprise"


@pytest.fixture
def seat(site):
    token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
    site.put(token, morning())
    return token


def carrier(view: dict, name: str) -> dict:
    return next(s for t in view["task_forces"] for s in t["ships"] if s["name"] == name)


def wanted_bars(view: dict, name: str) -> list[str]:
    """The bars that the server's data asks for: joined where work goes on, cut to the window."""
    now, out = datetime.fromisoformat(view["time"]), []
    for b in carrier(view, name)["deck"]["recent"] + view["forecast"][name]["blocks"]:
        moves = b["kind"] in deck.MOVES
        same = next((x for x in out if (x["lane"], x["kind"], x["end"]) == (b["lane"], b["kind"], b["start"])
                     and (moves or x["planes"] == b["planes"])), None)
        if same is None:
            out.append(dict(b))
        else:
            same["end"] = b["end"]
            same["planes"] += b["planes"] if moves else 0
    shown = [b for b in out if datetime.fromisoformat(b["end"]) > now - timedelta(minutes=30)
             and datetime.fromisoformat(b["start"]) < now + timedelta(minutes=120)]
    return sorted(f"{b['lane']} {b['kind']} {b['start'][11:16]} {b['end'][11:16]} {b['planes']}" for b in shown)


def bars(page: Page) -> list[str]:
    return sorted(page.locator("#deck-view .bar").evaluate_all(
        "els => els.map(e => [e.dataset.lane, e.dataset.kind, e.dataset.from, e.dataset.to, e.dataset.planes].join(' '))"))


def test_every_plane_and_bar_matches_the_data(open_page, site, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    add_strike(page, F4F=9, SBD=18, TBF=9)
    expect(page.locator(".hangar")).to_contain_text("Arming: 9 F4F, 18 SBD, 9 TBF")
    assert drawn(page, "coming") == {}, "planes that arm are in the hangar"
    for minute in range(10, 130, 10):
        next_phase(page)
        view = site.view(seat)
        d = carrier(view, "Enterprise")["deck"]
        p = d["strike"] or {"up": {}, "aircraft": {}}
        up = {k: n for k, n in p["up"].items() if n}
        rest = {k: m for k, n in p["aircraft"].items() if (m := n - p["up"].get(k, 0))}
        assert drawn(page, "up") == up, minute
        assert drawn(page, "coming") == (rest if up and not p["launching"] else {}), minute
        assert drawn(page, "armed") == ({} if up and not p["launching"] else rest), minute
        assert drawn(page, "below") == {k: n for k, n in d["below"].items() if n}, minute
        assert bars(page) == wanted_bars(view, "Enterprise"), minute
    assert drawn(page, "up") == {}, "the strike has left"


def test_landed_planes_waiting_scouts_and_an_armed_strike(open_page, site, seat):
    s = morning()
    park(s, "Enterprise", up={"SBD": 12}, landed={"TBF": 6})
    deck.queue_scouts(s, ship(s, "Enterprise"), "SBD", 8, 0, 90, 200)
    park(s, "Saratoga", below={"SBD": 10, "TBF": 4}).deck.strike.when = "below"
    site.put(seat, s)
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    expect(page.get_by_role("heading", name="On deck: 18 of 36")).to_be_visible()
    assert (drawn(page, "up"), drawn(page, "landed"), drawn(page, "scouts")) == ({"SBD": 12}, {"TBF": 6}, {"SBD": 8})
    page.locator("#deck-view").get_by_role("link", name="Saratoga").click()
    expect(page.get_by_role("heading", name="Saratoga:")).to_be_focused()
    assert (drawn(page, "up"), drawn(page, "armed")) == ({}, {"SBD": 10, "TBF": 4})


def test_back_and_forward_keep_the_draft(open_page, seat):
    page = open_page(f"/?seat={seat}")
    select_tf16(page)
    add_strike(page, SBD=18)
    page.get_by_role("link", name="Open the deck of Enterprise").click()
    expect(page.get_by_role("heading", name="Enterprise:")).to_be_focused()
    expect(page.locator("#panel")).not_to_be_visible()
    page.locator("#deck-view").get_by_role("button", name="Landings first").click()
    page.go_back()
    expect(page.locator("#deck-view")).not_to_be_visible()
    expect(page.get_by_role("link", name="Open the deck of Enterprise")).to_be_focused()
    expect(orders(page)).to_contain_text("Enterprise: landings first")
    expect(orders(page)).to_contain_text("18 SBD from Enterprise")
    page.go_forward()
    expect(page.locator("#deck-view")).to_be_visible()


def test_picking_a_point_goes_to_the_map_and_keeps_the_planes(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    page.get_by_label("Target", exact=True).select_option("point")
    type_in(page, "Enterprise, SBD", 12)
    page.get_by_role("button", name="Pick the point").click()
    expect(page.locator("#panel")).to_be_visible()
    box = page.locator("#map").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.45)
    expect(page.get_by_label("Enterprise, SBD")).to_have_value("12")
    expect(page.get_by_role("button", name="Add strike")).to_be_enabled()


def test_a_redraw_keeps_focus_and_scroll(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    view = page.locator("#deck-view")
    for name in ("Landings first", "Set the patrol of Enterprise", "Add search"):
        view.get_by_role("button", name=name).focus()
        y = view.evaluate("e => e.scrollTop")
        page.keyboard.press("Enter")
        assert focused(page) == name and view.evaluate("e => e.scrollTop") == y, name
    page.get_by_label("When armed").select_option("deck")
    page.get_by_label("When armed").focus()
    page.get_by_label("When armed").select_option("launch")
    assert focused(page) == "When armed"
    type_in(page, "Enterprise, SBD", 12)
    page.get_by_role("button", name="Add strike").focus()
    with page.expect_response("**/preview"):
        page.keyboard.press("Enter")
    expect(page.locator(".hangar")).to_contain_text("Arming: 12 SBD")
    expect(page.locator("#deck-view h2").first).to_be_focused()  # the button is gone: the view keeps the focus
    page.get_by_role("button", name=NEXT).focus()
    clock = page.locator("#clock").inner_text()
    page.keyboard.press("Enter")
    expect(page.locator("#clock")).not_to_have_text(clock)
    assert NEXT.match(focused(page))


def test_the_keyboard_reaches_every_order(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    controls = "[...document.querySelectorAll('#deck-view :is(a, button, input, select)')].filter(e => !e.disabled)"
    page.locator("#deck-view a").first.focus()
    reached = {0}
    total = page.evaluate(f"{controls}.length")
    for _ in range(total + 2):
        page.keyboard.press("Tab")
        reached.add(page.evaluate(f"{controls}.indexOf(document.activeElement)"))
    assert total > 10 and set(range(total)) <= reached


def test_a_refusal_shows_on_top_of_the_view(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    page.route("**/orders", lambda r: r.fulfill(status=422, json={"detail": "refused for a test"}))
    page.get_by_role("button", name=NEXT).click()
    expect(page.locator("#toast")).to_have_text("refused for a test")
    assert on_top(page, "#toast")


def test_a_failed_preview_keeps_the_schedule(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    expect(page.locator("#deck-view .bar").first).to_be_visible()
    before = bars(page)
    page.route("**/preview", lambda r: r.fulfill(status=500, body="{}"))
    with page.expect_response("**/preview"):
        page.locator("#deck-view").get_by_role("button", name="Landings first").click()
    expect(page.locator(".schedule .not-current")).to_be_visible()
    assert bars(page) == before


def test_the_page_draws_before_the_outlines_come(open_page, seat):
    page = open_page(f"/?seat={seat}")
    held = []
    page.route("**/api/ship-classes", held.append)
    page.goto(page.url + ENTERPRISE)
    page.reload()
    expect(page.locator("#deck-view")).to_be_visible()
    expect(page.locator(".island")).to_have_count(0)
    held[-1].continue_()
    expect(page.locator(".island")).to_have_count(1)


def test_closed_and_sunk_carriers(open_page, site, seat):
    s = morning()
    ship(s, "Enterprise").damage = 3
    sunk = ship(s, "Saratoga")
    sunk.damage, sunk.deck.below = sunk.ratings.capacity, {}
    site.put(seat, s)
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    expect(page.locator(".plan")).to_contain_text("closed by damage")
    expect(page.get_by_role("button", name="Strike first")).to_have_count(0)
    page = open_page(f"/?seat={seat}#deck/TF11/Saratoga")
    expect(page.locator("#deck-view")).to_contain_text("Saratoga has sunk")
    expect(page.locator("#deck-view [data-state]")).to_have_count(0)


@pytest.mark.parametrize("address", ["#deck/KB/Shokaku", "#deck/TF16/Nobody", "#deck/%E0%A4%A", "#deck"])
def test_other_addresses_show_the_map(open_page, seat, address):
    """An enemy carrier gets the same answer as one that does not exist."""
    page = open_page(f"/?seat={seat}{address}")
    expect(page.locator("#panel")).to_contain_text("Your forces")
    expect(page.locator("#deck-view")).not_to_be_visible()


@pytest.mark.parametrize("name,islands", [("Shokaku", 1), ("Ryujo", 0)])
def test_japanese_decks(open_page, site, name, islands):
    token = site.new_game(mode="solo", solo_side="japan")["japan"]
    s = morning()
    site.put(token, s)
    tf = next(t.id for t in s.task_forces if any(x.name == name for x in t.ships))
    page = open_page(f"/?seat={token}#deck/{tf}/{name}")
    expect(page.locator(".flight-deck.japan")).to_have_count(1)
    expect(page.locator(".island")).to_have_count(islands)


def test_phone_width_and_reduced_motion(open_page, site, seat):
    s = morning()
    park(s, "Enterprise", up=planes(24))
    site.put(seat, s)
    page = open_page(f"/?seat={seat}{ENTERPRISE}", width=390, height=844, reduced_motion="reduce")
    plan = page.locator(".plan")
    expect(plan).to_be_visible()
    wide = "e => e.scrollWidth > e.clientWidth"
    assert fits_width(page) and not page.locator("#deck-view").evaluate(wide) and plan.evaluate(wide)
    assert page.evaluate("document.getAnimations().length") == 0
    plan.evaluate("e => { e.scrollLeft = 120; }")
    page.locator("#deck-view").get_by_role("button", name="Landings first").click()
    assert plan.evaluate("e => e.scrollLeft") == 120


def test_add_strike_keeps_the_numbers_typed_for_a_sister(open_page, site):
    token = site.new_game(mode="solo", solo_side="japan", phase_minutes=10)["japan"]
    site.put(token, morning())
    page = open_page(f"/?seat={token}")
    page.locator("#panel li.click", has_text="Kido Butai").first.click()
    type_in(page, "Zuikaku, D3A", 9)
    page.get_by_role("link", name="Open the deck of Shokaku").click()
    page.get_by_label("Target", exact=True).select_option("none")
    add_strike(page, "Shokaku", D3A=12)
    expect(orders(page)).to_contain_text("12 D3A from Shokaku")
    page.go_back()
    expect(page.get_by_label("Zuikaku, D3A")).to_have_value("9")
    page.get_by_role("button", name="Add strike").click()
    expect(orders(page)).to_contain_text("9 D3A from Zuikaku")
    expect(page.get_by_label("Zuikaku, D3A")).to_have_count(0)


def test_back_stops_picking_a_point(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    page.get_by_label("Target", exact=True).select_option("point")
    pick = page.get_by_role("button", name="Pick the point")
    pick.click()
    expect(page.get_by_role("button", name="Click the map…")).to_be_visible()
    page.go_back()
    expect(page.locator("#deck-view")).to_be_visible()
    pick.click()
    expect(page.locator("#panel").get_by_role("button", name="Click the map…")).to_be_visible()


@pytest.mark.parametrize("mode,role,says", [("solo", "allied", "Enter it on the map page"),
                                            ("umpire", "allied", "The umpire enters it")])
def test_who_enters_a_battle_result(open_page, site, mode, role, says):
    side = {"solo_side": "allied"} if mode == "solo" else {}
    token = site.new_game(mode=mode, resolver="tabletop", **side)[role]
    site.put(token, strike_on(morning(), "TF16", {"D3A": 18}))
    page = open_page(f"/?seat={token}{ENTERPRISE}")
    expect(page.locator("#deck-view")).to_contain_text(says)


@pytest.mark.parametrize("change,shows", [({}, True), ({"ready_at": None}, False), ({"clearing": True}, False),
                                          ({"standing_down": True, "clearing": True}, False), ({"night": True}, False)])
def test_clear_for_takeoff_only_when_the_strike_can_go(open_page, site, seat, change, shows):
    s = morning()
    if change.pop("night", False):
        s.time = datetime(1942, 8, 24, 22, 0)
    p = park(s, "Enterprise", up={"SBD": 12}).deck.strike
    p.ready_at = p.armed_at = s.time
    for k, v in change.items():
        setattr(p, k, v)
    site.put(seat, s)
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    expect(page.locator(".flight-deck")).to_be_visible()
    expect(page.get_by_text("Clear for takeoff")).to_have_count(int(shows))


@pytest.mark.parametrize("font", ["system-ui", "Verdana, 'DejaVu Sans'"])
def test_no_bar_cuts_its_words(open_page, site, seat, font):
    s = morning()
    park(s, "Enterprise", landed={"SBD": 12})
    site.put(seat, s)
    page = open_page(f"/?seat={seat}{ENTERPRISE}", width=1000)
    page.add_style_tag(content=f":root {{ font-family: {font} !important; }}")  # some systems have a wide font
    add_strike(page, F4F=8, SBD=4)
    page.get_by_label("Fighters to keep up").fill("6")
    page.get_by_role("button", name="Set the patrol of Enterprise").click()
    seen = set()
    for _ in range(20):
        next_phase(page)
        for text, cut in page.locator(".bar").evaluate_all("els => els.map(e => [e.textContent, e.scrollWidth > e.clientWidth])"):
            assert not cut, text
            seen.add(text)
    assert {"Up", "Launch", "Land"} <= seen, seen


def test_the_empty_order_list_does_not_name_the_map(open_page, seat):
    page = open_page(f"/?seat={seat}{ENTERPRISE}")
    expect(orders(page)).to_contain_text("No new orders.")
    expect(orders(page)).not_to_contain_text("on the map")
