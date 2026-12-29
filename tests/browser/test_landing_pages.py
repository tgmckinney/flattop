"""A landing in the panel, and points in the report."""

import pytest
from pages import fits_width, next_phase
from playwright.sync_api import expect
from test_landing import at_beach, end_state, ship, sink

from flattop.model import Side


@pytest.fixture
def seat(site):
    def start(state, side="japan", **cfg):
        token = site.new_game(**{"mode": "solo", "solo_side": side, "phase_minutes": 60} | cfg)[side]
        site.put(token, state)
        return token
    return start


def landing(page):
    page.locator("#panel li.click", has_text="Reinforcement").first.click()
    return page.locator("#panel .landing")


def test_setup_can_keep_score(open_page, site):
    page = open_page("/")
    box = page.get_by_label("Keep score and name a winner")
    expect(box).not_to_be_checked()
    head = page.get_by_label("Allied head start (points)")
    expect(head).to_be_hidden()
    box.check()
    expect(head).to_have_value("60")
    head.fill("45")
    page.get_by_label("Japanese head start (points)").fill("5")
    page.get_by_role("button", name="Create game").click()
    page.locator("#seat-links a").first.click()
    expect(page.locator("#panel")).to_contain_text("Your forces")
    assert site.view(page.url.partition("=")[2])["head_start"] == {"allied": 45, "japan": 5}
    expect(page.locator("#panel")).to_contain_text("This game keeps score. Head start: Allies 45, Japan 5.")


def test_the_panel_follows_a_landing(open_page, seat):
    s = at_beach()
    s.keep_score = True
    page = open_page(f"/?seat={seat(s)}")
    info = landing(page)
    expect(info).to_contain_text("Stop within 5 nm of 9.3°S 160.0°E to unload.")
    next_phase(page)
    expect(info).to_contain_text("At anchor. All ashore about 25 Aug 1942 05:10")
    next_phase(page, 2)
    expect(info).to_contain_text("Unloading. All ashore about 25 Aug 1942 05:10")
    expect(info.locator(".loads i.on")).to_have_count(3)
    expect(info).to_contain_text("Boston Maru")
    expect(info).to_contain_text("1 of 8 ashore")
    expect(info).to_contain_text("Landing points: 9")


def test_a_finished_landing_and_a_sunk_transport(open_page, seat):
    s = at_beach()
    for x in s.tf("TAN").ships:
        x.loads = 8 if x.type == "AP" else 0
    ship(s, "Boston Maru").loads = 2
    sink(s, "Boston Maru")
    info = landing(open_page(f"/?seat={seat(s)}"))
    expect(info).to_contain_text("All ashore.")
    expect(info).to_contain_text("2 of 8 ashore, sunk")
    expect(info).not_to_contain_text("Landing points")  # this game keeps no score


def scored():
    s = end_state()
    ship(s, "Boston Maru").loads = 5
    sink(s, "North Carolina", "Dale")
    return s


@pytest.mark.parametrize("width", [1280, 375])
def test_report_names_the_winner(open_page, seat, width):
    page = open_page(f"/forces.html?seat={seat(scored(), side='allied')}#report", width=width)
    score = page.locator(".score")
    expect(score.get_by_role("heading")).to_have_text("Japan wins")
    expect(score.locator("tr.landing")).to_contain_text("15")
    expect(score.locator("tr.head_start")).to_have_count(0)  # nobody has one
    expect(score.locator("tr.sunk")).to_contain_text("46")
    expect(score.locator("tr.total")).to_contain_text("61")
    expect(page.locator(".loss.japan")).to_contain_text("5 loads put ashore.")
    assert fits_width(page)


def test_report_shows_the_head_start(open_page, seat):
    s = scored()
    s.head_start = {Side.ALLIED: 60}
    page = open_page(f"/forces.html?seat={seat(s)}#report")
    expect(page.locator(".score tr.head_start")).to_contain_text("60")
    expect(page.locator(".score").get_by_role("heading")).to_have_text("Japan wins")  # 61 to 60


def test_report_of_a_draw_and_of_a_game_with_no_score(open_page, seat):
    page = open_page(f"/forces.html?seat={seat(end_state())}#report")
    expect(page.locator(".score")).to_contain_text("A draw")
    s = scored()
    s.keep_score = False
    page = open_page(f"/forces.html?seat={seat(s)}#report")
    expect(page.locator(".loss.japan")).to_contain_text("5 loads put ashore.")
    expect(page.locator(".score")).to_have_count(0)


def test_umpire_sees_the_points(open_page, site):
    seats = site.new_game(mode="umpire", keep_score=True)
    site.put(seats["umpire"], scored())
    expect(open_page(f"/?seat={seats['umpire']}").locator("#panel")).to_contain_text("Points now: Allies 0, Japan 61")
