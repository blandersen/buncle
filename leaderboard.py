"""
Buncle leaderboard: per-game high scores in a local SQLite file.

Only the launcher reads or writes it; games just print `BUNCLE_SCORE <n>` on exit.
The file is created owner-only (0600; SQLite gives its journal the same mode),
and every row is validated here and again by the schema's CHECK constraints.
Scores are keyed by game folder slug, so renaming a game's display name keeps its board.
"""
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

TOP_N = 10
MAX_SCORE = 10**12
INITIALS = re.compile(r"[A-Z]{3}")
SCORE_LINE = re.compile(r"BUNCLE_SCORE (\d{1,13})")   # the one line a game reports

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS scores (
    id        INTEGER PRIMARY KEY,
    game      TEXT    NOT NULL CHECK (length(game) BETWEEN 1 AND 64),
    initials  TEXT    NOT NULL CHECK (length(initials) = 3 AND initials NOT GLOB '*[^A-Z]*'),
    score     INTEGER NOT NULL CHECK (typeof(score) = 'integer' AND score BETWEEN 1 AND {MAX_SCORE}),
    played_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS scores_by_game ON scores (game, score DESC, id);
"""


def parse_score(stdout):
    """Score from a game's stdout: the last valid BUNCLE_SCORE line, or None."""
    score = None
    for line in stdout.splitlines():
        m = SCORE_LINE.fullmatch(line.strip())
        if m and 0 < int(m[1]) <= MAX_SCORE:
            score = int(m[1])
    return score


class Leaderboard:
    def __init__(self, path):
        self.path = Path(path)
        # Create the file owner-only before SQLite opens it, and tighten an existing one.
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
        os.chmod(self.path, 0o600)
        with closing(self._connect()) as con:
            con.executescript(SCHEMA)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2.0)

    def top(self, game, n=TOP_N):
        """[(id, initials, score)] best first; on a tie the earlier entry ranks higher."""
        with closing(self._connect()) as con:
            return con.execute("SELECT id, initials, score FROM scores WHERE game = ?"
                               " ORDER BY score DESC, id LIMIT ?", (game, n)).fetchall()

    def rank(self, game, score, n=TOP_N):
        """1-based place a new `score` would take, or None if it misses the top n."""
        if not 0 < score <= MAX_SCORE:
            return None
        with closing(self._connect()) as con:
            ahead = con.execute("SELECT count(*) FROM scores WHERE game = ? AND score >= ?",
                                (game, score)).fetchone()[0]
        return ahead + 1 if ahead < n else None

    def add(self, game, initials, score):
        """Store one entry and return its row id; ValueError on bad initials or score."""
        if not INITIALS.fullmatch(initials):
            raise ValueError(f"initials must be 3 letters A-Z, got {initials!r}")
        if type(score) is not int or not 0 < score <= MAX_SCORE:
            raise ValueError(f"score must be an integer in 1..{MAX_SCORE}, got {score!r}")
        with closing(self._connect()) as con, con:
            return con.execute("INSERT INTO scores (game, initials, score) VALUES (?, ?, ?)",
                               (game, initials, score)).lastrowid

    def last_initials(self):
        """Initials of the most recent entry on any board, or None."""
        with closing(self._connect()) as con:
            row = con.execute("SELECT initials FROM scores ORDER BY id DESC LIMIT 1").fetchone()
        return row[0] if row else None
