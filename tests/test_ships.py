import json
import re

import pytest

from flattop import ships
from flattop.model import GENERIC_RATINGS, GameState, Side
from flattop.resolve import FLAK_PER_POINT
from flattop.scenario import load_scenario
from flattop.ships import outlines, rate_ships, ship_classes

US, JP = Side.ALLIED, Side.JAPAN
SHIP_KEYS_ADDED = ("cls", "hull_no", "aa", "ratings", "hits", "days_out", "back_on")


@pytest.fixture
def s0() -> GameState:
    return load_scenario("eastern_solomons")


def all_ships(s: GameState):
    return [sh for tf in s.task_forces for sh in tf.ships]


def as_old_save(s: GameState) -> dict:
    """The saved JSON of a game from before ships had classes."""
    d = json.loads(s.model_dump_json())
    d.pop("start_air")
    groups = [tf["ships"] for tf in d["task_forces"]]
    for p in d["pending"]:
        groups += p["ships"].values() if isinstance(p["ships"], dict) else [p["ships"]]
    for ship in (sh for g in groups for sh in g):
        for k in SHIP_KEYS_ADDED:
            ship.pop(k, None)
    return d


def test_library_covers_the_scenario(s0):
    lib = ship_classes()
    assert len(all_ships(s0)) == 39 and len(lib) == 21
    for sh in all_ships(s0):
        assert lib[sh.cls].type == sh.type, sh.name


def test_only_aa_and_speed_differ_from_the_generic_type():
    for key, c in ship_classes().items():
        g = GENERIC_RATINGS[c.type]
        for f in ("capacity", "deck_out_at", "hangar", "guns", "torpedoes"):
            assert getattr(c, f) == getattr(g, f), (key, f)


def test_group_aa_totals(s0):
    assert {tf.id: sum(sh.ratings.aa for sh in tf.ships) for tf in s0.task_forces} == {
        "TF16": 48, "TF11": 30, "KB": 35, "RYU": 12, "TAN": 12}


def test_aa_override(s0):
    atlanta = next(sh for sh in all_ships(s0) if sh.name == "Atlanta")
    atlanta.aa = 7
    rate_ships(s0)
    assert atlanta.ratings.aa == 7
    assert ship_classes()["atlanta"].aa == 9


def test_unknown_class_is_refused(s0):
    s0.task_forces[0].ships[0].cls = "nope"
    with pytest.raises(ValueError, match="no ship class 'nope'"):
        rate_ships(s0)


def test_outlines_are_in_metres():
    for key, c in ship_classes().items():
        assert re.fullmatch(r"[MLZ0-9.,\- ]+", c.outline), key
        pts = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", c.outline)]
        xs = [x for x, _ in pts]
        assert min(xs) >= -1 and max(xs) <= c.length_m + 1, key
        assert max(xs) - min(xs) >= 0.97 * c.length_m, key
        assert all(y <= 0 for _, y in pts), key


def test_every_type_has_a_generic_outline():
    assert set(GENERIC_RATINGS) <= set(outlines())


def test_old_save_keeps_generic_ratings(s0):
    s = GameState.model_validate(as_old_save(s0))
    for sh in all_ships(s):
        assert sh.ratings == GENERIC_RATINGS[sh.type]
    assert FLAK_PER_POINT * sum(sh.ratings.aa for sh in s.tf("TF16").ships) == pytest.approx(0.276)


def test_ratings_are_kept_when_the_library_changes(s0, monkeypatch):
    saved = s0.model_dump_json()
    weak = {k: c.model_copy(update={"aa": 1}) for k, c in ship_classes().items()}
    monkeypatch.setattr(ships, "ship_classes", lambda: weak)
    s = GameState.model_validate_json(saved)
    assert next(sh for sh in all_ships(s) if sh.name == "Atlanta").ratings.aa == 9


def test_start_air(s0):
    assert s0.start_air[US]["F4F"] == 28 + 29 + 14
    assert s0.start_air[JP]["G4M"] == 24
