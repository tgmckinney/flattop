"""The sea route on the map and in the panel of a force."""

import re
from itertools import pairwise

import pytest
from pages import morning, next_phase, select_tf16
from playwright.sync_api import Page, expect
from test_routes import INLAND, NORTH, SOUTH

from flattop.engine import plot
from flattop.geo import Pos

BY_SEA = re.compile(r"By sea: \d+ nm, \d+(\.\d)? h at 18 kn\. Arrives \d+ Aug \d\d:\d\d\.")


@pytest.fixture
def game(site):
    def make(role: str = "allied", under_way: bool = False, **cfg) -> str:
        s = morning()
        s.contacts = []
        s.tf("TF16").pos = NORTH
        s.tf("KB").pos = Pos(lat=-6.0, lon=163)
        if under_way:
            for name, to in (("TF16", SOUTH), ("KB", Pos(lat=-6.5, lon=155.0))):
                s.tf(name).waypoint, s.tf(name).speed_kn = to, 18
            plot(s)
        seats = site.new_game(phase_minutes=60, **cfg)
        site.put(seats[role], s)
        return f"/?seat={seats[role]}"
    return make


def ready(page: Page) -> Page:
    page.wait_for_function("map?.getSource('lines') && S.d && S.markers.length")
    return page


def click_map(page: Page, p: Pos) -> None:
    page.evaluate("([lon, lat]) => map.jumpTo({ center: [lon, lat], zoom: 6 })", [p.lon, p.lat])
    x, y = page.evaluate("([lon, lat]) => { const p = px({ lon, lat }), r = map.getContainer().getBoundingClientRect(); return [p.x + r.x, p.y + r.y]; }",
                         [p.lon, p.lat])
    page.mouse.click(x, y)


def send_to(page: Page, p: Pos, speed: int = 18) -> None:
    page.locator("#speed").fill(str(speed))
    page.get_by_role("button", name="Set waypoint").click()
    click_map(page, p)


def lines(page: Page, color: str) -> list:
    """Coordinates of the lines in one color of the style sheet."""
    return page.evaluate("""(c) => map.getSource("lines").serialize().data.features
        .filter((f) => f.properties.color === css(c)).map((f) => f.geometry.coordinates)""", color)


def joined(found: list) -> bool:
    return all(a[-1] == b[0] for a, b in pairwise(found))


def test_the_route_shows_before_the_orders_are_sent(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, SOUTH)
    panel = page.locator("#panel")
    expect(panel).to_contain_text(BY_SEA)
    expect(panel).not_to_contain_text("on land")
    found = lines(page, "--accent")
    assert len(found) > 1 and joined(found)
    assert found[0][0] == pytest.approx([NORTH.lon, NORTH.lat]) and found[-1][-1] == pytest.approx([SOUTH.lon, SOUTH.lat], abs=0.05)


def test_a_click_on_land_says_where_the_force_stops(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, INLAND)
    expect(page.locator("#panel")).to_contain_text(re.compile(r"That point is on land\. The force will stop \d+ nm from it\."))


def test_speed_zero_shows_the_distance_only(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, SOUTH, 0)
    expect(page.locator("#panel")).to_contain_text(re.compile(r"By sea: \d+ nm\."))


def test_a_force_under_way_draws_its_route(open_page, game, site):
    path = game(under_way=True)
    page = ready(open_page(path))
    next_phase(page)
    tf = next(t for t in site.view(path.partition("=")[2])["task_forces"] if t["id"] == "TF16")
    found = lines(page, "--allied")
    assert len(found) == len(tf["route"]) > 1 and joined(found)
    assert found[-1][-1] == pytest.approx([SOUTH.lon, SOUTH.lat])
    assert lines(page, "--japan") == []


def test_the_order_goes_with_no_preview(open_page, game):
    page = open_page(game())
    page.route("**/preview", lambda r: r.abort())
    ready(page)
    select_tf16(page)
    send_to(page, SOUTH)
    expect(page.locator("#panel")).to_contain_text("The route is not available now. You can still send the order.")
    assert lines(page, "--accent") == []
    next_phase(page)
    assert page.evaluate("unit('TF16').route.length") > 1


def test_a_late_route_does_not_draw(open_page, game):
    page = open_page(game())
    held = []
    page.route("**/preview", held.append)
    ready(page)
    select_tf16(page)
    send_to(page, SOUTH)
    page.wait_for_timeout(600)  # longer than the wait before the page asks
    assert held
    page.get_by_role("button", name="Stop", exact=True).click()
    for r in held:
        r.continue_()
    page.wait_for_timeout(600)
    assert lines(page, "--accent") == []
    expect(page.locator("#panel")).not_to_contain_text("By sea")


def test_another_order_does_not_hide_the_route(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, SOUTH)
    expect(page.locator("#panel")).to_contain_text(BY_SEA)
    page.get_by_role("button", name="Add search").first.click()
    assert BY_SEA.search(page.locator("#panel").inner_text())  # at once, not after the next answer


def test_the_umpire_sees_both_routes(open_page, game):
    page = ready(open_page(game("umpire", under_way=True, mode="umpire")))
    assert len(lines(page, "--allied")) > 1 and joined(lines(page, "--allied"))
    assert len(lines(page, "--japan")) > 1


def test_a_new_speed_changes_the_order_and_the_arrival(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, SOUTH)
    expect(page.locator("#panel")).to_contain_text(BY_SEA)
    page.locator("#speed").fill("9")
    page.keyboard.press("Tab")
    expect(page.locator("#panel")).to_contain_text(re.compile(r"By sea: \d+ nm, \d+(\.\d)? h at 9 kn\."))
    assert page.evaluate("S.draft.moves.length === 1 && S.draft.moves[0].speed_kn === 9")
    next_phase(page)
    expect(page.locator("#speed")).to_have_value("9")


def test_courses_stand_out_on_the_light_chart(open_page, game):
    page = ready(open_page(game()))
    page.get_by_role("button", name="Light sea").click()
    rule = page.evaluate("map.getPaintProperty('lines', 'line-color')")
    assert rule[0] == "match", "the light chart has its own colors"

    def light(color: str) -> float:
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    sea = light(page.evaluate("seaTheme().sea"))
    assert rule[2:-1:2] == page.evaluate("['--accent', '--allied', '--japan'].map(css)")
    for color in rule[3:-1:2]:
        assert (sea + 0.05) / (light(color) + 0.05) >= 3


@pytest.mark.parametrize("ordered", [False, True])
def test_the_speed_stays_when_another_tab_hides_its_box(open_page, game, ordered):
    """In the Tabs layout the player can look at another tab between "Set waypoint" and the click on the map."""
    page = ready(open_page(game(under_way=True)))
    page.get_by_label("Layout", exact=True).select_option(label="Tabs")
    page.get_by_role("tab", name="Forces").click()
    select_tf16(page)
    if ordered:
        send_to(page, SOUTH, 9)
    else:
        page.locator("#speed").fill("27")
    page.get_by_role("button", name="Set waypoint").click()
    page.get_by_role("tab", name="Weather").click()
    expect(page.locator("#speed")).to_have_count(0)
    click_map(page, SOUTH)
    assert page.evaluate("S.draft.moves.map((m) => m.speed_kn)") == [9 if ordered else 27]


@pytest.mark.parametrize("button", ["Next phase (60 min)", "Stop", "Set waypoint"])
def test_a_click_right_after_a_new_speed_works(open_page, game, button):
    """The box tells its new value when the mouse goes down on the button. That must not spoil the click."""
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, SOUTH)
    expect(page.locator("#panel")).to_contain_text(BY_SEA)
    page.locator("#speed").click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type("9")
    at = page.get_by_role("button", name=button, exact=True).bounding_box()
    page.mouse.move(at["x"] + 10, at["y"] + 10)
    page.mouse.down()
    page.wait_for_timeout(400)  # longer than the wait before the page asks for a preview
    page.mouse.up()
    page.wait_for_function({
        "Stop": "S.draft.moves[0].waypoint === null",
        "Set waypoint": "S.picking === 'move' && S.draft.moves[0].speed_kn === 9",
    }.get(button, "S.body.status.phase === 2 && unit('TF16').speed_kn === 9"))


def test_an_old_failure_is_not_shown_for_a_new_move(open_page, game):
    page = open_page(game())
    held = []
    page.route("**/preview", lambda r: r.abort())
    ready(page)
    select_tf16(page)
    send_to(page, SOUTH)
    expect(page.locator("#panel")).to_contain_text("The route is not available now.")
    page.get_by_title("Remove").click()
    page.unroute("**/preview")
    page.route("**/preview", held.append)
    send_to(page, SOUTH)
    expect(page.locator("#panel")).to_contain_text("Finding the route")
    for r in held:
        r.continue_()


def test_a_waypoint_off_the_chart_says_why(open_page, game):
    page = ready(open_page(game()))
    select_tf16(page)
    send_to(page, Pos(lat=-15, lon=-149))
    expect(page.locator("#panel")).to_contain_text("the waypoint is outside the chart")
    assert lines(page, "--accent") == []


def test_the_end_of_one_click_does_not_end_the_next(open_page, game):
    """A busy page runs the timer of the first click after the mouse goes down again."""
    page = ready(open_page(game()))
    select_tf16(page)
    page.evaluate("""() => {
        const fire = (type, el) => el.dispatchEvent(new PointerEvent(type, { bubbles: true }));
        const stop = [...document.querySelectorAll("#panel button")].find((b) => b.textContent === "Stop");
        fire("pointerdown", document.querySelector("#speed"));
        fire("pointerup", document.querySelector("#speed"));
        fire("pointerdown", stop);
        window.pressed = stop;
    }""")
    page.wait_for_timeout(100)
    page.evaluate("render()")
    assert page.evaluate("pressed.isConnected")  # not drawn again under the mouse
    page.evaluate("pressed.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }))")
    page.wait_for_function("!pressed.isConnected")  # the drawing that waited
