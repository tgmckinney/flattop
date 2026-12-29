from test_engine import US, staged

from flattop.deck import hangar_room
from flattop.engine import _divert, _land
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
    sara = ship(s, "Saratoga")
    room = hangar_room(sara)
    for b in s.airbases:  # keep shore fields out of reach
        b.pos = destination(tf16.pos, 180, 900)
    out = []
    _divert(s, US, tf16.pos, {"SBD": room + 5}, "Strike X", "strike", out, not_to=tf16)
    assert hangar_room(sara) == 0 and sum(r.aircraft["SBD"] for r in sara.deck.returning) == room
    assert f"{room} diverted to Saratoga" in out[0].text
    assert out[1].kind == "aircraft_ditched" and "5 aircraft ditched" in out[1].text


def test_floatplanes_need_no_deck_space():
    s = staged(load_scenario("eastern_solomons"))
    tf16, big_e = s.tf("TF16"), ship(s, "Enterprise")
    big_e.deck.below["SBD"] += hangar_room(big_e)  # deck full
    out = []
    _land(s, US, "TF16", tf16.pos, {"SOC": 2}, "Search X", "search", out)
    assert [e.kind for e in out] == ["search_returned"] and hangar_room(big_e) == 0
    assert tf16.air == {"SOC": 7}


def test_deck_out_carrier_halves_kido_butai_hangar():
    s = load_scenario("eastern_solomons")
    kb = s.tf("KB")
    before = kb.hangar
    kb.ships[0].damage = 2
    assert kb.hangar == before // 2 and kb.can_operate_aircraft


def test_floatplanes_of_a_lost_group_join_another_group_not_a_hangar():
    s = staged(load_scenario("eastern_solomons"))
    tf16, tf11 = s.tf("TF16"), s.tf("TF11")
    tf11.pos = destination(tf16.pos, 270, 30)
    for b in s.airbases:
        b.pos = destination(tf16.pos, 180, 900)
    before, room, out = tf11.air.get("SOC", 0), hangar_room(ship(s, "Saratoga")), []
    _divert(s, US, tf16.pos, {"SOC": 3}, "Search X", "search", out, not_to=tf16)
    assert tf11.air["SOC"] == before + 3 and hangar_room(ship(s, "Saratoga")) == room
    assert [e.kind for e in out] == ["strike_recovered"]
