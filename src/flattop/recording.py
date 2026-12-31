"""The recording of a game: its full state after every step, compressed, for a replay after the end.

The log is left out, because the newest state of the game holds every event.
"""

from __future__ import annotations

import sqlite3
import zlib
from datetime import datetime

from flattop.model import GameState

SCHEMA = """
CREATE TABLE IF NOT EXISTS moments (
    game_id TEXT NOT NULL REFERENCES games(id),
    tick INTEGER NOT NULL,
    time TEXT NOT NULL,
    state BLOB NOT NULL,
    PRIMARY KEY (game_id, tick)
);
"""


def pack(state: GameState) -> bytes:
    return zlib.compress(state.model_dump_json(exclude={"log"}).encode())


def unpack(data: bytes) -> GameState:
    return GameState.model_validate_json(zlib.decompress(data))


def save(c: sqlite3.Connection, game_id: str, state: GameState, *, replace: bool = True) -> None:
    """Keep this moment. With `replace` false, a moment that is there already stays."""
    c.execute(f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO moments (game_id, tick, time, state) VALUES (?, ?, ?, ?)",
              (game_id, state.tick, state.time.isoformat(), pack(state)))


def read(c: sqlite3.Connection, game_id: str, after: int = -1, limit: int = 60) -> list[GameState]:
    """The moments after this tick, oldest first."""
    rows = c.execute("SELECT state FROM moments WHERE game_id = ? AND tick > ? ORDER BY tick LIMIT ?", (game_id, after, limit))
    return [unpack(r["state"]) for r in rows]


def at(c: sqlite3.Connection, game_id: str, time: datetime) -> GameState | None:
    """The moment at this time, or else the first later one."""
    r = c.execute("SELECT state FROM moments WHERE game_id = ? AND time >= ? ORDER BY tick LIMIT 1", (game_id, time.isoformat())).fetchone()
    return unpack(r["state"]) if r else None
