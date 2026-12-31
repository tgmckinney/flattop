"""Open play: setup on the new game page and on two links, the targets on the map, and the report."""

import json
import sqlite3
import urllib.request

import pytest
from pages import fits_width
from playwright.sync_api import expect

from flattop.model import GameState, Side
from flattop.openplay import load_phase

OPEN = "Open play: August 1942"
AUGUST = load_phase("august_1942")
POINTS = AUGUST.points[Side.JAPAN][Side.ALLIED]


@pytest.fixture
def two(site):
    def start(mode="two_player", attacker="japan"):
        return site.new_game(mode=mode, open={"attacker": attacker})
    return start


def ready(site, token, **choice):
    r = urllib.request.Request(f"{site.url}/api/seats/{token}/setup", json.dumps(choice).encode(), {"content-type": "application/json"})
    urllib.request.urlopen(r).close()


def panel(page):
    return page.locator("#panel")


def state(site, token) -> GameState:
    with sqlite3.connect(site.db) as c:
        row = c.execute("SELECT state_json FROM games WHERE id = (SELECT game_id FROM seats WHERE token = ?)", (token,)).fetchone()
    return GameState.model_validate_json(row[0])


def test_solo_attacker_sets_up_and_plays(open_page, site):
    page = open_page("/")
    page.locator("select[name=scenario]").select_option(label=OPEN)
    page.get_by_label("Your side").select_option("japan")
    expect(page.get_by_label("Attacker")).to_have_value("japan")
    page.get_by_role("button", name="Create game").click()
    expect(page.locator("#toast")).to_contain_text("objective")
    page.get_by_label("Milne Bay").check()
    page.get_by_label("Battleships Hiei").check()
    page.get_by_role("button", name="Create game").click()
    page.locator("#seat-links a").first.click()
    expect(panel(page)).to_contain_text("Your objective: Milne Bay")
    expect(panel(page)).to_contain_text("Battleship group")
    expect(page.locator(".mk.target")).to_have_count(3)
    expect(page.locator(".mk.target.own")).to_have_text("Objective: Milne Bay")
    expect(page.locator("section").filter(has=page.get_by_role("heading", name="Possible targets"))).to_contain_text("Milne Bay1 point a load")


def test_solo_defender_sees_three_targets_and_no_objective(open_page):
    page = open_page("/")
    page.locator("select[name=scenario]").select_option(label=OPEN)
    expect(page.get_by_text("Your objective")).to_have_count(0)
    page.get_by_role("button", name="Create game").click()
    page.locator("#seat-links a").first.click()
    expect(panel(page)).to_contain_text("Japan will land at one of these places.")
    expect(page.locator(".mk.target")).to_have_text(["Target: Guadalcanal", "Target: Milne Bay", "Target: Port Moresby"])
    expect(page.locator(".mk.target.own")).to_have_count(0)


def test_two_players_set_up_on_two_links(open_page, two):
    seats = two()
    a, j = open_page(f"/?seat={seats['allied']}"), open_page(f"/?seat={seats['japan']}")
    expect(panel(a)).to_contain_text("You defend. The enemy will land at Guadalcanal, Milne Bay or Port Moresby.")
    expect(panel(a)).to_contain_text("Points for each load that lands: Guadalcanal 9, Milne Bay 1, Port Moresby 8.")
    expect(panel(a)).to_contain_text("Saratoga")
    expect(a.locator(".mk.target")).to_have_count(3)
    a.get_by_role("button", name="Ready").click()
    expect(panel(a)).to_contain_text("Waiting for Japan to set up.")
    expect(panel(j)).to_contain_text("The Allies are ready.")
    expect(j.get_by_role("button", name="Ready")).to_be_disabled()
    j.get_by_label("Port Moresby").check()
    j.get_by_role("button", name="Ready").click()
    for page in (a, j):
        expect(page.locator("#status")).to_contain_text("phase 1")
        expect(page.get_by_role("button", name="Next phase")).to_be_enabled()
    expect(panel(j)).to_contain_text("Your objective: Port Moresby")
    expect(panel(a)).not_to_contain_text("Your objective")


def test_choices_stay_while_the_page_waits_for_news(open_page, two, site):
    seats = two()
    page = open_page(f"/?seat={seats['allied']}")
    page.get_by_label("6 more PBY").check()
    ready(site, seats["japan"], objective="milne_bay")
    expect(panel(page)).to_contain_text("Japan is ready.")
    expect(page.get_by_label("6 more PBY")).to_be_checked()


def test_points_limit_what_can_be_bought(open_page, two):
    page = open_page(f"/?seat={two()['allied']}")
    price = {e.key: e.points for e in AUGUST.extras[Side.ALLIED]}
    boxes = page.locator(".extras input")
    expect(boxes).to_have_count(6)
    expect(panel(page)).to_contain_text(f"Points left: {POINTS}")
    page.get_by_label("Wasp group").check()
    left = POINTS - price["wasp"]
    expect(panel(page)).to_contain_text(f"Points left: {left}")
    for k, p in price.items():
        if k != "wasp":
            box = page.locator(f".extras input[value={k}]")
            (expect(box).to_be_disabled if p > left else expect(box).to_be_enabled)()
    page.get_by_label("Wasp group").uncheck()
    expect(page.locator(".extras input:disabled")).to_have_count(sum(p > POINTS for p in price.values()))


@pytest.mark.parametrize("path", ["/", "seat"])
def test_choices_work_from_the_keyboard(open_page, two, path):
    page = open_page(path if path == "/" else f"/?seat={two()['allied']}")
    if path == "/":
        page.locator("select[name=scenario]").select_option(label=OPEN)
    page.locator(".extras input[value=pby]").focus()
    page.keyboard.press("Space")
    expect(page.locator(".extras")).to_contain_text(f"Points left: {POINTS - 2}")
    expect(page.locator(".extras input[value=pby]")).to_be_focused()
    page.keyboard.press("Space")
    expect(page.locator(".extras")).to_contain_text(f"Points left: {POINTS}")


def test_a_reload_after_ready_keeps_the_choice(open_page, two):
    page = open_page(f"/?seat={two()['japan']}")
    page.get_by_label("Milne Bay").check()
    page.get_by_label("7 E13A").check()
    page.get_by_role("button", name="Ready").click()
    expect(panel(page)).to_contain_text("You are ready")
    page.reload()
    expect(panel(page)).to_contain_text("Your objective: Milne Bay")
    expect(panel(page)).to_contain_text("7 E13A at Shortland")
    expect(page.get_by_role("button", name="Ready")).to_have_count(0)


def test_the_umpire_watches_the_setup(open_page, two, site):
    seats = two(mode="umpire")
    page = open_page(f"/?seat={seats['umpire']}")
    expect(page.get_by_text("Not ready")).to_have_count(2)
    expect(page.locator(".mk.target")).to_have_count(3)
    ready(site, seats["japan"], objective="milne_bay", extras=["g4m"])
    expect(panel(page)).to_contain_text("Objective: Milne Bay")
    expect(panel(page)).to_contain_text("19 more G4M")
    ready(site, seats["allied"])
    expect(page.get_by_role("button", name="Advance one phase now")).to_be_visible()
    expect(panel(page)).to_contain_text("The objective: Milne Bay")


def test_the_forces_page_waits_for_setup(open_page, two, site):
    seats = two()
    page = open_page(f"/forces.html?seat={seats['allied']}")
    expect(page.locator("#view")).to_contain_text("The game waits for setup.")
    page.get_by_role("link", name="Go to the setup").click()
    expect(page.get_by_role("button", name="Ready")).to_be_visible()


def test_choosing_eastern_solomons_again_restores_the_form(open_page, site):
    page = open_page("/")
    scenario = page.locator("select[name=scenario]")
    page.get_by_label("Keep score and name a winner").check()
    head = page.get_by_label("Allied head start (points)")
    scenario.select_option(label=OPEN)
    for gone in (page.get_by_label("Weather"), page.get_by_label("Keep score and name a winner"), head):
        expect(gone).to_be_hidden()
    page.get_by_label("Mode").select_option("two_player")
    expect(page.get_by_text("Each player chooses on their own link.")).to_be_visible()
    expect(page.get_by_label("Your side")).to_be_hidden()
    page.get_by_label("Mode").select_option("solo")
    scenario.select_option(label="Eastern Solomons")
    expect(page.get_by_label("Attacker")).to_be_hidden()
    expect(page.get_by_label("Weather")).to_be_visible()
    expect(head).to_have_value("60")
    page.get_by_role("button", name="Create game").click()
    page.locator("#seat-links a").first.click()
    expect(panel(page)).to_contain_text("Head start: Allies 60")
    expect(page.locator(".mk.target")).to_have_count(0)
    expect(page.get_by_text("Possible targets")).to_have_count(0)


def test_the_report_names_the_target(open_page, site):
    seat = site.new_game(open={"attacker": "japan", "choice": {"extras": ["pby"]}})["allied"]
    s = state(site, seat)
    s.time = s.end
    site.put(seat, s)
    page = open_page(f"/forces.html?seat={seat}#report")
    expect(page.get_by_role("heading", name=f"Target: {s.open.objective}")).to_be_visible()
    expect(page.locator(".open-play")).to_contain_text("Allied bought: 6 more PBY at Ndeni.")
    expect(page.locator(".open-play")).to_contain_text("Japan bought: ")


def test_the_setup_fits_a_phone(open_page, two):
    page = open_page(f"/?seat={two()['japan']}", width=390, height=800)
    expect(page.get_by_role("button", name="Ready")).to_be_visible()
    assert fits_width(page)


def test_extras_that_a_new_attacker_makes_too_expensive_are_dropped(open_page):
    page = open_page("/")
    page.locator("select[name=scenario]").select_option(label=OPEN)
    page.get_by_label("Your side").select_option("allied")
    page.get_by_label("Attacker").select_option("allied")
    for name in ("Wasp group", "Destroyers Aaron Ward", "19 more F4F"):
        page.get_by_label(name).check()
    expect(page.get_by_text("Points left: 0")).to_be_visible()
    page.get_by_label("Attacker").select_option("japan")
    expect(page.get_by_text(f"Points left: {POINTS}")).to_be_visible()
    page.get_by_role("button", name="Create game").click()
    expect(page.locator("#seat-links a").first).to_be_visible()


MAY = "Open play: May 1942 (Coral Sea)"


def test_may_has_no_attacker_choice(open_page, site):
    page = open_page("/")
    scenario, attacker = page.locator("select[name=scenario]"), page.get_by_label("Attacker")
    scenario.select_option(label=OPEN)
    expect(page.locator("#one-attacker")).to_be_hidden()
    attacker.select_option("allied")
    expect(page.get_by_label("Wasp group")).to_be_visible()
    scenario.select_option(label=MAY)
    expect(attacker).to_be_hidden()
    expect(page.locator("#one-attacker")).to_have_text("Japan attacks. The Allies defend.")
    expect(page.get_by_label("12 B-25 at Port Moresby")).to_be_visible()
    expect(page.get_by_text("Your objective")).to_have_count(0)
    page.get_by_role("button", name="Create game").click()
    href = page.locator("#seat-links a").first.get_attribute("href")
    assert state(site, href.split("seat=")[1]).open.attacker is Side.JAPAN
    scenario.select_option(label=OPEN)
    expect(attacker).to_be_visible()
    expect(attacker.locator("option")).to_have_text(["Japan", "Allied"])


def test_the_allies_in_may_see_three_targets(open_page):
    page = open_page("/")
    page.locator("select[name=scenario]").select_option(label=MAY)
    page.get_by_label("12 B-25 at Port Moresby").check()
    page.get_by_role("button", name="Create game").click()
    page.locator("#seat-links a").first.click()
    expect(panel(page)).to_contain_text("Japan will land at one of these places.")
    expect(page.locator(".mk.target")).to_have_text(["Target: Tulagi", "Target: Milne Bay", "Target: Port Moresby"])
    expect(page.locator(".mk.target.own")).to_have_count(0)
    expect(panel(page)).not_to_contain_text("objective")


def test_two_players_set_up_may_on_their_own_links(open_page, site):
    seats = site.new_game(mode="two_player", open={"phase": "may_1942", "attacker": "japan"})
    a, j = open_page(f"/?seat={seats['allied']}"), open_page(f"/?seat={seats['japan']}")
    expect(panel(a)).to_contain_text("You defend. The enemy will land at Tulagi, Milne Bay or Port Moresby.")
    expect(panel(a)).to_contain_text("Lexington")
    a.get_by_role("button", name="Ready").click()
    j.get_by_label("Tulagi").check()
    j.get_by_label("Light cruisers Tenryu").check()
    j.get_by_role("button", name="Ready").click()
    for page in (a, j):
        expect(page.locator("#status")).to_contain_text("phase 1")
    expect(panel(j)).to_contain_text("Your objective: Tulagi")
    expect(panel(a)).not_to_contain_text("Your objective")


OCTOBER = "Open play: October 1942 (Santa Cruz)"


def test_october_lets_either_side_attack(open_page, site):
    """Guadalcanal and Ndeni are targets for both sides: a choice made as one attacker is not kept for the other."""
    page = open_page("/")
    page.locator("select[name=scenario]").select_option(label=OCTOBER)
    attacker, side = page.get_by_label("Attacker"), page.get_by_label("Your side")
    expect(attacker.locator("option")).to_have_text(["Japan", "Allied"])
    side.select_option("japan")
    attacker.select_option("japan")
    goals = page.locator("fieldset.objective")
    for name in ("Guadalcanal", "Ndeni", "Milne Bay"):
        expect(goals.get_by_label(name)).to_be_visible()
    goals.get_by_label("Ndeni").check()
    page.get_by_label("Battleships Kongo and Haruna").check()
    side.select_option("allied")
    attacker.select_option("allied")
    expect(goals.get_by_label("Shortland")).to_be_visible()
    expect(page.get_by_label("Task Force 64")).to_be_visible()
    expect(page.get_by_label("Battleships Kongo and Haruna")).to_have_count(0)
    expect(goals.locator("input:checked")).to_have_count(0)
    goals.get_by_label("Guadalcanal").check()
    page.get_by_role("button", name="Create game").click()
    href = page.locator("#seat-links a").first.get_attribute("href")
    game = state(site, href.split("seat=")[1]).open
    assert game.attacker is Side.ALLIED and game.objective == "Guadalcanal"


def test_two_players_set_up_october_on_their_own_links(open_page, site):
    seats = site.new_game(mode="two_player", open={"phase": "october_1942", "attacker": "allied"})
    a, j = open_page(f"/?seat={seats['allied']}"), open_page(f"/?seat={seats['japan']}")
    expect(panel(j)).to_contain_text("You defend. The enemy will land at Guadalcanal, Ndeni or Shortland.")
    j.get_by_label("Battleships Kongo and Haruna").check()
    j.get_by_role("button", name="Ready").click()
    a.get_by_label("Guadalcanal").check()
    a.get_by_role("button", name="Ready").click()
    for page in (a, j):
        expect(page.locator("#status")).to_contain_text("phase 1")
    expect(panel(a)).to_contain_text("Your objective: Guadalcanal")
    expect(panel(j)).not_to_contain_text("Your objective")
    expect(j.locator(".mk.target.own")).to_have_count(0)


def test_create_waits_for_the_offer_of_the_new_attacker(open_page):
    """Before the offer arrives, the form still holds the choices for the other attacker."""
    page = open_page("/")
    page.locator("select[name=scenario]").select_option(label=OCTOBER)
    page.get_by_label("Your side").select_option("allied")
    page.get_by_label("Attacker").select_option("allied")
    goals, create = page.locator("fieldset.objective"), page.get_by_role("button", name="Create game")
    goals.get_by_label("Shortland").wait_for()
    held = []
    page.route("**/api/open-play/october_1942/japan/*", lambda r: held.append(r))
    expect(create).to_be_enabled()
    page.get_by_label("Attacker").select_option("japan")
    expect(create).to_be_disabled()
    page.wait_for_timeout(50)
    held.pop().continue_()
    expect(create).to_be_enabled()
    page.route("**/api/open-play/october_1942/allied/*", lambda r: r.fulfill(status=500, body="{}"))
    page.get_by_label("Attacker").select_option("allied")
    expect(create).to_be_disabled()
    page.locator("select[name=scenario]").select_option(index=0)
    expect(create).to_be_enabled()
