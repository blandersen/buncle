"""
Buncle launcher: a menu of every game under games/, each run in its own process.

A game is a folder games/<slug>/ holding a game.toml manifest:

    name        = "Moon Landing"        # required: title shown in the menu
    entry       = "moon_landing.py"     # required: script to run, relative to the folder
    description = "One or two lines."   # optional

    [controls]                          # optional: key = action, shown in this order
    "LEFT / RIGHT" = "rotate"

A game that prints `BUNCLE_SCORE <n>` to stdout before exiting gets a leaderboard:
if n makes the game's top 10, the launcher asks for three initials and stores the
entry in leaderboard.db (see leaderboard.py). Boards are shown only here.

Usage:
    python launcher.py           open the menu
    python launcher.py --list    check manifests and print what the menu would show
"""
import argparse
import os
import sqlite3
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from leaderboard import INITIALS, Leaderboard, parse_score

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

ROOT = Path(__file__).resolve().parent
GAMES_DIR = ROOT / "games"
DB_PATH = ROOT / "leaderboard.db"

W, H = 1024, 768
FPS = 60
WHITE = (235, 235, 235)
DIM = (110, 110, 110)
BLACK = (0, 0, 0)

LIST_X, LIST_Y, ROW_H, ROWS = 56, 190, 44, 10   # game list column, ROWS visible at once
PANEL_X = 410                                    # left edge of the details panel
BOARD_W, BOARD_ROW_H = 184, 22                   # high-score column at the panel's right edge
ENTRY_GUARD = 0.5      # s; initials entry ignores keys this long, so a key mashed to quit a game can't skip it


@dataclass
class GameInfo:
    slug: str
    name: str
    entry: Path
    description: str = ""
    controls: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------- discovery
def load_manifest(folder):
    """Parse folder/game.toml into a GameInfo; raise ValueError with a readable reason."""
    path = folder / "game.toml"
    if not path.is_file():
        raise ValueError("no game.toml")
    try:
        meta = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"game.toml does not parse: {e}") from None

    for key in ("name", "entry"):
        if not isinstance(meta.get(key), str):
            raise ValueError(f"game.toml needs a string '{key}'")
    entry = folder / meta["entry"]
    if not entry.is_file():
        raise ValueError(f"entry script '{meta['entry']}' not found")
    description = meta.get("description", "")
    if not isinstance(description, str):
        raise ValueError("'description' must be a string")
    controls = meta.get("controls", {})
    if not (isinstance(controls, dict)
            and all(isinstance(v, str) for v in controls.values())):
        raise ValueError("[controls] must map key names to action strings")
    return GameInfo(folder.name, meta["name"], entry, description, controls)


def discover_games(games_dir=GAMES_DIR):
    """Return (games sorted by name, [(folder name, reason)] for skipped folders)."""
    if not games_dir.is_dir():
        return [], [(str(games_dir), "folder missing")]
    games, skipped = [], []
    for folder in sorted(games_dir.iterdir()):
        if not folder.is_dir() or folder.name.startswith((".", "_")):
            continue
        try:
            games.append(load_manifest(folder))
        except ValueError as e:
            skipped.append((folder.name, str(e)))
    games.sort(key=lambda g: g.name.lower())
    return games, skipped


def run_game(game):
    """Run the game's script with this interpreter from its own folder.

    Returns (exit code, reported score or None). stdout is captured to read the
    BUNCLE_SCORE line, then echoed; stderr (tracebacks) goes straight to the terminal.
    """
    try:
        proc = subprocess.run([sys.executable, str(game.entry)], cwd=game.entry.parent,
                              stdout=subprocess.PIPE, text=True, errors="replace")
    except OSError as e:
        print(f"could not start {game.name}: {e}", file=sys.stderr)
        return -1, None
    sys.stdout.write(proc.stdout)
    return proc.returncode, parse_score(proc.stdout)


# ---------------------------------------------------------------- menu
def wrap(text, font, width):
    """Greedy word wrap into lines no wider than width pixels."""
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and font.size(trial)[0] > width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def ordinal(n):
    suffix = "TH" if 10 <= n % 100 <= 20 else {1: "ST", 2: "ND", 3: "RD"}.get(n % 10, "TH")
    return f"{n}{suffix}"


class InitialsEntry:
    """Arcade-style three-letter name entry for a score that made a game's board."""

    def __init__(self, game, score, rank, prefill):
        self.game, self.score, self.rank = game, score, rank
        self.letters = list(prefill if prefill and INITIALS.fullmatch(prefill) else "AAA")
        self.pos = 0
        self.opened = time.monotonic()

    @property
    def initials(self):
        return "".join(self.letters)

    def key(self, e):
        """Apply a KEYDOWN event; return "save", "skip" or None."""
        if time.monotonic() - self.opened < ENTRY_GUARD:
            return None
        if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            return "save"
        if e.key == pygame.K_ESCAPE:
            return "skip"
        if pygame.K_a <= e.key <= pygame.K_z:
            self.letters[self.pos] = chr(e.key).upper()
            self.pos = min(self.pos + 1, 2)
        elif e.key in (pygame.K_UP, pygame.K_DOWN):
            step = 1 if e.key == pygame.K_UP else -1
            self.letters[self.pos] = chr((ord(self.letters[self.pos]) - 65 + step) % 26 + 65)
        elif e.key in (pygame.K_LEFT, pygame.K_BACKSPACE):
            self.pos = max(self.pos - 1, 0)
        elif e.key == pygame.K_RIGHT:
            self.pos = min(self.pos + 1, 2)
        return None


class Menu:
    def __init__(self, games, skipped, board):
        self.games = games
        self.sel = 0
        self.top = 0           # index of the first visible row when the list scrolls
        self.row_rects = []    # (rect, game index) from the last draw, for mouse hits
        self.status = (f"{len(skipped)} FOLDER(S) SKIPPED - RUN: python launcher.py --list"
                       if skipped else "")
        self.board = board     # Leaderboard, or None when the database is unavailable
        self.boards = {}       # slug -> top rows, cached so the DB isn't queried every frame
        self.entry = None      # InitialsEntry while a new high score is being named
        self.fresh = None      # row id of the entry just saved, outlined on its board
        if board is None:
            self.status = "LEADERBOARD UNAVAILABLE - SEE TERMINAL"
        self.title = pygame.font.Font(None, 84)
        self.big = pygame.font.Font(None, 60)
        self.huge = pygame.font.Font(None, 120)
        self.font = pygame.font.Font(None, 34)
        self.small = pygame.font.Font(None, 26)

    def move(self, step):
        if self.games:
            self.sel = (self.sel + step) % len(self.games)
            self.top = min(self.sel, max(self.top, self.sel - ROWS + 1))

    def row_at(self, pos):
        return next((i for rect, i in self.row_rects if rect.collidepoint(pos)), None)

    # -- leaderboard
    def db_failed(self, err):
        print(f"leaderboard disabled: {err}", file=sys.stderr)
        self.board, self.entry = None, None
        self.status = "LEADERBOARD UNAVAILABLE - SEE TERMINAL"

    def scores(self, slug):
        """Cached top rows for a game, or None when the database is unavailable."""
        if self.board is not None and slug not in self.boards:
            try:
                self.boards[slug] = self.board.top(slug)
            except sqlite3.Error as e:
                self.db_failed(e)
        return self.boards.get(slug) if self.board is not None else None

    def offer_entry(self, game, score):
        """Open initials entry if a game's reported score makes its board."""
        if self.board is None or score is None:
            return
        try:
            rank = self.board.rank(game.slug, score)
            if rank:
                self.entry = InitialsEntry(game, score, rank, self.board.last_initials())
        except sqlite3.Error as e:
            self.db_failed(e)

    def finish_entry(self, action):
        e, self.entry = self.entry, None
        if action != "save":
            return
        try:
            self.fresh = self.board.add(e.game.slug, e.initials, e.score)
        except sqlite3.Error as err:
            self.db_failed(err)
        self.boards.pop(e.game.slug, None)

    # -- drawing
    def draw(self, surf, t):
        surf.fill(BLACK)
        pygame.draw.rect(surf, WHITE, (16, 16, W - 32, H - 32), 2)
        self.center(surf, "BUNCLE", 64, self.title, WHITE)
        pygame.draw.line(surf, DIM, (56, 150), (W - 56, 150))

        if self.entry:
            self.draw_entry(surf, t)
            self.center(surf, self.status, H - 108, self.small, WHITE)
            self.center(surf, "A-Z / UP DOWN  LETTER      LEFT RIGHT  MOVE      ENTER  SAVE      ESC  SKIP",
                        H - 66, self.small, DIM)
            return

        if self.games:
            self.draw_list(surf)
            self.draw_details(surf, self.games[self.sel])
            prompt = "PRESS ENTER TO PLAY" if int(t * 2) % 2 == 0 else ""
        else:
            self.center(surf, "NO GAMES FOUND IN games/", H // 2 - 40, self.font, WHITE)
            self.center(surf, "SEE README: ADDING A GAME", H // 2, self.small, DIM)
            prompt = ""

        self.center(surf, self.status or prompt, H - 108, self.small, WHITE)
        self.center(surf, "UP / DOWN  SELECT        ENTER  PLAY        ESC  QUIT",
                    H - 66, self.small, DIM)

    def draw_list(self, surf):
        self.row_rects = []
        last = min(self.top + ROWS, len(self.games))
        for row, i in enumerate(range(self.top, last)):
            rect = pygame.Rect(LIST_X - 14, LIST_Y + row * ROW_H, PANEL_X - LIST_X - 10, ROW_H - 6)
            self.row_rects.append((rect, i))
            selected = i == self.sel
            if selected:
                pygame.draw.rect(surf, WHITE, rect, 2)
            img = self.font.render(self.games[i].name.upper(), True, WHITE if selected else DIM)
            surf.blit(img, (LIST_X, rect.centery - img.get_height() // 2))

        # Scroll arrows when rows are hidden above or below.
        ax = (LIST_X + PANEL_X) // 2
        if self.top > 0:
            y = LIST_Y - 14
            pygame.draw.polygon(surf, DIM, [(ax - 8, y + 6), (ax + 8, y + 6), (ax, y - 2)])
        if last < len(self.games):
            y = LIST_Y + ROWS * ROW_H + 2
            pygame.draw.polygon(surf, DIM, [(ax - 8, y - 6), (ax + 8, y - 6), (ax, y + 2)])

    def draw_details(self, surf, game):
        pygame.draw.line(surf, DIM, (PANEL_X, LIST_Y), (PANEL_X, LIST_Y + ROWS * ROW_H - 6))
        x, y = PANEL_X + 30, LIST_Y + 4
        width = W - 56 - x
        surf.blit(self.font.render(game.name.upper(), True, WHITE), (x, y))
        y += 48
        for line in wrap(game.description, self.small, width):
            surf.blit(self.small.render(line, True, WHITE), (x, y))
            y += 26
        y += 26
        self.draw_board(surf, game.slug, W - 56 - BOARD_W, y)
        if game.controls:
            surf.blit(self.small.render("CONTROLS", True, DIM), (x, y))
            y += 34
            key_w = max(self.small.size(k)[0] for k in game.controls) + 30
            for key, action in game.controls.items():
                surf.blit(self.small.render(key, True, WHITE), (x, y))
                surf.blit(self.small.render(action, True, DIM), (x + key_w, y))
                y += 28

    def draw_board(self, surf, slug, x, y):
        surf.blit(self.small.render("HIGH SCORES", True, DIM), (x, y))
        y += 34
        rows = self.scores(slug)
        if not rows:
            msg = "UNAVAILABLE" if rows is None else "NO SCORES YET"
            surf.blit(self.small.render(msg, True, DIM), (x, y))
            return
        right = x + BOARD_W
        for place, (row_id, initials, score) in enumerate(rows, 1):
            if row_id == self.fresh:
                pygame.draw.rect(surf, WHITE, (x - 8, y - 3, BOARD_W + 16, BOARD_ROW_H), 1)
            rank = self.small.render(str(place), True, DIM)
            surf.blit(rank, (x + 22 - rank.get_width(), y))
            surf.blit(self.small.render(initials, True, WHITE), (x + 36, y))
            pts = self.small.render(f"{score:,}", True, WHITE)
            surf.blit(pts, (right - pts.get_width(), y))
            y += BOARD_ROW_H

    def draw_entry(self, surf, t):
        e = self.entry
        self.center(surf, "NEW HIGH SCORE", 210, self.big, WHITE)
        self.center(surf, f"{e.game.name.upper()}     {e.score:,}     {ordinal(e.rank)} PLACE",
                    285, self.font, DIM)
        box_w, box_h, gap = 100, 130, 30
        x0 = W // 2 - (3 * box_w + 2 * gap) // 2
        for i, ch in enumerate(e.letters):
            rect = pygame.Rect(x0 + i * (box_w + gap), 350, box_w, box_h)
            current = i == e.pos
            pygame.draw.rect(surf, WHITE if current else DIM, rect, 3 if current else 1)
            if not current or int(t * 3) % 3:
                img = self.huge.render(ch, True, WHITE)
                surf.blit(img, img.get_rect(center=rect.center))
        self.center(surf, "ENTER YOUR INITIALS", 525, self.small, DIM)

    @staticmethod
    def center(surf, text, y, font, color):
        if text:
            img = font.render(text, True, color)
            surf.blit(img, (W // 2 - img.get_width() // 2, y))


def open_window():
    pygame.display.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Buncle")
    return screen


def open_board():
    try:
        return Leaderboard(DB_PATH)
    except (OSError, sqlite3.Error) as e:
        print(f"leaderboard disabled: cannot open {DB_PATH}: {e}", file=sys.stderr)
        return None


def run_menu(games, skipped):
    # Only display + font: the launcher must not hold audio/joystick devices a game needs.
    pygame.font.init()
    screen = open_window()
    menu = Menu(games, skipped, open_board())
    clock = pygame.time.Clock()
    t = 0.0

    while True:
        t += clock.tick(FPS) / 1000.0
        launch = None
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return
            if menu.entry:
                if event.type == pygame.KEYDOWN:
                    action = menu.entry.key(event)
                    if action:
                        menu.finish_entry(action)
                continue
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return
                if event.key in (pygame.K_UP, pygame.K_w):
                    menu.move(-1)
                elif event.key in (pygame.K_DOWN, pygame.K_s):
                    menu.move(1)
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and menu.games:
                    launch = menu.games[menu.sel]
            elif event.type == pygame.MOUSEWHEEL:
                menu.move(-event.y)
            elif event.type == pygame.MOUSEMOTION:
                hit = menu.row_at(event.pos)
                if hit is not None:
                    menu.sel = hit
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                hit = menu.row_at(event.pos)
                if hit is not None:
                    launch = menu.games[hit]

        if launch:
            # Close the menu window while the game owns the screen; the menu loop
            # would otherwise stop pumping events and macOS flags it as hung.
            pygame.display.quit()
            code, score = run_game(launch)
            if code != 0:
                menu.status = f"{launch.name.upper()} EXITED WITH CODE {code} - SEE TERMINAL"
            elif menu.board is not None:
                menu.status = ""
            menu.fresh = None
            menu.offer_entry(launch, score)
            screen = open_window()
            pygame.event.clear()
            continue

        menu.draw(screen, t)
        pygame.display.flip()


def main():
    parser = argparse.ArgumentParser(description="Buncle arcade launcher")
    parser.add_argument("--list", action="store_true",
                        help="check game manifests and print the menu contents without a window")
    args = parser.parse_args()

    games, skipped = discover_games()
    if args.list:
        for g in games:
            print(f"  {g.name:<28} {g.entry.relative_to(ROOT)}")
        for slug, why in skipped:
            print(f"  SKIPPED games/{slug}: {why}")
        return 1 if skipped else 0

    for slug, why in skipped:
        print(f"skipping games/{slug}: {why}", file=sys.stderr)
    run_menu(games, skipped)
    pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
