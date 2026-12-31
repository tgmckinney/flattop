from functools import cache

import pytest

from flattop.bot import bot_orders
from flattop.engine import step
from flattop.model import Event, GameState, Side
from flattop.openplay import build, draw_choice, load_phase
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.view import view

ATTACK = {"defender": {"role", "group", "planes", "hit", "sunk"}, "attacker": {"role", "by", "hits", "sinking", "lost"},
          "fire": {"role", "ship"}}
FACTS = {
    "sighting": {"by", "seen"},
    "snooper": {"group"},
    "strike_launched": {"by", "planes"},
    "strike_missed": {"by"},
    "ship_sunk": {"ship"},
    "surface_contact": {"group", "seen"},
    "surface_action": {"group", "seen"},
    "unload_started": {"group"},
    "unload_stopped": {"group"},
    "unload_done": {"group"},
}
FIXED = {"defender", "attacker", "fire", "yes", "no", ""}


def play(s: GameState) -> GameState:
    while s.time < s.end:
        s = step(s, {side: bot_orders(view(s, side, with_forecast=False)) for side in Side}, minutes=60,
                 resolver=AutoResolver()).state
    return s


@cache
def games() -> list[GameState]:
    """Finished games of the computer against itself that hold every kind of report."""
    out = []
    for seed in (1, 2, 3):
        s = load_scenario("eastern_solomons")
        s.seed = seed
        out.append(play(s))
    phase = load_phase("august_1942")
    choices = {side: draw_choice(phase, Side.JAPAN, side, 1) for side in Side}
    out.append(play(build(phase, Side.JAPAN, choices, 1)))
    return out


def events() -> list[tuple[GameState, Event]]:
    return [(s, e) for s in games() for e in s.log]


@pytest.mark.parametrize("kind", FACTS)
def test_each_report_has_its_facts(kind):
    found = [e for _, e in events() if e.kind == kind]
    assert found, f"no {kind} in these games"
    assert {frozenset(e.facts) for e in found} == {frozenset(FACTS[kind])}


@pytest.mark.parametrize("role", ATTACK)
def test_each_attack_report_has_its_facts(role):
    found = [e for _, e in events() if e.kind == "attack" and e.facts["role"] == role]
    assert found, f"no {role} report in these games"
    assert {frozenset(e.facts) for e in found} == {frozenset(ATTACK[role])}


def test_facts_tell_the_reader_nothing_new():
    checked = 0
    for s, e in events():
        own = {u.name for u in [*s.task_forces, *s.airbases] if u.side in e.visible_to}
        for value in e.facts.values():
            assert value in e.text or value in own or value in FIXED, (value, e.text)
            checked += 1
    assert checked > 100


def test_the_attacker_does_not_learn_the_enemy_by_name():
    for s, e in events():
        if e.kind == "attack" and e.facts["role"] == "attacker":
            enemy = {u.name for u in s.task_forces if u.side not in e.visible_to}
            enemy |= {ship.name for u in s.task_forces if u.side not in e.visible_to for ship in u.ships}
            assert not enemy & set(e.facts.values())


def test_an_old_event_opens():
    old = {"time": "1942-08-24T10:00:00", "kind": "ship_sunk", "visible_to": ["japan"], "text": "Ryujo has sunk."}
    assert Event.model_validate(old).facts == {}
