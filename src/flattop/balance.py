"""How the flight deck rules play: many games of the computer against itself, both sides counted.

    uv run python -m flattop.balance 24          Eastern Solomons
    uv run python -m flattop.balance 24 open     open play: 24 games for each phase, attacker and target
    uv run python -m flattop.balance 24 open may_1942     the same for one phase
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
from flattop.openplay import build, draw_choice, list_phases, load_phase
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.score import score
from flattop.sea import is_land
from flattop.view import view
from flattop.wind import generate_wind

TARGETS = {  # lowest and highest value that we accept; change them here
    "ordered strikes that attack": (0.30, 0.45),
    "attacks that catch a strike arming or on deck": (0.15, 0.40),
    "carriers sunk in a game": (2, 3.5),
    "games won by allied": (0, 0.65),
    "games won by japan": (0, 0.65),
    "landings complete": (0.15, 0.50),
    "steps on land in a game": (0, 0),
}
OPEN_TARGETS = {  # for each attacker and target
    "games won by allied": (0, 0.65),
    "games won by japan": (0, 0.65),
    "landings complete": (0.15, 0.60),
    "steps on land in a game": (0, 0),
}
WORKERS = 5
OPEN_WORKERS = 8  # these games are longer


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


def open_start(attacker: Side, target: str, seed: int, phase: str = "august_1942", wind: bool = True) -> GameState:
    """An open play start with random extras for both sides."""
    data = load_phase(phase)
    if not wind:
        data = data.model_copy(update={"usual_wind": None})
    choices = {side: draw_choice(data, attacker, side, seed) for side in Side}
    choices[attacker] = choices[attacker].model_copy(update={"objective": target})
    return build(data, attacker, choices, seed)


def play(seed: int, start: GameState | None = None) -> Counter[str]:
    """One game, both sides played by the computer, with fresh orders every 10 minutes."""
    s = start or load_scenario("eastern_solomons")
    if start is None:
        s.seed = seed
        if s.usual_wind is not None:
            s.wind = generate_wind(s.time, s.end, s.usual_wind, seed)
    count: Counter[str] = Counter()
    ordered: set[str] = set()
    watch = _Watch(count, ordered)
    while s.time < s.end:
        orders = {side: bot_orders(view(s, side, with_forecast=False)) for side in Side}
        s = step(s, orders, minutes=0, resolver=watch).state
        ordered |= _targets(s)
        r = step(s, minutes=s.tick_minutes, resolver=watch)
        s = r.state
        count["minutes"] += s.tick_minutes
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


def _rates(total: Counter[str], games: int) -> dict[str, float]:
    return {
        "ordered strikes that attack": total["strikes that attacked"] / max(1, total["strikes ordered"]),
        "attacks that catch a strike arming or on deck": total["caught a strike"] / max(1, total["attacks on carrier groups"]),
        "carriers sunk in a game": total["carriers sunk"] / games,
        **{f"games won by {side}": total[f"won: {side}"] / games for side in Side},
        "landings complete": total["landings complete"] / games,
        "steps on land in a game": total["steps on land"] / games,
    }


def _print_rates(rates: dict[str, float], targets: dict[str, tuple[float, float]]) -> None:
    for name, (low, high) in targets.items():
        x = rates[name]
        print(f"{name:48} {x:6.2f}   target {low} to {high}{'' if low <= x <= high else '   MISSED'}")


def open_pairs(phase: str | None = None) -> list[tuple[str, Side, str]]:
    """Phase, attacker and target: all of them, or those of one phase."""
    return [(k, a, t.key) for k in ([phase] if phase else list_phases()) for a in load_phase(k).attackers for t in load_phase(k).targets[a]]


def _open_game(job: tuple[str, Side, str, int]) -> tuple[str, Side, str, dict[Side, list[str]], Counter[str]]:
    phase, attacker, target, seed = job
    start = open_start(attacker, target, seed, phase)
    return phase, attacker, target, start.open.extras, play(seed, start)


def main_open(games: int, phase: str | None = None) -> None:
    pairs = open_pairs(phase)
    total = {p: Counter[str]() for p in pairs}
    bought: Counter[tuple[str, Side, Side, str, bool]] = Counter()  # phase, attacker, buyer, extra, buyer won
    with ProcessPoolExecutor(OPEN_WORKERS) as pool:
        for key, attacker, target, extras, c in pool.map(_open_game, [(*p, n) for p in pairs for n in range(1000, 1000 + games)]):
            total[key, attacker, target] += c
            bought.update((key, attacker, side, x, bool(c[f"won: {side}"])) for side in Side for x in extras[side])
    for (key, attacker, target), c in total.items():
        print(f"\n{load_phase(key).name}: {attacker} attacks {target}, {games} games")
        for side in Side:
            print(f"  mean points, {side}: {c[f'points, {side}: total'] / games:.0f}")
        print(f"  carriers sunk: {c['carriers sunk'] / games:.2f}")
        _print_rates(_rates(c, games), OPEN_TARGETS)
    print("\nGames that the buyer of an extra won")
    for key, attacker, side, x in sorted({k[:4] for k in bought}):
        won, lost = bought[key, attacker, side, x, True], bought[key, attacker, side, x, False]
        print(f"  {key}, {attacker} attacks, {side}: {won / (won + lost):4.0%} of {won + lost:3}  {x}")


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    if "open" in sys.argv:
        return main_open(games, next(iter(sys.argv[sys.argv.index("open") + 1:]), None))
    total: Counter[str] = Counter()
    with ProcessPoolExecutor(WORKERS) as pool:
        for c in pool.map(play, range(1000, 1000 + games)):
            total += c
    for k, n in sorted(total.items()):
        print(f"{k:48} {n / games:6.2f} a game")
    _print_rates(_rates(total, games), TARGETS)


if __name__ == "__main__":
    main()
