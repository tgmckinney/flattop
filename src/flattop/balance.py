"""How the flight deck rules play: many games of the computer against itself, both sides counted.

    uv run python -m flattop.balance 24
"""

from __future__ import annotations

import random
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from flattop import deck
from flattop.bot import bot_orders
from flattop.engine import step
from flattop.landing import LOADS
from flattop.model import AircraftType, Engagement, EngagementResult, GameState, Side
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.score import score
from flattop.sea import is_land
from flattop.view import view

TARGETS = {  # lowest and highest value that we accept; change them here
    "ordered strikes that attack": (0.30, 0.45),
    "attacks that catch a strike arming or on deck": (0.15, 0.40),
    "carriers sunk in a game": (2, 3.5),
    "games won by allied": (0, 0.65),
    "games won by japan": (0, 0.65),
    "landings complete": (0.15, 0.50),
    "steps on land in a game": (0, 0),
}
WORKERS = 5


class _Watch(AutoResolver):
    """The auto resolver, with a note of what each attack on a carrier group finds aboard."""

    def __init__(self, count: Counter[str], ordered: set[str]):
        self.count, self.ordered = count, ordered

    def resolve(self, e: Engagement, types: dict[str, AircraftType], rng: random.Random) -> EngagementResult:
        c = self.count
        c["strikes that attacked"] += e.strike_id in self.ordered
        carriers = [s for s in e.ships if s.deck and s.type in deck.LIMIT]
        if carriers:
            c["attacks on carrier groups"] += 1
            preps = [(s.deck.strike, deck.armed_below(s)) for s in carriers if s.deck and s.deck.strike]
            found = {
                "strike on deck": any(p.up for p, _ in preps),
                "strike arming": any(n and p.when != "below" for p, n in preps),
            }
            landed = any(s.deck and s.deck.landed for s in carriers)
            for name, yes in found.items():
                c[f"caught: {name}"] += yes
            c["caught a strike"] += any(found.values())
            c["caught: only planes that just landed"] += landed and not any(found.values())
            c["caught: only an armed strike that waits below"] += (
                not landed and not any(found.values()) and any(n for _, n in preps))
        return super().resolve(e, types, rng)


def _targets(state: GameState) -> set[str]:
    """Carrier strikes with orders to launch at something."""
    preps = (d.strike for t in state.task_forces for s in t.carriers if (d := s.deck) and d.strike)
    return {p.id for p in preps if p.when == "launch" and (p.contact_id or p.aim)}


def play(seed: int) -> Counter[str]:
    """One game, both sides played by the computer, with fresh orders every 10 minutes."""
    s = load_scenario("eastern_solomons")
    s.seed = seed
    count: Counter[str] = Counter()
    ordered: set[str] = set()
    watch = _Watch(count, ordered)
    while s.time < s.end:
        orders = {side: bot_orders(view(s, side, with_forecast=False)) for side in Side}
        s = step(s, orders, minutes=0, resolver=watch).state
        ordered |= _targets(s)
        r = step(s, minutes=s.tick_minutes, resolver=watch)
        s = r.state
        count["steps on land"] += sum(is_land(t.pos) for t in s.task_forces if t.afloat)
        for e in r.events:
            if e.kind == "aircraft_ditched":
                count["aircraft ditched"] += int(e.text.rsplit(". ", 1)[-1].split()[0])
            if e.kind == "strike_launched" and e.refs["strike"] in ordered:
                count["strikes launched"] += 1
            if e.kind == "strike_missed":
                count["strikes that found nothing"] += 1
    count["strikes ordered"] = len(ordered)
    points = score(s, s.start_air)
    count[f"won: {points.winner or 'nobody'}"] += 1
    for side in Side:
        for k, n in points.sides[side].model_dump().items():
            count[f"points, {side}: {k}"] = n
    count["loads landed"] = sum(c.loads for t in s.task_forces for c in t.ships)
    count["landings complete"] = count["loads landed"] == sum(c.type == "AP" for t in s.task_forces for c in t.ships) * LOADS
    count["carriers sunk"] = sum(c.sunk for t in s.task_forces for c in t.ships if c.type in deck.LIMIT)
    return count


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    total: Counter[str] = Counter()
    with ProcessPoolExecutor(WORKERS) as pool:
        for c in pool.map(play, range(1000, 1000 + games)):
            total += c
    for k, n in sorted(total.items()):
        print(f"{k:48} {n / games:6.2f} a game")
    rates = {
        "ordered strikes that attack": total["strikes that attacked"] / max(1, total["strikes ordered"]),
        "attacks that catch a strike arming or on deck": total["caught a strike"] / max(1, total["attacks on carrier groups"]),
        "carriers sunk in a game": total["carriers sunk"] / games,
        **{f"games won by {side}": total[f"won: {side}"] / games for side in Side},
        "landings complete": total["landings complete"] / games,
        "steps on land in a game": total["steps on land"] / games,
    }
    for name, x in rates.items():
        low, high = TARGETS[name]
        print(f"{name:48} {x:6.2f}   target {low} to {high}{'' if low <= x <= high else '   MISSED'}")


if __name__ == "__main__":
    main()
