"""
Flaming Finger - a steady-hand maze race in Python/pygame.

Controls:
    MOUSE / TOUCH        press and hold on the green start pad, then trace to the gold goal
    P                    pause (not while tracing)
    ENTER                restart after game over
    ESC                  quit

Rules:
    Each level is a fresh random maze with glowing walls, and its clock starts
    the moment the maze appears. Press down on the start pad and drag your
    flame through the corridors to the goal pad without letting go. Dead ends
    are allowed; just back out of them. Touching a wall, lifting off, or
    running out of time costs a life and deals a new maze at the same level.
    Each level narrows the corridors and allows less time per cell of the
    solution path.

    A clear scores 200 x level, plus 20 x level per second left on the clock.
    Extra life every 5 levels.

    A trackpad works if you keep the click held down while dragging (or use
    three-finger drag). On a touchscreen, your finger is the mouse.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Run:  python flaming_finger.py
"""
import math
import random
import sys
from collections import deque

import pygame

# ---------------------------------------------------------------- settings
W, H = 900, 700
FPS = 60
MX0, MY0, MW, MH = 24, 96, 852, 584  # area the maze is centred in

PITCH_START, PITCH_STEP, PITCH_MIN = 84, 4, 40     # px per maze cell, shrinking each level
WALL_HALF = 3                        # drawn wall half-thickness, px
FINGER_R = 4                         # radius of the flame's hit circle, px
REACH = WALL_HALF + FINGER_R         # finger centre must stay this far from wall centrelines
SWEEP_STEP = 2.0                     # px between collision samples along a drag; < 2 * REACH
PAD_MAX = 18                         # px, largest start/goal pad radius
GLOW_PAD = 24                        # px of margin around the maze image for the glow

TIME_BASE = 4.0                                    # s
SPC_START, SPC_DECAY, SPC_MIN = 0.8, 0.92, 0.32    # s allowed per solution-path cell
LEVEL_POINTS, TIME_POINTS = 200, 20                # both multiplied by the level
LIVES, MAX_LIVES, LIFE_EVERY = 3, 5, 5
FAIL_TIME, CLEAR_TIME = 1.8, 2.2
SHAKE_TIME = 0.35
MAX_PARTICLES = 900

WHITE = (240, 240, 240)
DIM = (120, 120, 135)
BG = (7, 7, 13)
COOL = (70, 200, 255)                # wall glow with plenty of time
HOT = (255, 55, 70)                  # wall glow as the clock runs out
START_COLOR = (80, 235, 120)
GOAL_COLOR = (255, 205, 70)

# particle palettes, hottest (newest) first
FIRE = [(255, 250, 225), (255, 225, 130), (255, 165, 45), (240, 95, 20), (160, 40, 12), (70, 16, 6)]
SPARK = [(255, 255, 255), (190, 240, 255), (90, 200, 255), (40, 110, 200), (20, 50, 110)]
GOLD = [(255, 255, 220), (255, 230, 120), (255, 190, 50), (200, 120, 20), (90, 50, 10)]
SMOKE = [(150, 150, 160), (110, 110, 120), (75, 75, 85), (45, 45, 55)]


def mix(a, b, f):
    return tuple(int(x + (y - x) * f) for x, y in zip(a, b))


# ---------------------------------------------------------------- maze
def make_maze(cols, rows):
    """Perfect maze by depth-first carving: long winding corridors and few dead ends.

    Returns (east, south); east[r][c] is True where a wall stands between cell (r, c)
    and (r, c+1), south[r][c] likewise for (r+1, c). The outer edge is always walled.
    """
    east = [[True] * cols for _ in range(rows)]
    south = [[True] * cols for _ in range(rows)]
    seen = [[False] * cols for _ in range(rows)]
    r, c = random.randrange(rows), random.randrange(cols)
    seen[r][c] = True
    stack = [(r, c)]
    while stack:
        r, c = stack[-1]
        nbrs = [(r + dr, c + dc) for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0))
                if 0 <= r + dr < rows and 0 <= c + dc < cols and not seen[r + dr][c + dc]]
        if not nbrs:
            stack.pop()
            continue
        nr, nc = random.choice(nbrs)
        if nr == r:
            east[r][min(c, nc)] = False
        else:
            south[min(r, nr)][c] = False
        seen[nr][nc] = True
        stack.append((nr, nc))
    return east, south


class Maze:
    def __init__(self, pitch):
        self.p = pitch
        self.cols, self.rows = MW // pitch, MH // pitch
        self.ox = MX0 + (MW - self.cols * pitch) // 2
        self.oy = MY0 + (MH - self.rows * pitch) // 2
        self.east, self.south = make_maze(self.cols, self.rows)
        self.start = (random.randrange(self.rows), 0)
        self.goal = (random.randrange(self.rows), self.cols - 1)
        self.steps = self.path_length()
        self.pad_r = min(PAD_MAX, pitch / 2 - REACH - 2)

    def neighbours(self, r, c):
        if c + 1 < self.cols and not self.east[r][c]:
            yield r, c + 1
        if r + 1 < self.rows and not self.south[r][c]:
            yield r + 1, c
        if c > 0 and not self.east[r][c - 1]:
            yield r, c - 1
        if r > 0 and not self.south[r - 1][c]:
            yield r - 1, c

    def path_length(self):
        """Cells stepped through on the only route from start to goal (BFS)."""
        dist = {self.start: 0}
        q = deque([self.start])
        while q:
            cell = q.popleft()
            if cell == self.goal:
                return dist[cell]
            for n in self.neighbours(*cell):
                if n not in dist:
                    dist[n] = dist[cell] + 1
                    q.append(n)
        raise RuntimeError("maze is not connected")

    def center(self, cell):
        r, c = cell
        return self.ox + (c + 0.5) * self.p, self.oy + (r + 0.5) * self.p

    def blocked(self, x, y):
        """True if a finger centred at (x, y) touches a wall (or is outside the maze)."""
        p = self.p
        u, v = x - self.ox, y - self.oy
        if not (REACH <= u <= self.cols * p - REACH and REACH <= v <= self.rows * p - REACH):
            return True
        c, r = int(u // p), int(v // p)
        lu, lv = u - c * p, v - r * p
        west, east = lu < REACH, lu > p - REACH
        north, south = lv < REACH, lv > p - REACH
        if (west or east) and (north or south):
            # Lattice corner. In a perfect maze every corner touches at least one wall,
            # so the post is always solid.
            return True
        # the outer-edge test above keeps these indices inside the grid
        return bool((west and self.east[r][c - 1]) or (east and self.east[r][c])
                    or (north and self.south[r - 1][c]) or (south and self.south[r][c]))

    def on_pad(self, cell, x, y):
        cx, cy = self.center(cell)
        return (x - cx) ** 2 + (y - cy) ** 2 <= self.pad_r ** 2

    def wall_rects(self):
        """Wall segments as rects in image coordinates (offset by GLOW_PAD), posts included."""
        p, g, wh = self.p, GLOW_PAD, WALL_HALF
        rects = [pygame.Rect(g - wh, g - wh, self.cols * p + 2 * wh, 2 * wh),     # top edge
                 pygame.Rect(g - wh, g - wh, 2 * wh, self.rows * p + 2 * wh)]     # left edge
        for r in range(self.rows):
            for c in range(self.cols):
                if self.east[r][c]:
                    rects.append(pygame.Rect(g + (c + 1) * p - wh, g + r * p - wh, 2 * wh, p + 2 * wh))
                if self.south[r][c]:
                    rects.append(pygame.Rect(g + c * p - wh, g + (r + 1) * p - wh, p + 2 * wh, 2 * wh))
        return rects

    def render(self):
        """Grayscale image of the walls with a blurred halo; tinted and added to the screen."""
        size = (self.cols * self.p + 2 * GLOW_PAD, self.rows * self.p + 2 * GLOW_PAD)
        core = pygame.Surface(size)
        for rect in self.wall_rects():
            core.fill(WHITE, rect)
        img = pygame.Surface(size)
        # Two blur widths from down-then-up smoothscaling, weighted and summed under the core.
        for div, gain in ((4, 200), (10, 160)):
            small = pygame.transform.smoothscale(core, (size[0] // div, size[1] // div))
            halo = pygame.transform.smoothscale(small, size)
            halo.fill((gain, gain, gain), special_flags=pygame.BLEND_RGB_MULT)
            img.blit(halo, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        img.blit(core, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        hot_core = core.copy()           # whitens the wall cores whatever the tint
        hot_core.fill((55, 55, 55), special_flags=pygame.BLEND_RGB_MULT)
        return img, hot_core


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 30)
        self.small = pygame.font.Font(None, 22)
        self.big = pygame.font.Font(None, 60)
        self.blobs = {}
        self.cursor = None           # last known pointer position
        self.paused = False
        self.t = 0.0
        self.best = self.score = 0   # best covers earlier games this session
        self.new_game()

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.lives = LIVES
        self.level = 1
        self.particles = []
        self.deal()

    def deal(self):
        """A fresh maze for the current level, with the clock starting now."""
        pitch = max(PITCH_MIN, PITCH_START - PITCH_STEP * (self.level - 1))
        self.maze = Maze(pitch)
        self.wall_img, self.wall_core = self.maze.render()
        self.tinted = self.wall_img.copy()
        spc = max(SPC_MIN, SPC_START * SPC_DECAY ** (self.level - 1))
        self.time_max = self.time_left = TIME_BASE + spc * self.maze.steps
        self.finger = None           # traced position while the button is held
        self.state, self.timer = "ready", 0.0
        self.message = self.sub = ""
        self.shake = 0.0
        self.nudge = 0.0             # time the "start on the pad" hint flashes until

    # -- input
    def handle_event(self, e):
        if e.type == pygame.WINDOWFOCUSLOST:
            if self.state == "trace":
                self.fail("LIFTED OFF")
            elif self.state == "ready":
                self.paused = True
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_p and self.state in ("ready", "fail", "clear"):
                self.paused = not self.paused
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.state == "gameover":
                self.new_game()
        elif self.paused:
            return
        elif e.type == pygame.MOUSEMOTION:
            self.cursor = e.pos
            if self.state == "trace":
                if not e.buttons[0]:     # released somewhere we never got the button-up
                    self.fail("LIFTED OFF")
                else:
                    self.drag_to(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.cursor = e.pos
            if self.state == "ready":
                if self.maze.on_pad(self.maze.start, *e.pos):
                    self.state, self.finger = "trace", e.pos
                else:
                    self.nudge = self.t + 1.2
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.state == "trace":
            self.drag_to(e.pos)
            if self.state == "trace":
                self.fail("LIFTED OFF")

    def drag_to(self, pos):
        """Move the finger to pos in small steps, stopping at the first wall or the goal."""
        (x0, y0), (x1, y1) = self.finger, pos
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / SWEEP_STEP))
        for k in range(1, n + 1):
            x, y = x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n
            if self.maze.blocked(x, y):
                self.finger = (x, y)
                self.fail("ZAPPED!", spark_at=(x, y))
                return
            if self.maze.on_pad(self.maze.goal, x, y):
                self.finger = (x, y)
                self.clear()
                return
            if k % 2 == 0:
                self.flame(x, y)
        self.finger = pos

    # -- outcomes
    def fail(self, message, spark_at=None):
        self.lives -= 1
        self.state, self.timer = "fail", FAIL_TIME
        self.message = message
        self.sub = "OUT OF LIVES" if self.lives <= 0 else f"{self.lives} {'LIFE' if self.lives == 1 else 'LIVES'} LEFT"
        x, y = spark_at or self.finger or self.maze.center(self.maze.start)
        if spark_at:
            self.burst(x, y, SPARK, 50, 80, 420, 0.25, 0.7)
            self.shake = SHAKE_TIME
        else:
            self.burst(x, y, SMOKE, 24, 20, 90, 0.5, 1.0, rise=60)
        self.finger = None

    def clear(self):
        pts = self.level * (LEVEL_POINTS + TIME_POINTS * math.ceil(self.time_left))
        self.score += pts
        self.best = max(self.best, self.score)
        self.message = f"MAZE {self.level} CLEAR"
        self.sub = f"+{pts}"
        if self.level % LIFE_EVERY == 0 and self.lives < MAX_LIVES:
            self.lives += 1
            self.sub += "   EXTRA LIFE"
        self.state, self.timer = "clear", CLEAR_TIME
        self.burst(*self.maze.center(self.maze.goal), GOLD, 70, 60, 360, 0.4, 1.0)
        self.finger = None

    # -- update
    def update(self, dt):
        self.t += dt
        if self.paused:
            return
        self.shake = max(0.0, self.shake - dt)
        if self.state == "trace" and not pygame.mouse.get_pressed()[0]:
            self.fail("LIFTED OFF")
        if self.state in ("ready", "trace"):
            self.time_left -= dt
            if self.time_left <= 0:
                self.time_left = 0.0
                self.fail("TIME UP")
        elif self.state in ("fail", "clear"):
            self.timer -= dt
            if self.timer <= 0:
                if self.state == "clear":
                    self.level += 1
                    self.deal()
                elif self.lives <= 0:
                    self.state = "gameover"
                else:
                    self.deal()
        # flame at the fingertip, or a faint ember on the idle pointer
        if self.state == "trace":
            for _ in range(3):
                self.flame(*self.finger)
        elif self.cursor and self.state == "ready" and random.random() < 0.3:
            self.flame(*self.cursor, small=True)
        self.update_particles(dt)

    # -- particles: [x, y, vx, vy, life, max_life, radius, palette]
    def flame(self, x, y, small=False):
        life = random.uniform(0.3, 0.65) * (0.6 if small else 1.0)
        self.particles.append([x + random.uniform(-3, 3), y + random.uniform(-3, 3),
                               random.uniform(-30, 30), random.uniform(-150, -50),
                               life, life, random.uniform(2, 4) if small else random.uniform(5, 11), FIRE])

    def burst(self, x, y, palette, n, smin, smax, lmin, lmax, rise=0.0):
        for _ in range(n):
            a, sp = random.uniform(0, 2 * math.pi), random.uniform(smin, smax)
            life = random.uniform(lmin, lmax)
            self.particles.append([x, y, math.cos(a) * sp, math.sin(a) * sp - rise,
                                   life, life, random.uniform(2, 6), palette])

    def update_particles(self, dt):
        k = math.exp(-2.5 * dt)
        for p in self.particles:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[2] *= k
            p[3] = p[3] * k - 40 * dt     # hot gas drifts upward
            p[4] -= dt
        self.particles = [p for p in self.particles if p[4] > 0][-MAX_PARTICLES:]

    def blob(self, color, r):
        """Soft round sprite with a bright centre, cached; drawn with additive blending."""
        key = (color, r)
        img = self.blobs.get(key)
        if img is None:
            img = pygame.Surface((2 * r + 1, 2 * r + 1))
            for i in range(r, 0, -1):
                f = (1 - (i - 1) / r) ** 1.6
                pygame.draw.circle(img, tuple(int(c * f) for c in color), (r, r), i)
            self.blobs[key] = img
        return img

    # -- drawing
    def draw(self, surf):
        surf.fill(BG)
        if not self.paused and self.state != "gameover":
            ox = oy = 0
            if self.shake > 0:
                amp = 8 * self.shake / SHAKE_TIME
                ox, oy = random.uniform(-amp, amp), random.uniform(-amp, amp)
            self.draw_maze(surf, ox, oy)
        for p in self.particles:
            age = 1 - p[4] / p[5]
            pal = p[7]
            col = pal[min(len(pal) - 1, int(age * len(pal)))]
            r = max(1, int(p[6] * (1 - 0.6 * age)))
            img = self.blob(col, r)
            surf.blit(img, (int(p[0]) - r, int(p[1]) - r), special_flags=pygame.BLEND_RGB_ADD)
        self.draw_pointer(surf)
        self.draw_hud(surf)

    def draw_maze(self, surf, ox, oy):
        f = self.time_left / self.time_max if self.time_max else 0.0
        heat = 0.0 if f > 0.5 else (0.5 - f) / 0.5
        if self.state == "fail" and self.message == "TIME UP":
            heat = 1.0
        rate = 3 + 9 * heat                                  # the glow pulses faster as time runs out
        pulse = 0.8 + 0.2 * math.sin(self.t * rate)
        tint = tuple(int(c * pulse) for c in mix(COOL, HOT, heat))
        self.tinted.blit(self.wall_img, (0, 0))
        self.tinted.fill(tint, special_flags=pygame.BLEND_RGB_MULT)
        x, y = self.maze.ox - GLOW_PAD + ox, self.maze.oy - GLOW_PAD + oy
        surf.blit(self.tinted, (x, y), special_flags=pygame.BLEND_RGB_ADD)
        surf.blit(self.wall_core, (x, y), special_flags=pygame.BLEND_RGB_ADD)

        m = self.maze
        for cell, color, label in ((m.start, START_COLOR, "START"), (m.goal, GOAL_COLOR, "GOAL")):
            cx, cy = m.center(cell)
            cx, cy = int(cx + ox), int(cy + oy)
            glow = 0.55 + 0.45 * math.sin(self.t * 4) if (cell == m.start) == (self.state == "ready") else 0.7
            glow = round(glow * 12) / 12     # few distinct colors, so the blob cache stays small
            r = int(m.pad_r)
            surf.blit(self.blob(tuple(int(c * 0.6 * glow) for c in color), r + 10),
                      (cx - r - 10, cy - r - 10), special_flags=pygame.BLEND_RGB_ADD)
            pygame.draw.circle(surf, tuple(int(c * 0.35) for c in color), (cx, cy), r)
            pygame.draw.circle(surf, color, (cx, cy), r, 2)
            if m.p >= 64:
                img = self.small.render(label, True, color)
                surf.blit(img, img.get_rect(midbottom=(cx, cy - r - 4)))

    def draw_pointer(self, surf):
        if self.state == "trace" and self.finger:
            x, y = int(self.finger[0]), int(self.finger[1])
            surf.blit(self.blob((255, 240, 200), FINGER_R + 6), (x - FINGER_R - 6, y - FINGER_R - 6),
                      special_flags=pygame.BLEND_RGB_ADD)
            pygame.draw.circle(surf, WHITE, (x, y), FINGER_R, 1)
        elif self.cursor and pygame.mouse.get_focused():
            pygame.draw.circle(surf, (255, 170, 80), self.cursor, FINGER_R + 1, 1)

    def draw_hud(self, surf):
        def txt(s, x, y, col=WHITE, font=None, anchor="topleft"):
            img = (font or self.font).render(s, True, col)
            surf.blit(img, img.get_rect(**{anchor: (x, y)}))

        txt(f"SCORE  {self.score}", MX0, 16)
        txt(f"LEVEL {self.level}", W // 2, 16, anchor="midtop")
        txt("LIVES", MX0 + MW - 24 * MAX_LIVES - 10, 16, anchor="topright")
        for i in range(self.lives):
            x = MX0 + MW - 24 * MAX_LIVES + 12 + 24 * i
            surf.blit(self.blob((255, 170, 60), 11), (x - 11, 14), special_flags=pygame.BLEND_RGB_ADD)
            pygame.draw.circle(surf, (255, 230, 170), (x, 25), 3)

        # the shrinking clock
        f = self.time_left / self.time_max if self.time_max else 0.0
        bx, by, bw, bh = MX0, 50, MW, 10
        col = mix(COOL, HOT, 0.0 if f > 0.5 else (0.5 - f) / 0.5)
        pygame.draw.rect(surf, DIM, (bx, by, bw, bh), 1)
        surf.fill(col, (bx + 2, by + 2, int((bw - 4) * f), bh - 4))
        txt(f"{self.time_left:4.1f} s", bx + bw, by + bh + 6, col, self.small, "topright")

        hint = ""
        if self.state == "ready":
            hint = "PRESS AND HOLD ON THE GREEN PAD" if self.t >= self.nudge else "START ON THE GREEN PAD"
        elif self.state == "trace":
            hint = "DON'T LET GO - REACH THE GOLD PAD"
        if hint:
            txt(hint, W // 2, by + bh + 6, DIM if self.t >= self.nudge else START_COLOR,
                self.small, "midtop")

        def box(s, y, font):
            img = font.render(s, True, WHITE)
            rect = img.get_rect(center=(W // 2, y))
            frame = rect.inflate(24, 12)
            surf.fill((0, 0, 0), frame)
            pygame.draw.rect(surf, WHITE, frame, 1)
            surf.blit(img, rect)

        mid = MY0 + MH // 2 - 30
        if self.paused:
            box("PAUSED", mid, self.big)
            box("P TO RESUME  -  ESC TO QUIT", mid + 54, self.font)
        elif self.state in ("fail", "clear"):
            box(self.message, mid, self.big)
            box(self.sub, mid + 54, self.font)
        elif self.state == "gameover":
            box("GAME OVER", mid, self.big)
            box(f"FINAL SCORE {self.score}  -  PRESS ENTER", mid + 54, self.font)


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Flaming Finger")
    pygame.mouse.set_visible(False)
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
