"""
2-to-the-N - a sliding tile-merge puzzle in Python/pygame.

Controls:
    ARROWS  (W A S D)        slide every tile
    MOUSE DRAG               swipe to slide
    E                        show tiles as numbers or as powers of two
    ENTER                    restart after game over
    ESC                      quit

Rules:
    Every move slides all tiles as far as they go in one direction. Two tiles
    of the same value that collide merge into one of double the value, and the
    merged value is added to the score. A tile merges at most once per move,
    so a row of 2 2 2 2 slid left becomes 4 4, not 8. After each move that
    changes the board a new tile appears in an empty cell: a 2, or now and
    then a 4. The game ends when no move can change the board. There is no
    final tile; keep doubling.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Run:  python two_to_the_n.py
"""
import math
import random
import sys

import pygame

# ---------------------------------------------------------------- settings
W, H = 600, 800
FPS = 60
N = 4
CELL, GAP = 124, 14
BOARD = N * CELL + (N + 1) * GAP
BX, BY = (W - BOARD) // 2, 170
FOUR_CHANCE = 0.1
SWIPE_MIN = 30                       # px of mouse drag that counts as a swipe
SLIDE_TIME, POP_TIME = 0.09, 0.13    # s
MILESTONE = 7                        # new top tiles from 2^7 = 128 up get a banner
BANNER_TIME = 1.6

BG = (16, 14, 22)
BOARD_COLOR = (36, 32, 48)
EMPTY = (50, 45, 64)
WHITE = (240, 238, 245)
DIM = (130, 125, 145)
DARK = (22, 16, 30)

# Inferno-like ramp. Exponent 1 (tile 2) sits at RAMP_LO, exponent RAMP_TOP (8192) at 1.0;
# higher tiles keep the top color and get a bright outline.
RAMP = [(0.0, (0, 0, 4)), (0.125, (27, 12, 70)), (0.25, (87, 16, 110)), (0.375, (138, 34, 106)),
        (0.5, (188, 55, 84)), (0.625, (226, 92, 52)), (0.75, (249, 142, 9)),
        (0.875, (249, 201, 50)), (1.0, (252, 255, 164))]
RAMP_LO, RAMP_TOP = 0.22, 13

DIRS = {
    pygame.K_LEFT: "left", pygame.K_a: "left",
    pygame.K_RIGHT: "right", pygame.K_d: "right",
    pygame.K_UP: "up", pygame.K_w: "up",
    pygame.K_DOWN: "down", pygame.K_s: "down",
}


def tile_color(k):
    t = min(1.0, RAMP_LO + (1 - RAMP_LO) * (k - 1) / (RAMP_TOP - 1))
    for (t0, c0), (t1, c1) in zip(RAMP, RAMP[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            return tuple(int(a + (b - a) * f) for a, b in zip(c0, c1))
    return RAMP[-1][1]


def text_color(bg):
    return DARK if 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2] > 140 else WHITE


# ---------------------------------------------------------------- rules
# The grid holds exponents: 0 is empty, k is the tile 2**k.
def lines(direction):
    """Cell positions of each row/column, ordered from the edge tiles slide toward."""
    for i in range(N):
        if direction == "left":
            yield [(i, j) for j in range(N)]
        elif direction == "right":
            yield [(i, j) for j in reversed(range(N))]
        elif direction == "up":
            yield [(j, i) for j in range(N)]
        else:
            yield [(j, i) for j in reversed(range(N))]


def slide(grid, direction):
    """Apply one move.

    Returns (new grid, slides, merged, gained, changed): slides lists (from, to, k)
    for every tile on the old board, merged holds the cells where merges landed,
    and gained is the score the merges earned.
    """
    new = [[0] * N for _ in range(N)]
    slides, merged, gained, changed = [], set(), 0, False
    for cells in lines(direction):
        out = 0            # next free slot along this line
        last = 0           # exponent in slot out-1 if it may still merge, else 0
        for pos in cells:
            k = grid[pos[0]][pos[1]]
            if not k:
                continue
            if k == last:
                dest = cells[out - 1]
                new[dest[0]][dest[1]] = k + 1
                merged.add(dest)
                gained += 2 ** (k + 1)
                last = 0
            else:
                dest = cells[out]
                new[dest[0]][dest[1]] = k
                last = k
                out += 1
            slides.append((pos, dest, k))
            changed |= pos != dest
    return new, slides, merged, gained, changed


def can_move(grid):
    for r in range(N):
        for c in range(N):
            k = grid[r][c]
            if not k or (c + 1 < N and grid[r][c + 1] == k) or (r + 1 < N and grid[r + 1][c] == k):
                return True
    return False


def cell_center(r, c):
    return (BX + GAP + c * (CELL + GAP) + CELL / 2, BY + GAP + r * (CELL + GAP) + CELL / 2)


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.fonts = {}
        self.labels = {}           # (k, power_mode) -> rendered tile label
        self.font = self.get_font(30)
        self.small = self.get_font(24)
        self.big = self.get_font(56)
        self.power_mode = False
        self.drag = None           # mouse-down position of a swipe in progress
        self.t = 0.0
        self.best = self.score = 0     # best covers earlier games this session
        self.new_game()

    def get_font(self, size):
        if size not in self.fonts:
            self.fonts[size] = pygame.font.Font(None, size)
        return self.fonts[size]

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.grid = [[0] * N for _ in range(N)]
        self.top = 0               # highest exponent reached this game
        self.slides, self.merged, self.spawned = [], set(), set()
        self.over = False
        self.banner = None         # (text, time it disappears)
        self.spawn()
        self.spawn()
        self.anim = SLIDE_TIME     # s since the last move; starting here skips to the pop-in phase

    def spawn(self):
        empty = [(r, c) for r in range(N) for c in range(N) if not self.grid[r][c]]
        r, c = random.choice(empty)
        self.grid[r][c] = 2 if random.random() < FOUR_CHANCE else 1
        self.spawned.add((r, c))
        self.top = max(self.top, self.grid[r][c])

    def move(self, direction):
        if self.over:
            return
        new, slides, merged, gained, changed = slide(self.grid, direction)
        if not changed:
            return
        self.grid, self.slides, self.merged = new, slides, merged
        self.score += gained
        self.best = max(self.best, self.score)
        self.spawned = set()
        self.spawn()
        self.anim = 0.0
        k = max(max(row) for row in self.grid)
        if k > self.top:
            self.top = k
            if k >= MILESTONE:
                self.banner = (f"{2 ** k}  =  2^{k}", self.t + BANNER_TIME)
        if not can_move(self.grid):
            self.over = True

    # -- input
    def handle_event(self, e):
        if e.type == pygame.KEYDOWN:
            if e.key in DIRS:
                self.move(DIRS[e.key])
            elif e.key == pygame.K_e:
                self.power_mode = not self.power_mode
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.over:
                self.new_game()
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.drag = e.pos
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.drag:
            dx, dy = e.pos[0] - self.drag[0], e.pos[1] - self.drag[1]
            self.drag = None
            if max(abs(dx), abs(dy)) >= SWIPE_MIN:
                if abs(dx) > abs(dy):
                    self.move("right" if dx > 0 else "left")
                else:
                    self.move("down" if dy > 0 else "up")

    def update(self, dt):
        self.t += dt
        self.anim += dt

    # -- drawing
    def label(self, k):
        """Tile text, sized to fit the cell: '512', or '2' with a raised exponent."""
        key = (k, self.power_mode)
        if key in self.labels:
            return self.labels[key]
        col = text_color(tile_color(k))
        if self.power_mode:
            base = self.get_font(78).render("2", True, col)
            exp = self.get_font(46).render(str(k), True, col)
            rise = 18
            img = pygame.Surface((base.get_width() + exp.get_width() + 2, base.get_height() + rise),
                                 pygame.SRCALPHA)
            img.blit(base, (0, rise))
            img.blit(exp, (base.get_width() + 2, 0))
        else:
            size = 78
            while True:
                img = self.get_font(size).render(str(2 ** k), True, col)
                if img.get_width() <= CELL - 18 or size <= 20:
                    break
                size -= 4
        self.labels[key] = img
        return img

    def draw_tile(self, surf, k, cx, cy, scale=1.0):
        s = CELL * scale
        rect = pygame.Rect(0, 0, int(s), int(s))
        rect.center = (int(cx), int(cy))
        color = tile_color(k)
        pygame.draw.rect(surf, color, rect, border_radius=max(2, int(10 * scale)))
        if k > RAMP_TOP:
            pygame.draw.rect(surf, (120, 230, 255), rect, 3, border_radius=max(2, int(10 * scale)))
        if scale > 0.6:
            img = self.label(k)
            surf.blit(img, img.get_rect(center=rect.center))

    def draw(self, surf):
        surf.fill(BG)
        self.draw_header(surf)
        pygame.draw.rect(surf, BOARD_COLOR, (BX, BY, BOARD, BOARD), border_radius=14)
        for r in range(N):
            for c in range(N):
                rect = pygame.Rect(0, 0, CELL, CELL)
                rect.center = cell_center(r, c)
                pygame.draw.rect(surf, EMPTY, rect, border_radius=10)

        if self.anim < SLIDE_TIME:
            # old tiles gliding to their new cells; merges and the new tile appear afterwards
            p = 1 - (1 - self.anim / SLIDE_TIME) ** 2
            for (r0, c0), (r1, c1), k in self.slides:
                x0, y0 = cell_center(r0, c0)
                x1, y1 = cell_center(r1, c1)
                self.draw_tile(surf, k, x0 + (x1 - x0) * p, y0 + (y1 - y0) * p)
        else:
            q = min(1.0, (self.anim - SLIDE_TIME) / POP_TIME)
            for r in range(N):
                for c in range(N):
                    k = self.grid[r][c]
                    if not k:
                        continue
                    if (r, c) in self.spawned:
                        scale = q
                    elif (r, c) in self.merged:
                        scale = 1 + 0.14 * math.sin(math.pi * q)
                    else:
                        scale = 1.0
                    if scale > 0.05:
                        self.draw_tile(surf, k, *cell_center(r, c), scale)

        if self.banner and self.t < self.banner[1] and not self.over:
            img = self.font.render(self.banner[0], True, tile_color(self.top))
            surf.blit(img, img.get_rect(center=(W // 2, BY + BOARD + 34)))
        if self.over:
            self.draw_game_over(surf)

    def draw_header(self, surf):
        # title: a big 2 with a raised N
        base = self.get_font(96).render("2", True, WHITE)
        exp = self.get_font(56).render("N", True, tile_color(11))
        surf.blit(base, (BX, 34))
        surf.blit(exp, (BX + base.get_width() + 2, 22))

        for i, (name, value) in enumerate((("SCORE", self.score), ("BEST", self.best))):
            rect = pygame.Rect(BX + BOARD - 260 + i * 136, 36, 124, 64)
            pygame.draw.rect(surf, BOARD_COLOR, rect, border_radius=10)
            img = self.small.render(name, True, DIM)
            surf.blit(img, img.get_rect(midtop=(rect.centerx, rect.y + 8)))
            img = self.font.render(str(value), True, WHITE)
            surf.blit(img, img.get_rect(midbottom=(rect.centerx, rect.bottom - 8)))

        hint = f"ARROWS OR SWIPE TO SLIDE   -   E: SHOW {'NUMBERS' if self.power_mode else 'POWERS'}"
        surf.blit(self.small.render(hint, True, DIM), (BX, 132))
        img = self.small.render(f"TOP TILE 2^{self.top}", True, DIM)
        surf.blit(img, img.get_rect(topright=(BX + BOARD, 132)))

    def draw_game_over(self, surf):
        shade = pygame.Surface((BOARD, BOARD), pygame.SRCALPHA)
        pygame.draw.rect(shade, (10, 8, 16, 190), shade.get_rect(), border_radius=14)
        surf.blit(shade, (BX, BY))
        cy = BY + BOARD // 2
        img = self.big.render("NO MORE MOVES", True, WHITE)
        surf.blit(img, img.get_rect(center=(W // 2, cy - 30)))
        img = self.font.render(f"FINAL SCORE {self.score}  -  PRESS ENTER", True, WHITE)
        surf.blit(img, img.get_rect(center=(W // 2, cy + 22)))


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("2-to-the-N")
    clock = pygame.time.Clock()
    game = Game()
    while True:
        dt = min(clock.tick(FPS) / 1000.0, 0.05)
        for e in pygame.event.get():
            if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
                report_score(max(game.best, game.score))
                pygame.quit()
                sys.exit()
            game.handle_event(e)
        game.update(dt)
        game.draw(screen)
        pygame.display.flip()


if __name__ == "__main__":
    main()
