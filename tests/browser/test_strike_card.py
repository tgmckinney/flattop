"""The strike card: from an enemy contact to a strike that is home."""

import json
import re
from datetime import datetime, timedelta

import pytest
from pages import (
    aim_on_map,
    card,
    fill_strike,
    fits_width,
    morning,
    next_phase,
    open_force,
    open_strike,
    orders,
    select_tf16,
    settled,
    type_in,
)
from playwright.sync_api import Page, expect
from test_deck import report

from flattop.engine import step
from flattop.geo import Pos, destination, distance_nm
from flattop.model import Front, GameState, Side, WindShift
from flattop.orders import Orders, StrikeOrder
from flattop.resolve import AutoResolver
from flattop.strikeplan import CardQuery, answer

US, JP, AUTO = Side.ALLIED, Side.JAPAN, AutoResolver()


@pytest.fixture
def start(open_page, site):
    def start_(s: GameState | None = None, side: str = "allied", mode: str = "solo", role: str | None = None, **size) -> Page:
        seats = site.new_game(mode=mode, solo_side=side)
        site.put(next(iter(seats.values())), s or morning())
        page = open_page(f"/?seat={seats[role or side]}", **size)
        page.wait_for_function("map?.getSource('strike') && S.d && S.markers.length")
        return page

    return start_


def ready(page: Page) -> None:
    card(page).get_by_role("button", name=re.compile("^(Ready|Launch|Update) strike$")).click()


def sent(page: Page) -> dict:
    with page.expect_request("**/orders") as r:
        page.get_by_role("button", name=re.compile("^Next phase")).click()
    return json.loads(r.value.post_data)["orders"]


def strike(s: GameState, minutes: int, n: int = 24, when: str = "launch", **parts) -> GameState:
    o = StrikeOrder(source_id="TF16", contact_id="A-C9", when=when, parts=parts or {"Enterprise": {"SBD": n}})
    return step(s, {US: Orders(strikes=[o])}, minutes=minutes, resolver=AUTO).state


def japan() -> GameState:
    """10:00. Kido Butai has a contact on TF 16."""
    s = morning()
    s.contacts = []
    report(s, "TF16", side=JP)
    return s


def ring(page: Page, kind: str) -> tuple[float, float, float] | None:
    """Middle and radius (nm) of a circle of the strike card on the map."""
    c = page.evaluate("(k) => map.getSource('strike').serialize().data.features.find((f) => f.properties.kind === k)?.geometry.coordinates[0]", kind)
    if not c:
        return None
    north, south = Pos(lon=c[0][0], lat=c[0][1]), Pos(lon=c[36][0], lat=c[36][1])
    return (north.lat + south.lat) / 2, north.lon, distance_nm(north, south) / 2


# --- a new strike ----------------------------------------------------------------------------------


def test_from_contact_to_order(start):
    page = start()
    page.locator(".mk.contact").click()
    settled(page)
    c = card(page)
    expect(c.get_by_role("heading", name="A-C9")).to_be_visible()
    expect(c.locator(".who[aria-checked=true]")).to_contain_text("Enterprise")
    expect(c.get_by_label("Enterprise, SBD")).to_have_value("36")
    expect(c.get_by_label("Enterprise, F4F")).to_have_value("0")
    fill_strike(page, "Enterprise", SBD=18, TBF=9)
    ready(page)
    expect(orders(page).locator("li")).to_have_count(1)
    expect(c.get_by_text("Not sent yet")).to_be_visible()
    [o] = sent(page)["strikes"]
    assert (o["contact_id"], o["parts"], o["when"], o["aim"]) == ("A-C9", {"Enterprise": {"SBD": 18, "TBF": 9}}, "launch", None)


def test_the_times_are_the_times_of_the_game(start):
    s = morning()
    s.usual_wind, s.wind = 135, [WindShift(at=s.time, from_deg=135)]
    page = start(s)
    open_strike(page)
    fill_strike(page, "Enterprise", SBD=24)
    text = card(page).locator(".times").inner_text()
    away, over = re.search(r"Away (\d\d:\d\d)\. Over the target (\d\d:\d\d)\.", text).groups()
    log = strike(s, 240).log
    assert next(e.time for e in log if e.kind == "strike_launched").strftime("%H:%M") == away
    assert next(e.time for e in log if e.kind in ("attack", "strike_missed")).strftime("%H:%M") == over
    assert card(page).locator(".leg").evaluate_all("(e) => e.map((x) => x.dataset.kind)") == ["arm", "up", "turn", "launch", "fly"]


@pytest.mark.parametrize("layout", ["situation", "sections", "tabs"])
def test_ways_to_open(start, layout):
    page = start()
    page.get_by_label("Layout").select_option(layout)
    if layout == "tabs":
        page.get_by_role("tab", name=re.compile("^Enemy")).click()
    open_strike(page)
    page.get_by_role("button", name="Close", exact=True).click()
    expect(card(page)).to_have_count(0)
    if layout == "tabs":
        page.get_by_role("tab", name=re.compile("^Forces")).click()
    select_tf16(page)
    page.get_by_role("button", name="Ready a strike").click()
    settled(page)
    expect(card(page).locator(".who[aria-checked=true]")).to_contain_text("Enterprise")


def test_from_the_deck_view(start):
    page = start()
    open_force(page, "TF 11")
    page.locator(".open-deck").click()
    page.get_by_role("button", name="Ready a strike").click()
    settled(page)
    expect(card(page).locator(".who[aria-checked=true]")).to_contain_text("Saratoga")
    expect(page.locator("#map")).to_be_visible()


def test_one_card_at_a_time(start):
    page = start()
    select_tf16(page)
    open_strike(page)
    expect(page.locator(".deck-panel")).to_have_count(0)
    open_force(page, "TF 11")
    expect(card(page)).to_have_count(0)
    open_strike(page)
    page.keyboard.press("Escape")
    expect(page.locator("#card")).to_be_hidden()
    assert page.evaluate("document.activeElement.textContent") == "Target A-C9"


def test_two_carriers_of_one_force(start):
    page = start(japan(), side="japan")
    page.locator(".mk.contact").click()
    settled(page)
    c = card(page)
    first = c.locator(".who[aria-checked=true]")
    expect(first).to_have_count(1)
    for name in ("Shokaku", "Zuikaku"):
        row = c.locator(".who", has_text=name)
        if row.get_attribute("aria-checked") != "true":
            row.click()
            settled(page)
    expect(first).to_have_count(2)
    fill_strike(page, "Shokaku", D3A=12)
    fill_strike(page, "Zuikaku", D3A=6)
    ready(page)
    [o] = sent(page)["strikes"]
    assert o["parts"] == {"Shokaku": {"D3A": 12}, "Zuikaku": {"D3A": 6}}


def test_a_pick_in_another_force_replaces_the_first(start):
    page = start()
    open_strike(page, by="Enterprise")
    card(page).locator(".who", has_text="Saratoga").click()
    settled(page)
    expect(card(page).locator(".who[aria-checked=true]")).to_have_count(1)
    expect(card(page).get_by_label("Saratoga, SBD")).to_be_visible()
    expect(card(page).get_by_label("Enterprise, SBD")).to_have_count(0)


def test_who_cannot_launch_says_why(start):
    s = morning()
    ship = s.tf("TF11").carriers[0]
    ship.damage = ship.ratings.deck_out_at
    page = start(s)
    open_strike(page)
    row = card(page).locator(".who", has_text="Saratoga")
    expect(row).to_be_disabled()
    expect(row).to_contain_text("Her flight deck is closed.")


def test_an_airfield_launches_at_once(start):
    s = morning()
    field = next(b for b in s.airbases if b.side is US and b.air.get("B17"))
    page = start(s)
    open_strike(page, by=field.name)
    expect(card(page).get_by_role("group", name="When ready")).to_have_count(0)
    expect(card(page).get_by_role("button", name="Launch strike")).to_be_enabled()
    ready(page)
    [o] = sent(page)["strikes"]
    assert o["source_id"] == field.id and o["aircraft"] == {"B17": field.air["B17"]}


@pytest.mark.parametrize("by", ["Enterprise", "Espiritu Santo"])
def test_a_point(start, by):
    s = morning()
    page = start(s)
    open_strike(page, by=by)
    card(page).get_by_label("Target", exact=True).select_option("point")
    expect(page.get_by_text("Click the map…")).to_be_visible()
    at = destination(s.tf("TF16").pos, 40, 90)
    aim_on_map(page, at)
    settled(page)
    expect(card(page).get_by_text("attacks the nearest enemy group")).to_be_visible()
    assert ring(page, "may") is None and ring(page, "see")[2] == pytest.approx(30, abs=.3)
    ready(page)
    [o] = sent(page)["strikes"]
    assert distance_nm(Pos(**o["aim"]), at) < 3 and o["contact_id"] is None


def test_a_point_that_is_too_far_is_refused(start):
    s = morning()
    page = start(s)
    open_strike(page)
    card(page).get_by_label("Target", exact=True).select_option("point")
    aim_on_map(page, destination(s.tf("TF16").pos, 320, 420))
    settled(page)
    expect(card(page).get_by_role("alert")).to_contain_text("strike radius 200 nm")
    expect(card(page).get_by_role("button", name="Ready strike")).to_be_disabled()


def test_the_map_shows_the_aim(start):
    s = morning()
    page = start(s)
    assert ring(page, "see") is None
    open_strike(page, by="Enterprise")
    fill_strike(page, "Enterprise", SBD=12)
    p = answer(s, US, CardQuery(order=StrikeOrder(source_id="TF16", contact_id="A-C9", parts={"Enterprise": {"SBD": 12}}))).plan
    for kind, nm in (("see", p.find_nm), ("may", p.uncertainty_nm)):
        lat, lon, r = ring(page, kind)
        assert r == pytest.approx(nm, abs=.3) and distance_nm(Pos(lat=lat, lon=lon), p.aim) < 1
    expect(page.locator(".aim-label")).to_have_text(["The strike looks here (30 nm)", "Where they may be by then"])
    page.get_by_role("button", name="Close", exact=True).click()
    assert ring(page, "see") is None and page.locator(".aim-label").count() == 0


@pytest.mark.parametrize("error,words", [(1, "Good chance to find them"), (20, "Fair chance to find them"), (70, "Poor chance to find them")])
def test_the_words_for_the_report(start, error, words):
    s = morning()
    s.contacts[0].error_nm = error
    page = start(s)
    open_strike(page, by="Enterprise")
    fill_strike(page, "Enterprise", SBD=12)
    expect(card(page).get_by_text(words)).to_be_visible()


def test_clouds_near_the_target(start):
    s = morning()
    s.contacts[0].reported_speed_kn = 0
    s.weather = [Front(id="WX", name="w", pos=destination(s.contacts[0].reported_pos, 90, 60), at=s.time, radius_nm=40, acquire_nm=10)]
    page = start(s)
    open_strike(page)
    expect(card(page).get_by_text("Under the clouds the strike sees only 10 nm.")).to_be_visible()


def test_out_of_reach_waits_below_but_comes_up_for_a_hold(start):
    s = morning()
    s.contacts[0].reported_pos = destination(s.tf("TF16").pos, 0, 330)
    s.contacts[0].reported_speed_kn = 0
    page = start(s)
    open_strike(page, by="Enterprise")
    expect(card(page).get_by_text("The strike waits below until the target comes in reach.")).to_be_visible()
    expect(card(page).get_by_role("button", name="Ready strike")).to_be_enabled()
    card(page).get_by_role("button", name="Hold on deck").click()
    settled(page)
    expect(card(page).get_by_text("The strike comes up anyway.")).to_be_visible()


def test_holds_say_what_they_cost(start):
    page = start()
    open_strike(page, by="Enterprise")
    fill_strike(page, "Enterprise", SBD=24)
    card(page).get_by_role("button", name="Hold below").click()
    settled(page)
    expect(card(page).locator(".times")).to_contain_text("Armed 10:30, then it waits below.")
    expect(card(page).locator(".times")).to_contain_text("40 min")
    card(page).get_by_role("button", name="Hold on deck").click()
    settled(page)
    expect(card(page).locator(".times")).to_contain_text("Ready on deck 10:50, then it waits.")
    expect(card(page).locator(".times")).to_contain_text("Until then nothing can land.")


def test_not_current_until_the_answer_comes(start):
    page = start()
    open_strike(page, by="Enterprise")
    held = []
    page.route("**/preview", lambda r: held.append(r))
    type_in(page, "Enterprise, SBD", 12)
    page.wait_for_function("Strike.stale")
    expect(card(page).get_by_text("Not current")).to_be_visible()
    page.wait_for_timeout(400)
    type_in(page, "Enterprise, SBD", 24)
    page.wait_for_timeout(400)
    expect(card(page).get_by_role("button", name="Ready strike")).to_be_enabled()
    for r in reversed(held[:]):  # the newest first, then the old ones
        r.continue_()
    page.unroute("**/preview")
    settled(page)
    page.wait_for_timeout(300)
    expect(card(page).locator(".times")).to_contain_text("Away 11:10.")


def test_an_error_shows_at_its_place(start):
    page = start()
    open_strike(page, by="Enterprise")
    type_in(page, "Enterprise, SBD", 30)
    type_in(page, "Enterprise, TBF", 15)
    settled(page)
    expect(card(page).get_by_role("alert")).to_contain_text("36 fit on deck")
    expect(page.locator("#dock .deck-warn")).to_have_count(0)
    fill_strike(page, "Enterprise", SBD=12)
    page.evaluate("S.draft.cap = [{ unit_id: 'TF16', ship: 'Enterprise', fighters: 99 }]; render()")
    expect(page.locator("#dock")).to_contain_text(re.compile("99|fighters"))
    settled(page)
    expect(card(page).locator(".times")).to_contain_text("Away 10:50.")
    expect(card(page).get_by_role("alert")).to_have_count(0)


def test_change_and_remove_a_strike_that_is_not_sent(start):
    page = start()
    open_strike(page, by="Enterprise")
    fill_strike(page, "Enterprise", SBD=12)
    ready(page)
    fill_strike(page, "Enterprise", SBD=18)
    card(page).get_by_role("button", name="Update strike").click()
    assert page.evaluate("S.draft.strikes.map((o) => o.parts)") == [{"Enterprise": {"SBD": 18}}]
    page.get_by_role("button", name="Close", exact=True).click()
    page.locator(".event", has_text="strike armed").click()  # from Coming up
    settled(page)
    expect(card(page).get_by_label("Enterprise, SBD")).to_have_value("18")
    card(page).get_by_role("button", name="Remove").click()
    assert page.evaluate("S.draft.strikes.length") == 0
    expect(card(page)).to_have_count(0)


def test_the_form_stays_until_the_phase_ends(start):
    page = start()
    open_strike(page, by="Saratoga")
    fill_strike(page, "Saratoga", SBD=7)
    page.get_by_role("button", name="Close", exact=True).click()
    open_strike(page)
    expect(card(page).get_by_label("Saratoga, SBD")).to_have_value("7")
    page.get_by_role("button", name="Close", exact=True).click()
    next_phase(page)
    open_strike(page)
    expect(card(page).locator(".who[aria-checked=true]")).to_contain_text("Enterprise")


def test_an_order_keeps_what_was_typed_for_another_target(start):
    s = morning()
    report(s, "KB", off=30, id_="A-C10")
    page = start(s)
    open_strike(page, "A-C10", by="Saratoga")
    fill_strike(page, "Saratoga", SBD=9)
    open_strike(page, "A-C9", by="Enterprise")
    ready(page)
    open_strike(page, "A-C10")
    expect(card(page).get_by_label("Saratoga, SBD")).to_have_value("9")
    ready(page)
    assert page.evaluate("S.draft.strikes.map((o) => Object.keys(o.parts)[0])") == ["Enterprise", "Saratoga"]


def test_no_contact_starts_with_a_point(start):
    s = morning()
    s.contacts = []
    page = start(s)
    select_tf16(page)
    page.get_by_role("button", name="Ready a strike").click()
    expect(card(page).get_by_label("Target", exact=True)).to_have_value("point")
    expect(card(page).get_by_role("button", name="Pick the point")).to_be_visible()
    expect(card(page).get_by_role("button", name="Ready strike")).to_be_disabled()
    card(page).get_by_label("Target", exact=True).select_option("none")
    settled(page)
    expect(card(page).get_by_role("button", name="Launch", exact=True)).to_be_disabled()
    ready(page)
    [o] = sent(page)["strikes"]
    assert o["when"] == "below" and o["contact_id"] is None and o["aim"] is None


def test_the_umpire_gets_no_card(start):
    page = start(mode="umpire", role="umpire")
    page.locator(".mk.contact").first.click()
    expect(page.locator("#card")).to_be_hidden()


def test_the_phone(start):
    page = start(width=390, height=844)
    open_strike(page, by="Enterprise")
    assert fits_width(page)
    m, c = page.locator("#map").bounding_box(), card(page).bounding_box()
    assert c["y"] >= m["y"] + m["height"] - 1 and c["width"] > 370


# --- after the order -------------------------------------------------------------------------------


def test_the_card_follows_the_strike(start):
    s = strike(morning(), 40)
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    settled(page)
    c = card(page)
    expect(c.get_by_role("heading", name="Strike A-K1 from Enterprise")).to_be_visible()
    expect(c.locator(".leg.done")).to_have_count(1)
    page.get_by_role("button", name="Close", exact=True).click()
    open_strike(page)
    c.locator(".who", has_text="Enterprise").click()
    settled(page)
    expect(c.get_by_role("heading", name="Strike A-K1 from Enterprise")).to_be_visible()


def test_an_order_becomes_the_card_of_its_strike(start):
    page = start()
    open_strike(page, by="Enterprise")
    fill_strike(page, "Enterprise", SBD=12)
    ready(page)
    next_phase(page)
    expect(card(page).get_by_role("heading", name=re.compile("Strike A-K1"))).to_be_visible()
    expect(card(page).get_by_text("cannot change its target now")).to_be_visible()


@pytest.mark.parametrize("held,button,when", [("deck", "Launch", "launch"), ("launch", "Hold on deck", "deck"), ("deck", "Hold below", "below")])
def test_the_launch_control_after_the_order(start, held, button, when):
    page = start(strike(morning(), 40, 36, held))
    page.locator(".event", has_text="A-K1").first.click()
    card(page).get_by_role("button", name=button, exact=True).click()
    settled(page)
    expect(card(page).get_by_role("button", name=button, exact=True)).to_have_attribute("aria-pressed", "true")
    [o] = sent(page)["decks"]
    assert (o["action"], o["when"], o["ship"], o.get("contact_id")) == ("retarget", when, "Enterprise", None)
    if when == "below":
        page.wait_for_function("S.d.time.slice(11, 16) === '11:40'")
        assert page.evaluate("sum(S.d.tfs.find((t) => t.id === 'TF16').ships.find((s) => s.name === 'Enterprise').deck.strike.up)") == 0


def test_launch_now(start):
    s = strike(morning(), 40, 24, "deck")
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    card(page).get_by_role("button", name="Launch 12 now").click()
    [o] = sent(page)["decks"]
    assert o["action"] == "launch_now"


def test_no_launch_now_without_a_target_or_planes_on_deck(start):
    s = strike(morning(), 30, 24, "deck")
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    settled(page)
    expect(card(page).get_by_role("button", name=re.compile("Launch .* now"))).to_have_count(0)
    s = strike(morning(), 60, 24, "deck")
    p = s.tf("TF16").carriers[0].deck.strike
    p.contact_id = None
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    settled(page)
    expect(card(page).get_by_role("button", name=re.compile("Launch .* now"))).to_have_count(0)


def test_change_the_target_and_hold_below_in_one_phase(start):
    s = strike(morning(), 60, 24, "deck")
    second = report(s, "KB", id_="A-C10")
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    card(page).get_by_label("Target", exact=True).select_option(second)
    card(page).get_by_role("button", name="Hold below").click()
    [o] = sent(page)["decks"]
    assert (o["contact_id"], o["when"]) == (second, "below")


def test_aim_at_a_point_after_the_order(start):
    s = strike(morning(), 40)
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    card(page).get_by_label("Target", exact=True).select_option("point")
    at = destination(s.tf("TF16").pos, 40, 90)
    aim_on_map(page, at)
    settled(page)
    lat, lon, _ = ring(page, "see")
    assert distance_nm(Pos(lat=lat, lon=lon), at) < 3
    [o] = sent(page)["decks"]
    assert o["aim"] and o["contact_id"] is None


def two_ships(minutes: int, when: str) -> GameState:
    o = StrikeOrder(source_id="KB", contact_id=japan().contacts[0].id, when=when, parts={"Shokaku": {"D3A": 12}, "Zuikaku": {"D3A": 12}})
    return step(japan(), {JP: Orders(strikes=[o])}, minutes=minutes, resolver=AUTO).state


def test_two_carriers_one_strike(start):
    page = start(two_ships(50, "deck"), side="japan")
    page.locator(".event", has_text="J-K1").first.click()
    expect(card(page).get_by_role("heading", name="Strike J-K1 from Shokaku and Zuikaku")).to_be_visible()
    card(page).get_by_role("button", name="Hold below").click()
    settled(page)
    page.wait_for_function("['Shokaku', 'Zuikaku'].every((n) => Decks.of(n).deck.strike.when === 'below')")
    card(page).get_by_role("button", name="Stand down").click()
    assert sorted((o["ship"], o["action"]) for o in sent(page)["decks"]) == [("Shokaku", "stand_down"), ("Zuikaku", "stand_down")]


def test_the_deck_view_and_the_card_agree(start):
    page = start(two_ships(50, "deck"), side="japan")
    open_force(page, "Kido Butai")
    page.locator(".deck-panel[data-ship=Shokaku] .open-deck").click()
    view = page.locator("#deck-view")
    view.get_by_role("button", name="Hold below").click()
    expect(view.get_by_role("button", name="Hold below")).to_have_attribute("aria-pressed", "true")
    view.get_by_role("button", name="Open the strike card").click()
    settled(page)
    expect(card(page).get_by_role("button", name="Hold below")).to_have_attribute("aria-pressed", "true")
    card(page).get_by_role("button", name="Launch", exact=True).click()
    page.evaluate("location.hash = '#deck/KB/Zuikaku'")
    expect(view.get_by_role("button", name="Launch", exact=True)).to_have_attribute("aria-pressed", "true")
    view.get_by_role("button", name="Stand down Zuikaku").click()
    assert [(o["ship"], o["action"], o.get("when")) for o in sent(page)["decks"]] == [("Shokaku", "retarget", "launch"), ("Zuikaku", "stand_down", None)]


def test_a_carrier_that_stands_down_leaves_the_change_to_its_sister(start):
    page = start(two_ships(50, "deck"), side="japan")
    page.evaluate("giveStrikeOrder('J-K1', { when: 'below' })")
    first = page.evaluate("S.draft.decks[0].ship")
    other = {"Shokaku": "Zuikaku", "Zuikaku": "Shokaku"}[first]
    page.evaluate("location.hash = `#deck/KB/${S.draft.decks[0].ship}`")
    page.locator("#deck-view").get_by_role("button", name=f"Stand down {first}").click()
    assert {o["ship"]: (o["action"], o.get("when")) for o in sent(page)["decks"]} == {first: ("stand_down", None), other: ("retarget", "below")}


def test_launching_takes_no_orders(start):
    page = start(strike(morning(), 70, 36))
    page.locator(".event", has_text="A-K1").first.click()
    expect(card(page).get_by_text("The planes are taking off.")).to_be_visible()
    expect(card(page).get_by_role("group", name="When ready")).to_have_count(0)
    expect(card(page).get_by_role("button", name="Stand down")).to_have_count(0)


@pytest.mark.parametrize("off,words", [(20, "inside the circle"), (45, "outside the circle")])
def test_in_the_air(start, off, words):
    s = strike(morning(), 60, 12)
    m, c = s.strikes[0], s.contacts[0]
    c.reported_at, c.reported_speed_kn, c.reported_pos = s.time, 0, destination(m.aim, 90, off)
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    expect(card(page).get_by_text(f"Over the target at {m.arrive_at:%H:%M}")).to_be_visible()
    expect(card(page).get_by_text(re.compile(f"{off} nm from the target point.*{words}"))).to_be_visible()


def test_on_the_way_home(start):
    s = strike(morning(), 60, 12)
    m = s.strikes[0]
    m.phase, m.return_at = "inbound", s.time + timedelta(minutes=40)
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    expect(card(page).get_by_text(f"On the way home. Back at {m.return_at:%H:%M}.")).to_be_visible()
    assert ring(page, "see") is None


def test_the_card_closes_when_its_strike_is_gone(start, site):
    s = strike(morning(), 60, 12)
    m = s.strikes[0]
    m.phase, m.return_at = "inbound", s.time + timedelta(minutes=10)
    page = start(s)
    page.locator(".event", has_text="A-K1").first.click()
    settled(page)
    next_phase(page)
    expect(card(page)).to_have_count(0)


def test_the_card_when_the_contact_is_lost(start):
    s = morning()
    s.contacts[0].reported_at = s.time - timedelta(hours=11, minutes=50)
    page = start(s)
    open_strike(page)
    page.evaluate("S.body.view.contacts = []; render()")
    expect(card(page)).to_have_count(0)


def test_a_carrier_of_the_strike_is_hit(start):
    s = two_ships(50, "deck")
    ship = next(c for c in s.tf("KB").carriers if c.name == "Shokaku")
    ship.damage = ship.ratings.deck_out_at
    page = start(s, side="japan")
    page.locator(".event", has_text="J-K1").first.click()
    settled(page)
    card(page).get_by_role("button", name="Hold below").click()
    assert [(o["ship"], o["when"]) for o in sent(page)["decks"]] == [("Zuikaku", "below")]


def test_the_danger_shows(start):
    page = start(strike(morning(), 60, 24, "deck"))
    page.locator(".event", has_text="A-K1").first.click()
    expect(card(page).get_by_text("If she is hit now")).to_be_visible()
    expect(card(page).get_by_text("24 planes on deck")).to_be_visible()


def test_typing_survives_a_redraw(start):
    page = start()
    open_strike(page, by="Enterprise")
    page.get_by_label("Enterprise, SBD").click()
    page.keyboard.press("ControlOrMeta+A")
    page.evaluate("render()")
    page.keyboard.type("1")
    page.evaluate("render()")
    page.keyboard.type("2")
    settled(page)
    expect(page.get_by_label("Enterprise, SBD")).to_have_value("12")
    assert datetime.fromisoformat(page.evaluate("Strike.answer.plan.away_at")).strftime("%H:%M") == "10:50"


def test_the_order_button_shows_without_a_scroll(start):
    page = start(width=1280, height=720)
    c = open_strike(page, by="Enterprise")
    box, button = c.bounding_box(), c.get_by_role("button", name="Ready strike").bounding_box()
    assert button["y"] + button["height"] <= box["y"] + box["height"]
    assert c.locator(".body").evaluate("(e) => e.scrollHeight > e.clientHeight"), "the rest scrolls"


@pytest.mark.parametrize("planes", [1, 12, 36])
def test_no_step_cuts_its_word(start, planes):
    s = morning()
    s.usual_wind, s.wind = 135, [WindShift(at=s.time, from_deg=135)]
    page = start(s)
    open_strike(page, by="Enterprise")
    fill_strike(page, "Enterprise", SBD=planes)
    legs = card(page).locator(".leg").evaluate_all("(e) => e.map((x) => [x.textContent, x.scrollWidth > x.clientWidth])")
    assert "Fly" in [text for text, _ in legs] and not any(cut for _, cut in legs), legs


# --- found by the review -----------------------------------------------------------------------------


def second_contact(s: GameState) -> GameState:
    report(s, "KB", off=30, id_="A-C8")
    return s


def open_sent(page: Page, id_: str = "A-K1") -> None:
    page.locator(".event", has_text=id_).first.click()
    settled(page)


def pressed(page: Page) -> str:
    return card(page).get_by_role("group", name="When ready").locator("[aria-pressed=true]").inner_text()


def test_a_new_target_on_the_card_leaves_the_old_contact_free(start):
    page = start(second_contact(morning()))
    open_strike(page, "A-C9", by="Saratoga")
    card(page).get_by_label("Target", exact=True).select_option("A-C8")
    page.get_by_role("button", name="Close", exact=True).click()
    open_strike(page, "A-C9")
    expect(card(page).get_by_label("Target", exact=True)).to_have_value("A-C9")


def test_a_new_target_keeps_the_carrier_of_the_order(start):
    page = start(second_contact(morning()))
    open_strike(page, "A-C9", by="Saratoga")
    fill_strike(page, "Saratoga", SBD=10)
    card(page).get_by_label("Target", exact=True).select_option("A-C8")
    settled(page)
    ready(page)
    settled(page)
    expect(card(page).locator(".who[aria-checked=true]")).to_contain_text("Saratoga")
    ready(page)
    [o] = sent(page)["strikes"]
    assert (o["contact_id"], o["parts"]) == ("A-C8", {"Saratoga": {"SBD": 10}})


@pytest.mark.parametrize("first", ["target", "launch"])
def test_launch_now_goes_to_the_new_target(start, first):
    s = second_contact(strike(morning(), 60, 12, "deck"))
    page = start(s)
    open_sent(page)
    steps = {"target": lambda: card(page).get_by_label("Target", exact=True).select_option("A-C8"),
             "launch": lambda: card(page).get_by_role("button", name="Launch 12 now").click()}
    steps.pop(first)()
    next(iter(steps.values()))()
    got = sent(page)["decks"]
    r = step(s, {US: Orders.model_validate({"decks": got})}, minutes=30, resolver=AUTO)
    assert [m.contact_id for m in r.state.strikes] == ["A-C8"]


def test_a_refused_target_shows_on_the_card_of_a_sent_strike(start):
    s = strike(morning(), 40)
    page = start(s)
    open_sent(page)
    card(page).get_by_label("Target", exact=True).select_option("point")
    aim_on_map(page, destination(s.tf("TF16").pos, 320, 420))
    settled(page)
    expect(card(page).get_by_role("alert")).to_contain_text("strike radius 200 nm")
    expect(card(page).locator(".sub").first).to_contain_text("a point at")
    expect(card(page).get_by_text("Good chance")).to_have_count(0)


def test_another_wrong_order_does_not_hide_a_change_of_a_sent_strike(start):
    page = start(second_contact(strike(morning(), 40)))
    open_sent(page)
    page.evaluate("S.draft.cap = [{ unit_id: 'TF16', ship: 'Enterprise', fighters: 500 }]; render()")
    card(page).get_by_role("button", name="Hold on deck").click()
    card(page).get_by_label("Target", exact=True).select_option("A-C8")
    settled(page)
    assert pressed(page) == "Hold on deck"
    expect(card(page).get_by_label("Target", exact=True)).to_have_value("A-C8")
    expect(card(page).locator(".times")).to_contain_text("then it waits")
    expect(card(page).get_by_role("alert")).to_have_count(0)


def test_the_card_shows_the_orders_of_the_carrier_that_still_works(start):
    s = two_ships(40, "below")
    ship = next(c for c in s.tf("KB").carriers if c.name == "Shokaku")
    ship.damage = ship.ratings.deck_out_at
    s = step(s, {}, minutes=10, resolver=AUTO).state
    page = start(s, side="japan")
    open_sent(page, "J-K1")
    card(page).get_by_role("button", name="Hold on deck").click()
    settled(page)
    assert pressed(page) == "Hold on deck"


@pytest.mark.parametrize("button", ["Hold below", "Launch 12 now"])
def test_a_change_keeps_a_sister_standing_down(start, button):
    page = start(two_ships(50, "deck"), side="japan")
    page.evaluate("giveStrikeOrder('J-K1', { action: 'stand_down' }, 'Shokaku')")
    page.evaluate("Strike.openId('J-K1')")
    card(page).get_by_role("button", name=re.compile("Launch .* now" if "now" in button else button)).click()
    got = [(o["ship"], o["action"]) for o in sent(page)["decks"]]
    assert ("Shokaku", "stand_down") in got and len(got) == 2 and all(ship == "Zuikaku" for ship, a in got if a != "stand_down")


def test_the_keyboard_stays_in_the_list_of_carriers(start):
    page = start()
    open_strike(page, by="Enterprise")
    card(page).locator(".who", has_text="Saratoga").focus()
    page.keyboard.press("Space")
    settled(page)
    expect(card(page).locator(".who", has_text="Saratoga")).to_be_focused()


def test_the_row_of_another_drafted_strike_opens_it(start):
    page = start()
    for name in ("Enterprise", "Saratoga"):
        open_strike(page, by=name)
        fill_strike(page, name, SBD=12)
        ready(page)
    for name in ("Enterprise", "Saratoga"):  # from each card to the other
        settled(page)
        card(page).locator(".who", has_text=name).click()
        settled(page)
        expect(card(page).locator(".who[aria-checked=true]")).to_contain_text(name)


def test_the_order_list_uses_the_words_of_the_buttons(start):
    page = start(strike(morning(), 40))
    open_sent(page)
    card(page).get_by_role("button", name="Hold below").click()
    expect(orders(page)).to_contain_text("Enterprise: hold below")
