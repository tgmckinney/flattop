"""What comes next, and the state of each force: the words, before anything draws them."""

import json
from datetime import timedelta

import pytest
from pages import add_strike, morning, next_phase, select_tf16
from playwright.sync_api import Page
from test_deck import arm, park, ship

from flattop.geo import destination
from flattop.model import GameState, Landing, SearchMission, Side, StrikeMission


@pytest.fixture
def seat(site):
    token = site.new_game(mode="solo", solo_side="allied", phase_minutes=10)["allied"]
    site.put(token, morning())
    return token


def staged(open_page, site, seat, state: GameState) -> Page:
    site.put(seat, state)
    page = open_page(f"/?seat={seat}")
    page.wait_for_function("S.d")
    return page


def events(page: Page) -> list[dict]:
    return page.evaluate("Upcoming.events()")


def state_of(page: Page, id_: str) -> dict:
    return page.evaluate("(id) => forceState(unit(id))", id_)


def flying(s: GameState, *, side: Side = Side.ALLIED) -> None:
    """A strike of 18 that arrives in 30 minutes, and two searches that come back together."""
    tf = s.tf("TF16" if side is Side.ALLIED else "KB")
    mark, name = ("A", "Enterprise") if side is Side.ALLIED else ("J", "Shokaku")
    s.strikes.append(StrikeMission(id=f"{mark}-K7", side=side, source_id=tf.id, contact_id=f"{mark}-C9", aircraft={"SBD": 18}, parts={name: {"SBD": 18}},
                                   aim=destination(tf.pos, 0, 100), launched_at=s.time - timedelta(minutes=30), arrive_at=s.time + timedelta(minutes=30)))
    base = next(b for b in s.airbases if b.side is side)
    for i in (1, 2):
        s.searches.append(SearchMission(id=f"{mark}-S{i}", side=side, source_id=base.id, aircraft="PBY", count=3, origin=base.pos, bearing_from=0, bearing_to=30,
                                        radius_nm=400, launched_at=s.time - timedelta(minutes=60)))


def test_events_are_in_order_of_time(open_page, site, seat):
    s = morning()
    flying(s)
    arm(s, "Saratoga", {"SBD": 12}, id_="A-K8").contact_id = "A-C9"
    page = staged(open_page, site, seat, s)
    got = events(page)
    assert [e["at"] for e in got] == sorted(e["at"] for e in got)
    texts = [e["text"] for e in got]
    view = site.view(seat)
    ahead = view["forecast"]["Saratoga"]
    by = {e["text"]: e for e in got}
    assert by["A-K7 strike over target"]["at"] == view["strikes"][0]["arrive_at"]
    assert by["A-K7 strike lands"]["at"] == (s.time + timedelta(minutes=90)).isoformat()
    assert by["A-K8 strike on deck"]["at"] == ahead["ready_at"] and by["A-K8 strike away"]["at"] == ahead["away_at"]
    assert by["A-K8 strike on deck"]["detail"] == "Saratoga 12"
    assert by["2 searches back"]["detail"].startswith("6 planes from ")
    assert texts[-1] == "Dusk" or "Dusk" in texts and all(e["at"] >= by["Dusk"]["at"] for e in got[texts.index("Dusk"):])
    assert {e["subject"] for e in got} == {"strike", "search", "day"} and all(e["sent"] for e in got)


def test_a_strike_that_waits_comes_first(open_page, site, seat):
    s = morning()
    flying(s)
    park(s, "Enterprise", below={"SBD": 9})
    p = ship(s, "Enterprise").deck.strike
    p.when, p.armed_at = "below", s.time
    page = staged(open_page, site, seat, s)
    first = events(page)[0]
    assert (first["at"], first["text"], first["detail"]) == (None, "A-K1 strike waits for your order", "Enterprise 9")


def test_two_carriers_of_one_strike_share_an_event(open_page, site, seat):
    s = morning()
    for name, n in (("Enterprise", 12), ("Saratoga", 12)):
        arm(s, name, {"SBD": n}, "launch")
    page = staged(open_page, site, seat, s)
    (armed,) = [e for e in events(page) if e["text"].endswith("strike armed")]
    assert armed["detail"] == "Saratoga 12, Enterprise 12"


def test_an_order_that_is_not_sent_is_marked(open_page, site, seat):
    page = staged(open_page, site, seat, morning())
    panel = select_tf16(page)
    add_strike(page, SBD=9)
    panel.get_by_text("Ready 10:").or_(panel.get_by_text("Ready 11:")).first.wait_for()
    marks = {e["text"]: e["sent"] for e in events(page)}
    assert marks["A-K1 strike armed"] is False and marks["A-K1 strike away"] is False and marks["Dusk"] is True
    next_phase(page)
    page.wait_for_function("!Decks.stale")
    strikes = [e for e in events(page) if e["subject"] == "strike"]
    assert strikes and all(e["sent"] for e in strikes)


def test_a_landing_shows_its_next_load(open_page, site, seat):
    s = morning()
    tf = s.tf("TF16")
    tf.landing = Landing(anchored_at=s.time, next_load_at=s.time + timedelta(minutes=60))
    page = staged(open_page, site, seat, s)
    assert [(e["at"], e["subject"]) for e in events(page) if e["text"] == "Next load ashore"] == [((s.time + timedelta(minutes=60)).isoformat(), "own")]
    assert state_of(page, "TF16")["text"] == "Unloading"


def test_the_enemy_is_never_in_the_events(open_page, site, seat):
    s = morning()
    flying(s, side=Side.JAPAN)
    page = staged(open_page, site, seat, s)
    said = json.dumps(events(page))
    assert not any(x in said for x in ("J-", "Shokaku", "Kido", "Ryujo", "Rabaul"))


def test_the_umpire_gets_the_events_of_both_sides(open_page, site):
    seats = site.new_game(mode="umpire")
    s = morning()
    flying(s)
    flying(s, side=Side.JAPAN)
    page = staged(open_page, site, seats["umpire"], s)
    assert {e["side"] for e in events(page) if e["subject"] == "strike"} == {"allied", "japan"}


def closed(s):
    c = ship(s, "Enterprise")
    c.damage = c.ratings.deck_out_at


def sunk(s):
    for c in s.tf("TF16").ships:
        c.damage = c.ratings.capacity


def waits(s):
    park(s, "Enterprise", {"SBD": 9})
    ship(s, "Enterprise").deck.strike.ready_at = s.time


def damaged(s):
    s.tf("TF16").ships[-1].damage = 1


def moving(s):
    s.tf("TF16").speed_kn, s.tf("TF16").waypoint = 20, destination(s.tf("TF16").pos, 90, 200)


def arming(s):
    flying(s)
    arm(s, "Enterprise", {"SBD": 9}).contact_id = "A-C9"
    s.tf("TF16").ships[-1].damage = 1


def flying_and_damaged(s):
    flying(s)
    damaged(s)


@pytest.mark.parametrize(("change", "text", "urgent"), [
    (sunk, "Sunk", True), (closed, "Deck closed", True), (waits, "Strike waits for your order", True), (arming, "Strike arming", False),
    (flying_and_damaged, "18 in the air", False), (damaged, "Damaged", False), (moving, "20 kn", False), (lambda s: None, "Stopped", False)])
def test_the_most_urgent_state_wins(open_page, site, seat, change, text, urgent):
    s = morning()
    change(s)
    assert state_of(staged(open_page, site, seat, s), "TF16") == {"text": text, "urgent": urgent}


def test_the_state_of_a_base(open_page, site, seat):
    s = morning()
    flying(s)
    base, *rest = [b for b in s.airbases if b.side is Side.ALLIED]
    rest[0].air, rest[0].cap = {"F4F": 7}, 0
    rest[1].operational = False
    page = staged(open_page, site, seat, s)
    assert [state_of(page, b.id)["text"] for b in (base, rest[0], rest[1])] == ["6 searching", "7 fighters", "Closed"]
