"""The wind on the pages: the arrow, the launch in the strike form, the run on the map and in the schedule, the replay."""

import re
from datetime import timedelta

import pytest
from pages import add_strike, fits_width, morning, next_phase, select_tf16, type_in
from playwright.sync_api import Page, expect
from replays import finish, ready

from flattop.engine import _aim, step
from flattop.geo import Pos, destination, distance_nm
from flattop.model import GameState, Side, WindShift
from flattop.orders import Orders, StrikeOrder
from flattop.resolve import AutoResolver
from flattop.wind import launch_place

SE = 135


def windy(course: float | None = None) -> GameState:
    """10:00 with a southeast wind. TF 16 is stopped, or sails on this course."""
    s = morning()
    s.usual_wind, s.wind = SE, [WindShift(at=s.time, from_deg=SE)]
    if course is not None:
        tf = s.tf("TF16")
        tf.waypoint, tf.speed_kn = destination(tf.pos, course, 60), 15
        tf.route = [tf.waypoint]
    return s


@pytest.fixture
def start(open_page, site):
    def start_(s: GameState, mode: str = "solo", role: str = "allied", **size) -> Page:
        seats = site.new_game(mode=mode, solo_side="allied")
        site.put(seats["allied"], s)
        page = open_page(f"/?seat={seats[role]}", **size)
        page.wait_for_function("map?.getSource('lines') && S.d && S.markers.length")
        return page

    return start_


def arrow(page: Page):
    return page.locator("#map .wind")


def turned(page: Page, selector: str) -> float:
    """The direction in which the arrow points, clockwise from north."""
    return page.locator(selector).first.evaluate("(e) => { const m = new DOMMatrix(getComputedStyle(e).transform); return (Math.round(Math.atan2(m.b, m.a) * 180 / Math.PI) + 360) % 360; }")


def test_the_map_has_an_arrow_that_points_where_the_wind_blows_to(start):
    page = start(windy())
    expect(arrow(page)).to_have_text("Wind from SE")
    assert turned(page, "#map .wind svg") == 315
    page.get_by_role("button", name="☁ Clouds").click()
    expect(arrow(page)).to_be_visible()


def test_the_umpire_sees_the_wind(start):
    page = start(windy(), mode="umpire", role="umpire")
    expect(arrow(page)).to_have_text("Wind from SE")


def test_a_game_with_no_wind_has_no_arrow_and_no_launch_line(start):
    page = start(morning())
    expect(arrow(page)).to_be_hidden()
    select_tf16(page)
    type_in(page, "Enterprise, SBD", 12)
    expect(page.get_by_text("strike radius")).to_be_visible()
    expect(page.locator(".launch-line")).to_have_count(0)
    expect(page.get_by_text("Wind from")).to_have_count(0)


def test_the_weather_part_says_when_it_can_change(start):
    page = start(windy())
    expect(page.get_by_text("Wind from the southeast. It can change at 12:00.")).to_be_visible()


@pytest.mark.parametrize("course,planes,want", [
    (None, 36, "Launch: turn 10 min, then 30 min into the wind (SE), about 17 nm."),
    (0, 12, "Launch: turn 10 min, then 10 min into the wind (SE), about 8 nm."),
    (SE, 36, "Launch: 30 min into the wind (SE), about 13 nm. No turn needed.")])
def test_the_strike_form_shows_the_launch(start, course, planes, want):
    page = start(windy(course))
    select_tf16(page)
    type_in(page, "Enterprise, SBD", planes)
    expect(page.locator(".launch-line")).to_have_text(want)


def test_a_new_course_changes_the_launch(start):
    page = start(windy())
    select_tf16(page)
    type_in(page, "Enterprise, SBD", 12)
    expect(page.locator(".launch-line")).to_contain_text("turn 10 min")
    p = windy().tf("TF16").pos
    goal = destination(p, SE, 40)
    page.evaluate("([lat, lon]) => { S.draft.moves = [{ tf_id: 'TF16', waypoint: { lat, lon }, speed_kn: 15 }]; render(); }", [goal.lat, goal.lon])
    expect(page.locator(".launch-line")).to_contain_text("No turn needed.")


def test_the_range_in_the_form_is_the_range_of_the_engine(start):
    """The point is 150 nm to the north. The form must give the distance from where the last plane leaves."""
    s = windy()
    tf = s.tf("TF16")
    aim = destination(tf.pos, 0, 150)
    page = start(s)
    select_tf16(page)
    page.evaluate("([lat, lon]) => { S.form.strike.target = 'point'; S.form.strike.aim = { lat, lon }; render(); }", [aim.lat, aim.lon])
    type_in(page, "Enterprise, SBD", 36)
    said = float(re.search(r"([\d.]+) nm", page.get_by_text("strike radius").inner_text())[1])
    order = Orders(strikes=[StrikeOrder(source_id="TF16", parts={"Enterprise": {"SBD": 36}}, aim=aim)])
    s.task_forces = [tf]
    r = step(s, {Side.ALLIED: order}, minutes=120, resolver=AutoResolver())
    text = next(e.text for e in r.events if e.kind == "strike_launched")
    assert said == pytest.approx(float(re.search(r"([\d.]+) nm", text)[1]), abs=1)
    assert said > distance_nm(tf.pos, aim) + 5


def test_the_map_shows_the_run_of_a_draft_strike_and_of_a_sent_one(start):
    page = start(windy())
    count = "() => map.getSource('lines').serialize().data.features.filter((f) => f.properties.run).length"
    assert page.evaluate(count) == 0
    select_tf16(page)
    add_strike(page, SBD=12)
    page.wait_for_function(f"({count})() === 1")
    expect(page.locator(".mk .run-end")).to_have_count(1)
    ends = page.evaluate("() => map.getSource('lines').serialize().data.features.find((f) => f.properties.run).geometry.coordinates")
    assert ends[1][0] > ends[0][0] and ends[1][1] < ends[0][1], "to the southeast"
    next_phase(page)
    assert page.evaluate("Object.values(S.d.tfs.find((t) => t.id === 'TF16').upwind ?? {}).length") > 0


def test_the_schedule_has_a_bar_for_the_turn_and_the_card_says_why_the_force_moves(start):
    s = windy(0)
    page = start(s)
    select_tf16(page)
    add_strike(page, SBD=36)
    page.locator(".open-deck").first.click()
    bar = page.locator(".bar[data-kind=turn]")
    expect(bar).to_have_attribute("aria-label", "11:00 to 11:10: Turn into wind, 36 planes")
    page.get_by_role("link", name="Back to the map").click()
    page.evaluate("S.d.tfs.find((t) => t.id === 'TF16').upwind = { deg: 135, speed_kn: 25, turning: true, until: S.d.time }; S.d.tfs.find((t) => t.id === 'TF16').ships.find((s) => s.name === 'Enterprise').deck.strike = "
                  "{ id: 'A-K9', aircraft: { SBD: 12 }, up: { SBD: 12 }, launching: true, when: 'launch', armed_at: S.d.time }; render()")
    expect(page.get_by_text("Runs into the wind to launch, then heads for")).to_be_visible()


@pytest.mark.parametrize("width,height", [(1280, 800), (390, 844)])
def test_the_arrow_is_clear_of_everything(start, width, height):
    page = start(windy(), width=width, height=height)
    assert fits_width(page)
    select_tf16(page)
    covered = page.evaluate("""() => {
      const a = document.querySelector('#map .wind').getBoundingClientRect(), out = [];
      for (const e of document.querySelectorAll('#map .maplibregl-ctrl, #log, #card')) {
        if (e.closest('.wind') || e.querySelector('.wind') || e.contains(document.querySelector('#map .wind'))) continue;
        const b = e.getBoundingClientRect();
        if (b.width && b.left < a.right && a.left < b.right && b.top < a.bottom && a.top < b.bottom) out.push(e.className);
      }
      return out; }""")
    assert covered == []


def test_the_replay_shows_the_wind_of_each_moment(open_page, site):
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    finish(site, seat)
    page = ready(open_page(f"/replay.html?seat={seat}"))
    for m in (0, -1):
        page.evaluate("(m) => Replay.set({ time: Date.parse(Replay.moments.at(m).time + 'Z') })", m)
        said = page.evaluate("() => Replay.drawn.wind.from_deg")
        expect(page.locator(".pane[data-kind=allied] .wind")).to_have_text(f"Wind {['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][round(said / 45) % 8]}")
        assert turned(page, ".pane[data-kind=allied] .wind svg") == (said + 180) % 360


@pytest.mark.parametrize("course", [0, 180])
def test_the_range_to_a_moving_contact_is_the_range_of_the_engine(start, course):
    s = windy()
    c = s.contacts[0]
    c.reported_course, c.reported_speed_kn = course, 20
    page = start(s)
    select_tf16(page)
    type_in(page, "Enterprise, SBD", 36)
    said = float(re.search(r"([\d.]+) nm", page.get_by_text("strike radius").inner_text())[1])
    tf = s.tf("TF16")
    place, minutes = launch_place(s, tf, 30)
    _, nm, _ = _aim(s, Side.ALLIED, place, {"SBD": 36}, c.id, None, timedelta(minutes=minutes))
    assert said == pytest.approx(nm, abs=1)
    page.get_by_role("button", name="Add strike").click()
    line = page.evaluate("() => map.getSource('lines').serialize().data.features.filter((f) => !f.properties.run).at(-1).geometry.coordinates")
    assert distance_nm(Pos(lon=line[0][0], lat=line[0][1]), place) < 1
    assert distance_nm(Pos(lon=line[1][0], lat=line[1][1]), place) == pytest.approx(nm, abs=1)
