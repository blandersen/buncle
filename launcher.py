"""
Buncles Arcade launcher: a menu of every game under games/, each run in its own process.

A game is a folder games/<slug>/ holding a game.toml manifest:

    name        = "Lunar Lander"        # required: title shown in the menu
    entry       = "lunar_lander.py"     # required: script to run, relative to the folder
    description = "One or two lines."   # optional

    [controls]                          # optional: key = action, shown in this order
    "LEFT / RIGHT" = "rotate"

Usage:
    python launcher.py           open the menu
    python launcher.py --list    check manifests and print what the menu would show
"""
import argparse
import os
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

ROOT = Path(__file__).resolve().parent
GAMES_DIR = ROOT / "games"

W, H = 1024, 768
FPS = 60
WHITE = (235, 235, 235)
DIM = (110, 110, 110)
BLACK = (0, 0, 0)

LIST_X, LIST_Y, ROW_H, ROWS = 56, 190, 44, 10   # game list column, ROWS visible at once
PANEL_X = 410                                    # left edge of the details panel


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
    """Run the game's script with this interpreter from its own folder; return exit code."""
    try:
        return subprocess.run([sys.executable, str(game.entry)],
                              cwd=game.entry.parent).returncode
    except OSError as e:
        print(f"could not start {game.name}: {e}", file=sys.stderr)
        return -1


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


class Menu:
    def __init__(self, games, skipped):
        self.games = games
        self.sel = 0
        self.top = 0           # index of the first visible row when the list scrolls
        self.row_rects = []    # (rect, game index) from the last draw, for mouse hits
        self.status = (f"{len(skipped)} FOLDER(S) SKIPPED - RUN: python launcher.py --list"
                       if skipped else "")
        self.title = pygame.font.Font(None, 84)
        self.font = pygame.font.Font(None, 34)
        self.small = pygame.font.Font(None, 26)

    def move(self, step):
        if self.games:
            self.sel = (self.sel + step) % len(self.games)
            self.top = min(self.sel, max(self.top, self.sel - ROWS + 1))

    def row_at(self, pos):
        return next((i for rect, i in self.row_rects if rect.collidepoint(pos)), None)

    def draw(self, surf, t):
        surf.fill(BLACK)
        pygame.draw.rect(surf, WHITE, (16, 16, W - 32, H - 32), 2)
        self.center(surf, "BUNCLES ARCADE", 64, self.title, WHITE)
        pygame.draw.line(surf, DIM, (56, 150), (W - 56, 150))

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
        if game.controls:
            y += 26
            surf.blit(self.small.render("CONTROLS", True, DIM), (x, y))
            y += 34
            key_w = max(self.small.size(k)[0] for k in game.controls) + 30
            for key, action in game.controls.items():
                surf.blit(self.small.render(key, True, WHITE), (x, y))
                surf.blit(self.small.render(action, True, DIM), (x + key_w, y))
                y += 28

    @staticmethod
    def center(surf, text, y, font, color):
        if text:
            img = font.render(text, True, color)
            surf.blit(img, (W // 2 - img.get_width() // 2, y))


def open_window():
    pygame.display.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Buncles Arcade")
    return screen


def run_menu(games, skipped):
    # Only display + font: the launcher must not hold audio/joystick devices a game needs.
    pygame.font.init()
    screen = open_window()
    menu = Menu(games, skipped)
    clock = pygame.time.Clock()
    t = 0.0

    while True:
        t += clock.tick(FPS) / 1000.0
        launch = None
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return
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
            code = run_game(launch)
            menu.status = "" if code == 0 else f"{launch.name.upper()} EXITED WITH CODE {code} - SEE TERMINAL"
            screen = open_window()
            pygame.event.clear()
            continue

        menu.draw(screen, t)
        pygame.display.flip()


def main():
    parser = argparse.ArgumentParser(description="Buncles Arcade launcher")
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
