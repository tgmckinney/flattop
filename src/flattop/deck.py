"""Flight deck work: one tick at a time, for one task force.

This module moves planes between the hangar, the deck and the air at the crew's rate. It knows
nothing about the enemy and emits no events: `work` returns what the engine must act on. The same
code runs the forecast, so the schedule a player sees is what the crew will do.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import ceil
from typing import Literal

from flattop.geo import Pos
from flattop.model import (
    Block,
    Deck,
    GameState,
    Landed,
    Patrol,
    Planes,
    Returning,
    ScoutPrep,
    Ship,
    StrikePrep,
    Target,
    TaskForce,
    add_planes,
    take_planes,
)

RATE = {"CV": 12, "CVL": 8}  # planes brought up, taken down, launched or landed in one tick
RATE_DAMAGED = 8
LIMIT = {"CV": 36, "CVL": 24}  # most planes on deck, and in one strike from her
ARM_MIN = REFUEL_MIN = STAND_DOWN_MIN = CIRCLE_MIN = 30
PATROL_MIN = 120
PATROL_EXTRA_MIN = 60  # how long a patrol can stay past its change when the deck is closed
RECENT_MIN = 30  # how much past work a deck keeps for the schedule
MOVES = {"up", "down", "launch", "land"}  # work that is counted in planes moved
PART_WAIT_MIN = 30  # how long carriers wait for each other's part of one strike
UP_ORDER = {"fighter": 0, "dive": 1, "level": 2, "torpedo": 3}  # fighters are parked forward and leave first

Reason = Literal["ready", "no_target", "range", "daylight", "room", "landings"]
CanLaunch = Callable[[TaskForce, StrikePrep], Reason | None]


@dataclass
class Outcome:
    departed: list[str] = field(default_factory=list)  # strikes whose last plane is up; see `TaskForce.forming`
    waiting: list[tuple[str, Reason]] = field(default_factory=list)
    landed: list[tuple[str, Returning]] = field(default_factory=list)
    lost_patience: list[tuple[str, Returning]] = field(default_factory=list)  # must divert or ditch
    scouts_away: list[tuple[str, ScoutPrep]] = field(default_factory=list)


def count(planes: Planes) -> int:
    return sum(planes.values())


def deck_of(ship: Ship) -> Deck:
    assert ship.deck is not None, ship.name
    return ship.deck


def rate(ship: Ship) -> int:
    if ship.sunk or ship.deck_out:
        return 0
    return min(RATE[ship.type], RATE_DAMAGED) if ship.damage else RATE[ship.type]


def limit(ship: Ship) -> int:
    return LIMIT[ship.type]


def on_deck(ship: Ship) -> int:
    d = deck_of(ship)
    return (count(d.strike.up) if d.strike else 0) + sum(count(x.aircraft) for x in d.landed)


def armed_below(ship: Ship) -> int:
    """Planes in the hangar that are armed, or that take on weapons now."""
    p = deck_of(ship).strike
    return count(p.aircraft) - count(p.up) if p else 0


def caught(ship: Ship) -> tuple[int, int]:
    """Planes that burn: (on deck, for bombs; armed or arming below, for torpedoes)."""
    return (on_deck(ship), armed_below(ship)) if ship.deck else (0, 0)


def hangar_room(ship: Ship) -> int:
    """Room for more planes. Planes that belong here and are over the ship keep their places."""
    d = deck_of(ship)
    return max(0, ship.ratings.hangar - count(d.aboard) - count(d.in_air))


def move_minutes(ship: Ship, planes: int, tick: int = 10) -> int:
    return tick * ceil(planes / rate(ship)) if rate(ship) else 24 * 60


def strike_minutes(ship: Ship, planes: int, tick: int = 10) -> int:
    """Time to bring up and launch."""
    return 2 * move_minutes(ship, planes, tick)


def fire_points(points: int, caught: int, limit: int) -> int:
    """Extra damage from planes caught aboard, to the nearest point, half up."""
    return (2 * points * min(caught, limit) + limit) // (2 * limit)


# --- orders ------------------------------------------------------------------------------------


def start_strike(state: GameState, ship: Ship, strike_id: str, aircraft: Planes, *,
                 when: Literal["launch", "deck", "below"] = "launch", contact_id: str | None = None,
                 aim: Pos | None = None) -> StrikePrep:
    d = deck_of(ship)
    take_planes(d.below, aircraft)
    d.strike = StrikePrep(id=strike_id, aircraft=dict(aircraft), when=when, contact_id=contact_id, aim=aim,
                          armed_at=state.time + timedelta(minutes=ARM_MIN))
    return d.strike


def launch_now(state: GameState, tf: TaskForce, ship: Ship) -> None:
    """Launch the planes of this strike that are on deck. The rest stay armed below.

    A sister that stands down does not take part.
    """
    p = deck_of(ship).strike
    if not p or not p.up:
        return
    for q in parts_of(tf, p.id):
        if q is p or (q.up and not q.standing_down):
            q.launching, q.clearing, q.standing_down = True, False, False
    split_off(state, tf, p.id)


def parts_of(tf: TaskForce, strike_id: str) -> list[StrikePrep]:
    return [p for c in tf.carriers if (p := deck_of(c).strike) and p.id == strike_id]


def leave_behind(state: GameState, tf: TaskForce, p: StrikePrep) -> None:
    """A part that does not go is a strike of its own: a mission id is never used twice."""
    p.id, p.when, p.ready_at = state.new_id("K", tf.side), "below", None
    p.clearing = bool(p.up)


def split_off(state: GameState, tf: TaskForce, strike_id: str) -> None:
    """Leave behind each part of a strike that is not launching with it."""
    for q in parts_of(tf, strike_id):
        if not q.launching:
            leave_behind(state, tf, q)


def clear(ship: Ship) -> None:
    """Take the strike below. It stays armed, and stays there until the player says otherwise."""
    p = deck_of(ship).strike
    if p and not p.launching:
        p.when, p.clearing = "below", bool(p.up)


def stand_down(state: GameState, ship: Ship) -> None:
    p = deck_of(ship).strike
    if p and not p.launching and not p.standing_down:
        p.standing_down, p.clearing = True, bool(p.up)
        if not p.up:
            p.stand_down_at = state.time + timedelta(minutes=STAND_DOWN_MIN)


def queue_scouts(state: GameState, ship: Ship, aircraft: str, n: int, bearing_from: float, bearing_to: float,
                 radius_nm: float) -> None:
    d = deck_of(ship)
    take_planes(d.below, {aircraft: n})
    d.scouts.append(ScoutPrep(aircraft=aircraft, count=n, bearing_from=bearing_from, bearing_to=bearing_to,
                              radius_nm=radius_nm))


# --- one tick ----------------------------------------------------------------------------------


def _pick(pool: Planes, n: int, keys: list[str] | None = None) -> Planes:
    """Take up to `n` planes from the pool, in the order of `keys`."""
    out: Planes = {}
    for k in keys if keys is not None else sorted(pool):
        if (x := min(pool.get(k, 0), n)) > 0:
            out[k] = x
            n -= x
    take_planes(pool, out)
    return out


def join_blocks(old: list[Block], new: list[Block]) -> list[Block]:
    """Add one tick of blocks. Work that goes on makes one longer block; planes moved add up."""
    out = [b.model_copy() for b in old]
    for n in new:
        same = next((b for b in out if (b.lane, b.kind, b.end) == (n.lane, n.kind, n.start)
                     and (b.kind in MOVES or b.planes == n.planes)), None)
        if same is None:
            out.append(n.model_copy())
        else:
            same.end = n.end
            same.planes += n.planes if n.kind in MOVES else 0
    return out


class _Tick:
    """The state of one tick for one task force. `start` and `now` are its two ends."""

    def __init__(self, state: GameState, tf: TaskForce, due: Mapping[str, datetime], can_launch: CanLaunch,
                 turn_minutes: int = 0):
        self.state, self.tf, self.due, self.can_launch, self.turn_minutes = state, tf, due, can_launch, turn_minutes
        self.now = state.time
        self.tick = timedelta(minutes=state.tick_minutes)
        self.start = self.now - self.tick
        self.turning = tf.upwind is not None and tf.upwind.until == self.now and tf.upwind.turning
        self.out = Outcome()
        self.left = {c.name: rate(c) for c in tf.carriers}
        self.moved: dict[tuple[str, str, str], int] = {}  # (ship, lane, kind) -> planes, for the schedule
        self.held: set[str] = set()  # carriers whose landings wait for an armed strike

    def _did(self, c: Ship, lane: str, kind: str, n: int) -> None:
        if n:
            self.moved[c.name, lane, kind] = self.moved.get((c.name, lane, kind), 0) + n

    def _minutes(self, n: float) -> timedelta:
        return timedelta(minutes=n)

    def _fighters(self, pool: Planes) -> list[str]:
        return [k for k in sorted(pool) if self.state.aircraft_types[k].role == "fighter"]

    def closed(self, c: Ship) -> bool:
        p = deck_of(c).strike
        return not rate(c) or bool(p and p.up) or c.name in self.held

    def begin(self) -> None:
        self._tidy()
        self._start_launches()

    def _tidy(self) -> None:
        for c in self.tf.carriers:
            self._drop_empty(deck_of(c))
            if not rate(c):
                self._close(c)

    def run(self) -> Outcome:
        if self.state.wind:  # the engine has called `begin` before the ships moved, and a gun action can have closed a deck since
            self._tidy()
        else:
            self.begin()
        for c in self.tf.carriers:
            self._checks(c)
            self._launch(c)
            self._take_down(c)
            if deck_of(c).landings_first:
                self._land(c, c)
                self._patrol(c)
                self._scouts(c)
                self._bring_up(c)
            else:
                self._bring_up(c)
                self._land(c, c)
                self._patrol(c)
                self._scouts(c)
        self._sisters()
        for c in self.tf.carriers:
            self._wait(c)
        for c in self.tf.carriers:
            self._record(c)
            self._end(c)
        launching = {p.id for c in self.tf.carriers if (p := deck_of(c).strike) and p.launching}
        self.out.departed = [k for k in self.tf.forming if k not in launching]
        return self.out

    def _drop_empty(self, d: Deck) -> None:
        """Groups that were shot down. Left in the queue, they would hold up the planes behind them."""
        d.patrols = [p for p in d.patrols if count(p.aircraft)]
        d.returning = [r for r in d.returning if count(r.aircraft)]

    def _close(self, c: Ship) -> None:
        """The deck is out of action: the strike goes below and is unarmed."""
        p = deck_of(c).strike
        if p and not (p.standing_down and not p.up):
            p.up, p.launching, p.clearing, p.ready_at = {}, False, False, None
            p.standing_down, p.stand_down_at = True, self.now + self._minutes(STAND_DOWN_MIN)

    def _start_launches(self) -> None:
        groups: dict[str, list[Ship]] = {}
        for c in self.tf.carriers:
            if (p := deck_of(c).strike) and not p.launching and not p.standing_down:
                groups.setdefault(p.id, []).append(c)
        for ships in groups.values():
            preps = [(c, p) for c in ships if (p := deck_of(c).strike)]
            ready = [p for _, p in preps if p.when == "launch" and p.ready_at is not None and not p.clearing]
            if not ready or not self.state.is_day(self.start) or self.can_launch(self.tf, ready[0]) is not None:
                continue
            first = min(p.ready_at for p in ready if p.ready_at is not None)
            if len(ready) < len(preps) and first > self.start - self._minutes(PART_WAIT_MIN):
                continue
            for p in ready:
                p.launching = True
            split_off(self.state, self.tf, ready[0].id)

    def _checks(self, c: Ship) -> None:
        """Send a strike below when it cannot stay on deck."""
        d = deck_of(c)
        p = d.strike
        if not p or not p.up or p.launching or p.clearing:
            return
        if self.state.is_day(self.start) and not self.state.is_day(self.now):  # sunset
            p.clearing = True
            p.when = "below" if p.when == "deck" else p.when
        elif p.when == "launch" and (why := self.can_launch(self.tf, p)) is not None:
            p.clearing = True
            self.out.waiting.append((c.name, why))
        elif d.landings_first and self._due_within(c, move_minutes(c, count(p.up)) + self.turn_minutes):
            p.clearing = True

    def _due_within(self, c: Ship, minutes: int) -> bool:
        if any(r.kind != "patrol" for r in deck_of(c).returning):
            return True
        t = self.due.get(c.name)
        return t is not None and self.start + self._minutes(minutes) >= t

    def _launch(self, c: Ship) -> None:
        d = deck_of(c)
        p = d.strike
        if not p or not p.launching or self.turning:
            return
        gone = _pick(p.up, self.left[c.name], self._up_keys(p.up))
        take_planes(p.aircraft, gone)
        self.left[c.name] -= count(gone)
        self._did(c, "strike", "launch", count(gone))
        if gone:
            self._form(c, p, gone)
        if not p.up:
            p.launching, p.ready_at = False, None
            if p.aircraft:
                leave_behind(self.state, self.tf, p)
            else:
                d.strike = None

    def _form(self, c: Ship, p: StrikePrep, gone: Planes) -> None:
        parts = self.tf.forming.setdefault(p.id, {})
        self.tf.forming_to.setdefault(p.id, Target(contact_id=p.contact_id, aim=p.aim))
        parts[c.name] = add_planes(parts.get(c.name, {}), gone)

    def _up_keys(self, planes: Planes) -> list[str]:
        return sorted(planes, key=lambda k: (UP_ORDER.get(self.state.aircraft_types[k].role, 9), k))

    def _take_down(self, c: Ship) -> None:
        p = deck_of(c).strike
        if not p or not p.clearing:
            return
        down = count(_pick(p.up, self.left[c.name], self._up_keys(p.up)[::-1]))
        self.left[c.name] -= down
        self._did(c, "strike", "down", down)
        p.ready_at = None
        if not p.up:
            p.clearing = False
            if p.standing_down:
                p.stand_down_at = self.now + self._minutes(STAND_DOWN_MIN)

    def _bring_up(self, c: Ship) -> None:
        d = deck_of(c)
        p = d.strike
        if not p or not rate(c) or p.launching or p.clearing or p.standing_down or p.when == "below" or p.armed_at > self.start:
            return
        if p.ready_at is not None:
            if p.when == "deck":
                self.out.waiting.append((c.name, "ready"))
            return
        if not p.up and (why := self._not_yet(c, p)) is not None:
            self.out.waiting.append((c.name, why))
            if why == "room" and not d.landings_first:
                self.held.add(c.name)
            return
        rest = dict(p.aircraft)
        take_planes(rest, p.up)
        new = _pick(rest, self.left[c.name], self._up_keys(rest))
        p.up = add_planes(p.up, new)
        self.left[c.name] -= count(new)
        self._did(c, "strike", "up", count(new))
        if count(p.up) == count(p.aircraft):
            p.ready_at = self.now

    def _not_yet(self, c: Ship, p: StrikePrep) -> Reason | None:
        n = count(p.aircraft)
        up_at = self.start + self._minutes(move_minutes(c, n))
        if p.when == "launch":
            if (why := self.can_launch(self.tf, p)) is not None:
                return why
            if not self.state.is_day(up_at):
                return "daylight"
        elif self.state.is_day(self.start) and not self.state.is_day(up_at - self._minutes(1)):
            return "daylight"
        if deck_of(c).landings_first and self._due_within(c, strike_minutes(c, n) + self.turn_minutes - 1):
            return "landings"
        return "room" if on_deck(c) + n > limit(c) else None

    def _land(self, home: Ship, dest: Ship) -> None:
        """Land planes that belong to `home` on `dest`. They join her air group."""
        h, d = deck_of(home), deck_of(dest)
        if self.closed(dest):
            return
        for r in list(h.returning):
            room = min(self.left[dest.name], limit(dest) - on_deck(dest))
            if home is not dest:
                room = min(room, hangar_room(dest))
            down = _pick(r.aircraft, room)
            if not down:
                break
            self.left[dest.name] -= count(down)
            self._did(dest, "deck", "land", count(down))
            d.landed.append(Landed(aircraft=down, ready_at=self.now + self._minutes(REFUEL_MIN)))
            self.out.landed.append((dest.name, Returning(aircraft=down, label=r.label, kind=r.kind)))
            if not r.aircraft:
                h.returning.remove(r)

    def _sisters(self) -> None:
        for c in self.tf.carriers:
            for s in self.tf.carriers:
                if s is not c and self.closed(c) and deck_of(c).returning:
                    self._land(c, s)

    def _patrol(self, c: Ship) -> None:
        d = deck_of(c)
        day = self.state.is_day(self.now)
        old = [p for p in d.patrols if self.now - p.up_since >= self._minutes(PATROL_MIN)]
        fresh = sum(count(p.aircraft) for p in d.patrols if p not in old)
        if not day:
            self._bring_home(d, list(d.patrols))
            return
        if self.closed(c):
            return
        up = _pick(d.below, min(self.left[c.name], max(0, d.want_patrol - fresh)), self._fighters(d.below))
        if up:
            self.left[c.name] -= count(up)
            d.patrols.append(Patrol(aircraft=up, up_since=self.now))
        fresh += count(up)
        if fresh >= d.want_patrol or not self._fighters(d.below):
            self._bring_home(d, old)
        for p in list(d.patrols)[::-1]:  # the player asked for fewer
            extra = sum(count(x.aircraft) for x in d.patrols) - d.want_patrol
            if extra > 0 and p not in old:
                d.returning.append(Returning(aircraft=_pick(p.aircraft, extra), label="Patrol", kind="patrol"))
        d.patrols = [p for p in d.patrols if p.aircraft]

    def _bring_home(self, d: Deck, patrols: list[Patrol]) -> None:
        for p in patrols:
            d.patrols.remove(p)
            d.returning.append(Returning(aircraft=p.aircraft, label="Patrol", kind="patrol"))

    def _scouts(self, c: Ship) -> None:
        d = deck_of(c)
        day = self.state.is_day(self.start)
        for q in list(d.scouts):
            if day and not self.closed(c):
                n = min(self.left[c.name], q.count - q.up)
                q.up += n
                self._did(c, "scouts", "launch", n)
                self.left[c.name] -= n
            if not day or (q.up and self.closed(c)):  # those in the air go, those still aboard go back
                d.below = add_planes(d.below, {q.aircraft: q.count - q.up})
                q.count = q.up
            if q.up == q.count:
                d.scouts.remove(q)
                if q.count:
                    self.out.scouts_away.append((c.name, q))

    def _wait(self, c: Ship) -> None:
        """Planes over a closed deck burn fuel. Past the limit they must go elsewhere."""
        d = deck_of(c)
        if not self.closed(c):
            return
        sister = any(s is not c and not self.closed(s) and hangar_room(s) for s in self.tf.carriers)
        for r in list(d.returning):
            if sister:  # an open sister lands them as soon as she has space
                continue
            r.circled += self.state.tick_minutes
            if r.circled >= (PATROL_EXTRA_MIN if r.kind == "patrol" else CIRCLE_MIN) and self._still_closed(c):
                d.returning.remove(r)
                self.out.lost_patience.append((c.name, r))
        for p in list(d.patrols):
            if self.now - p.up_since >= self._minutes(PATROL_MIN + PATROL_EXTRA_MIN) and self._still_closed(c):
                d.patrols.remove(p)
                gone = Returning(aircraft=p.aircraft, label="Patrol", kind="patrol", circled=PATROL_EXTRA_MIN)
                if sister:
                    d.returning.append(gone)
                else:
                    self.out.lost_patience.append((c.name, gone))

    def _record(self, c: Ship) -> None:
        """Keep this tick for the schedule."""
        d = deck_of(c)
        p = d.strike
        now = [(lane, kind, n) for (ship, lane, kind), n in self.moved.items() if ship == c.name]
        moving = {kind for lane, kind, _ in now if lane == "strike"}
        if p and not moving and not p.standing_down:
            if p.up:
                now.append(("strike", "turn" if p.launching and self.turning else "ready", count(p.up)))
            elif p.armed_at > self.start:
                now.append(("strike", "arm", count(p.aircraft)))
        out = sum(count(m.parts.get(c.name, {})) for m in self.state.strikes if m.source_id == self.tf.id)
        scouts = sum(m.count for m in self.state.searches if m.source_id == self.tf.id and m.ship == c.name)
        levels = [("strike", "flying", out), ("scouts", "flying", scouts),
                  ("patrol", "flying", sum(count(x.aircraft) for x in d.patrols)),
                  ("deck", "circle", sum(count(r.aircraft) for r in d.returning)),
                  ("deck", "refuel", sum(count(x.aircraft) for x in d.landed))]
        now += [x for x in levels if x[2]]
        if "launch" in moving or (p and p.up) or "down" in moving:
            now.append(("deck", "strike", 0))
        elif rate(c) and not any(lane == "deck" for lane, _, _ in now):
            now.append(("deck", "open", 0))
        tick = [Block.model_validate({"lane": lane, "kind": kind, "start": self.start, "end": self.now, "planes": n})
                for lane, kind, n in now]
        since = self.now - self._minutes(RECENT_MIN)
        d.recent = [b.model_copy(update={"start": max(b.start, since)}) for b in join_blocks(d.recent, tick) if b.end > since]

    def _still_closed(self, c: Ship) -> bool:
        p = deck_of(c).strike
        return not rate(c) or bool(p and p.up)

    def _end(self, c: Ship) -> None:
        """Work that needs time but no crew."""
        d = deck_of(c)
        for x in [x for x in d.landed if x.ready_at <= self.now]:
            d.landed.remove(x)
            d.below = add_planes(d.below, x.aircraft)
        p = d.strike
        if p and p.stand_down_at is not None and p.stand_down_at <= self.now:
            d.below = add_planes(d.below, p.aircraft)
            d.strike = None


def begin(state: GameState, tf: TaskForce, can_launch: CanLaunch) -> bool:
    """In a game with wind, before the ships move: start the launches of this tick. True if a strike leaves or is leaving."""
    _Tick(state, tf, {}, can_launch).begin()
    return any(p.launching and p.up for c in tf.carriers if (p := deck_of(c).strike))


def work(state: GameState, tf: TaskForce, *, due: Mapping[str, datetime], can_launch: CanLaunch,
         turn_minutes: int = 0) -> Outcome:
    """Do the crew work of the tick that ends at `state.time`, in place.

    `due` says when each carrier's next strike or scouts arrive. `can_launch` says why a strike
    has no target it can reach, or None. The caller takes departed strikes out of `tf.forming`.
    `turn_minutes` is what a launch would need now to turn the force into the wind.
    """
    return _Tick(state, tf, due, can_launch, turn_minutes).run()
