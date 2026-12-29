from test_engine import US, staged

from flattop.engine import _land, hangar_room
from flattop.geo import destination
from flattop.scenario import load_scenario


def ship(s, name):
    return next(sh for t in s.task_forces for sh in t.ships if sh.name == name)


def test_hangars_fit_the_scenario():
    s = load_scenario("eastern_solomons")
    for tf in s.task_forces:
        for c in tf.carriers:
            assert sum(c.deck.aboard.values()) <= c.ratings.hangar, c.name


def test_overflow_diverts_to_nearest_deck_with_room_then_ditches():
    s = staged(load_scenario("eastern_solomons"))
    tf16, tf11 = s.tf("TF16"), s.tf("TF11")
    tf11.pos = destination(tf16.pos, 270, 30)
    big_e, sara = ship(s, "Enterprise"), ship(s, "Saratoga")
    room16, room11 = hangar_room(big_e), hangar_room(sara)
    for b in s.airbases:  # keep shore fields out of reach
        b.pos = destination(tf16.pos, 180, 900)
    out = []
    _land(s, US, "TF16", tf16.pos, {"SBD": room16 + room11 + 5}, "Strike X", "strike_recovered", out, home="Enterprise")
    assert hangar_room(big_e) == 0 and hangar_room(sara) == 0
    text = " ".join(e.text for e in out)
    assert f"{room16} recovered" in text and f"{room11} diverted to Saratoga" in text
    assert any(e.kind == "aircraft_lost" and "5 aircraft lost" in e.text for e in out)


def test_floatplanes_need_no_deck_space():
    s = staged(load_scenario("eastern_solomons"))
    tf16, big_e = s.tf("TF16"), ship(s, "Enterprise")
    big_e.deck.below["SBD"] += hangar_room(big_e)  # deck full
    out = []
    _land(s, US, "TF16", tf16.pos, {"SOC": 2}, "Search X", "search_returned", out)
    assert [e.kind for e in out] == ["search_returned"] and hangar_room(big_e) == 0
    assert tf16.air == {"SOC": 7}


def test_deck_out_carrier_halves_kido_butai_hangar():
    s = load_scenario("eastern_solomons")
    kb = s.tf("KB")
    before = kb.hangar
    kb.ships[0].damage = 2
    assert kb.hangar == before // 2 and kb.can_operate_aircraft
