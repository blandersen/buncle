"""
Line Claim - a territory-claiming arcade game in Python/pygame.

Controls:
    ARROWS             move (along the edges, or drawing into open space)
    Z  or SPACE        fast draw  (blue fill, 1x points)
    X  or SHIFT        slow draw  (orange fill, 2x points)
    ENTER              continue / restart after game over
    ESC                quit

Rules:
    Hold a draw button and leave the edge to draw a line into open space.
    Reconnect with an edge to close it off: the side WITHOUT the swirling
    line-creature gets filled in. Claim 75% of the field to clear the level.
    Every percent beyond 75 is worth 1000 bonus points.

    You die if:
      * the line-creature touches the line you're drawing (or you),
      * a spark running along the edges catches you,
      * you stop mid-line too long and the fuse burns up your trail to you.

    From level 3 on there are two creatures. Wall them into separate
    regions for a big split bonus that ends the level instantly.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Install:  pip install pygame
Run:      python line_claim.py
"""
import math
import random
import sys
from collections import deque

import pygame

# ---------------------------------------------------------------- settings
W, H = 800, 620
CELL = 4
GW, GH = 160, 120                    # grid cells
OX, OY = (W - GW * CELL) // 2, 110   # field offset on screen
FPS = 60

PLAYER_FAST = 30.0      # cells/s
PLAYER_SLOW = 15.0
FUSE_DELAY = 0.4        # s of standing still before the fuse lights
FUSE_SPEED = 22.0       # cells/s
TARGET = 0.75
SPARK_INTERVAL = 12.0   # s between new sparks
CREATURE_MAX_LEN = 22.0
LIVES = 3

EMPTY, EDGE, TRAIL, FILL_FAST, FILL_SLOW = 0, 1, 2, 3, 4
COLORS = {
    EMPTY: (0, 0, 0),
    EDGE: (225, 225, 225),
    TRAIL: (255, 255, 120),
    FILL_FAST: (35, 70, 170),
    FILL_SLOW: (175, 80, 30),
}
WHITE = (235, 235, 235)
DIR_KEYS = {pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0),
            pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1)}


def to_screen(gx, gy):
    return OX + gx * CELL, OY + gy * CELL


# ---------------------------------------------------------------- creature
class Creature:
    """Two wandering endpoints joined by a line, leaving a fading trail."""

    def __init__(self, game, x, y, speed):
        self.game = game
        self.speed = speed
        self.p = [[x, y], [x + random.uniform(-6, 6), y + random.uniform(-6, 6)]]
        self.v = [self._rand_vel(), self._rand_vel()]
        self.history = deque(maxlen=9)
        self.hue = random.uniform(0, 360)
        self.hit_trail = False

    def _rand_vel(self):
        a = random.uniform(0, 2 * math.pi)
        return [math.cos(a) * self.speed, math.sin(a) * self.speed]

    def free(self, x, y):
        cx, cy = int(x), int(y)
        if not (0 <= cx < GW and 0 <= cy < GH):
            return False
        c = self.game.grid[cy * GW + cx]
        if c == TRAIL:
            self.hit_trail = True
        return c == EMPTY

    def update(self, dt):
        self.hit_trail = False
        for i in (0, 1):
            vx, vy = self.v[i]
            # wander: rotate velocity a bit, sometimes lurch somewhere new
            a = random.uniform(-4, 4) * dt
            vx, vy = vx * math.cos(a) - vy * math.sin(a), vx * math.sin(a) + vy * math.cos(a)
            if random.random() < 0.6 * dt:
                vx, vy = self._rand_vel()
            x, y = self.p[i]
            nx = x + vx * dt
            if not self.free(nx, y):
                vx, nx = -vx, x
            ny = y + vy * dt
            if not self.free(nx, ny):
                vy, ny = -vy, y
            self.p[i], self.v[i] = [nx, ny], [vx, vy]

        # keep the two ends loosely tethered
        (x1, y1), (x2, y2) = self.p
        d = math.hypot(x2 - x1, y2 - y1)
        if d > CREATURE_MAX_LEN:
            self.v[1] = [(x1 - x2) / d * self.speed, (y1 - y2) / d * self.speed]
        elif d < 3:
            self.v[1] = self._rand_vel()

        self.hue = (self.hue + 90 * dt) % 360
        self.history.append(((x1, y1), (x2, y2), self.hue))

    def samples(self):
        (x1, y1), (x2, y2) = self.p
        n = int(max(abs(x2 - x1), abs(y2 - y1)) * 2) + 1
        for i in range(n + 1):
            t = i / n
            yield x1 + (x2 - x1) * t, y1 + (y2 - y1) * t

    def draw(self, surf):
        for k, (a, b, hue) in enumerate(self.history):
            c = pygame.Color(0)
            c.hsva = (hue, 80, 40 + 60 * (k + 1) / len(self.history), 100)
            pygame.draw.line(surf, c, to_screen(*a), to_screen(*b), 2)


# ---------------------------------------------------------------- spark
class Spark:
    def __init__(self, x, y, d, speed):
        self.x, self.y, self.d = x, y, d
        self.hand = random.choice((-1, 1))
        self.speed = speed
        self.acc = 0.0

    def update(self, dt, grid):
        self.acc += self.speed * dt
        while self.acc >= 1:
            self.acc -= 1
            self.step(grid)

    def step(self, grid):
        dx, dy = self.d
        right, left = (-dy, dx), (dy, -dx)
        turns = [right, left] if self.hand > 0 else [left, right]
        if random.random() < 0.3:
            turns.reverse()
        for cx, cy in [(dx, dy)] + turns + [(-dx, -dy)]:
            nx, ny = self.x + cx, self.y + cy
            if 0 <= nx < GW and 0 <= ny < GH and grid[ny * GW + nx] == EDGE:
                self.x, self.y, self.d = nx, ny, (cx, cy)
                return

    def draw(self, surf, t):
        cx, cy = to_screen(self.x + 0.5, self.y + 0.5)
        r = 5 + 2 * math.sin(t * 30 + self.x)
        for k in range(4):
            a = t * 8 + k * math.pi / 4
            pygame.draw.line(surf, (255, 140, 60),
                             (cx - math.cos(a) * r, cy - math.sin(a) * r),
                             (cx + math.cos(a) * r, cy + math.sin(a) * r), 2)


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 26)
        self.big = pygame.font.Font(None, 52)
        self.field = pygame.Surface((GW, GH))
        self.dir_stack = []
        self.best = self.score = 0     # best covers earlier games this session
        self.new_game()

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.lives = LIVES
        self.level = 1
        self.start_level()

    def start_level(self):
        self.grid = bytearray(GW * GH)
        for x in range(GW):
            self.grid[x] = self.grid[(GH - 1) * GW + x] = EDGE
        for y in range(GH):
            self.grid[y * GW] = self.grid[y * GW + GW - 1] = EDGE
        self.repaint_all()
        self.pct = 0.0
        self.px, self.py = GW // 2, GH - 1
        self.drawing = False
        self.trail = []
        self.trail_slow = True
        self.acc = 0.0
        self.stall = 0.0
        self.fuse = 0.0
        qspeed = min(18 + 4 * self.level, 45)
        n_creatures = 2 if self.level >= 3 else 1
        self.creatures = [Creature(self, GW / 2 + random.uniform(-20, 20),
                          GH / 2 + random.uniform(-15, 15), qspeed)
                      for _ in range(n_creatures)]
        self.spark_speed = min(16 + 2 * self.level, 28)
        self.max_sparks = min(2 + self.level, 6)
        self.sparks = []
        self.spawn_sparks(2)
        self.spark_timer = SPARK_INTERVAL
        self.state = "playing"
        self.timer = 0.0
        self.message = ""
        self.t = 0.0

    # -- grid helpers
    def idx(self, x, y):
        return y * GW + x

    def paint(self, x, y):
        self.field.set_at((x, y), COLORS[self.grid[y * GW + x]])

    def repaint_all(self):
        pa = pygame.PixelArray(self.field)
        cmap = {k: self.field.map_rgb(v) for k, v in COLORS.items()}
        g = self.grid
        for y in range(GH):
            row = y * GW
            for x in range(GW):
                pa[x, y] = cmap[g[row + x]]
        del pa

    def nearest_edge(self, x, y):
        seen = {(x, y)}
        q = deque([(x, y)])
        while q:
            cx, cy = q.popleft()
            if self.grid[cy * GW + cx] == EDGE:
                return cx, cy
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (cx + dx, cy + dy)
                if 0 <= n[0] < GW and 0 <= n[1] < GH and n not in seen:
                    seen.add(n)
                    q.append(n)
        return x, y

    def spawn_sparks(self, n):
        # spawn at whichever end of the field is farther from the player
        sy = 0 if self.py > GH // 2 else GH - 1
        x, y = self.nearest_edge(GW // 2, sy)
        for k in range(n):
            self.sparks.append(Spark(x, y, (1, 0) if k % 2 == 0 else (-1, 0),
                                     self.spark_speed))

    # -- input
    def handle_event(self, e):
        if e.type == pygame.KEYDOWN:
            if e.key in DIR_KEYS:
                self.dir_stack.append(e.key)
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                if self.state == "gameover":
                    self.new_game()
                elif self.state == "clear":
                    self.timer = 0
        elif e.type == pygame.KEYUP and e.key in self.dir_stack:
            self.dir_stack = [k for k in self.dir_stack if k != e.key]

    def held_dir(self, keys):
        for k in reversed(self.dir_stack):
            if keys[k]:
                return DIR_KEYS[k]
        for k, d in DIR_KEYS.items():
            if keys[k]:
                return d
        return None

    # -- update
    def update(self, dt, keys):
        self.t += dt
        if self.state == "playing":
            self.update_player(dt, keys)
            if self.state != "playing":
                return
            for q in self.creatures:
                q.update(dt)
            for s in self.sparks:
                s.update(dt, self.grid)
            self.spark_timer -= dt
            if self.spark_timer <= 0 and len(self.sparks) < self.max_sparks:
                self.spawn_sparks(1)
                self.spark_timer = SPARK_INTERVAL
            self.check_deaths()
        elif self.state == "dying":
            self.timer -= dt
            if self.timer <= 0:
                self.respawn()
        elif self.state == "clear":
            self.timer -= dt
            if self.timer <= 0:
                self.level += 1
                self.start_level()

    def update_player(self, dt, keys):
        fast = keys[pygame.K_z] or keys[pygame.K_SPACE]
        slow = keys[pygame.K_x] or keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]
        draw_key = fast or slow
        slow_mode = slow and not fast
        speed = PLAYER_SLOW if (self.drawing and slow_mode) else PLAYER_FAST
        d = self.held_dir(keys)
        moved = False
        if d:
            self.acc += speed * dt
            while self.acc >= 1:
                self.acc -= 1
                if not self.step(d, draw_key, slow_mode):
                    self.acc = 0
                    break
                moved = True
                if self.state != "playing":
                    return
        else:
            self.acc = 0

        if self.drawing:
            if moved:
                self.stall, self.fuse = 0.0, 0.0
            else:
                self.stall += dt
                if self.stall > FUSE_DELAY:
                    self.fuse += FUSE_SPEED * dt
                    if self.fuse >= len(self.trail) - 1:
                        self.die("THE FUSE CAUGHT YOU")

    def step(self, d, draw_key, slow_mode):
        nx, ny = self.px + d[0], self.py + d[1]
        if not (0 <= nx < GW and 0 <= ny < GH):
            return False
        c = self.grid[ny * GW + nx]
        if not self.drawing:
            if c == EDGE:
                self.px, self.py = nx, ny
                return True
            if c == EMPTY and draw_key:
                self.drawing = True
                self.trail = [(self.px, self.py), (nx, ny)]
                self.trail_slow = slow_mode
                self.grid[ny * GW + nx] = TRAIL
                self.paint(nx, ny)
                self.px, self.py = nx, ny
                return True
            return False
        if not draw_key:
            return False
        if not slow_mode:
            self.trail_slow = False
        if c == EMPTY:
            self.grid[ny * GW + nx] = TRAIL
            self.paint(nx, ny)
            self.trail.append((nx, ny))
            self.px, self.py = nx, ny
            return True
        if c == EDGE:
            self.px, self.py = nx, ny
            self.close_trail()
            return True
        return False

    def close_trail(self):
        g = self.grid
        for x, y in self.trail[1:]:
            g[y * GW + x] = EDGE
        self.drawing = False
        self.trail = []
        self.stall = self.fuse = 0.0
        fill = FILL_SLOW if self.trail_slow else FILL_FAST

        # flood-fill open space from each creature; everything else gets claimed
        keep = bytearray(GW * GH)
        regions = 0
        for q in self.creatures:
            sx, sy = int(q.p[0][0]), int(q.p[0][1])
            s = sy * GW + sx
            if g[s] != EMPTY or keep[s]:
                continue
            regions += 1
            keep[s] = 1
            stack = [s]
            while stack:
                i = stack.pop()
                x = i % GW
                for n in (i - GW, i + GW, i - 1 if x > 0 else -1, i + 1 if x < GW - 1 else -1):
                    if 0 <= n < GW * GH and not keep[n] and g[n] == EMPTY:
                        keep[n] = 1
                        stack.append(n)

        claimed = 0
        if regions:
            for i in range(GW * GH):
                if g[i] == EMPTY and not keep[i]:
                    g[i] = fill
                    claimed += 1

        # edges that no longer border open space become solid
        for y in range(GH):
            for x in range(GW):
                i = y * GW + x
                if g[i] != EDGE:
                    continue
                open_nb = False
                for yy in range(max(0, y - 1), min(GH, y + 2)):
                    for xx in range(max(0, x - 1), min(GW, x + 2)):
                        if g[yy * GW + xx] == EMPTY:
                            open_nb = True
                if not open_nb:
                    g[i] = fill
        self.repaint_all()

        self.score += claimed * (2 if self.trail_slow else 1) // 2
        interior = (GW - 2) * (GH - 2)
        self.pct = 1 - g.count(EMPTY) / interior

        # anything now stranded off the edge network gets nudged back on
        if g[self.py * GW + self.px] != EDGE:
            self.px, self.py = self.nearest_edge(self.px, self.py)
        for s in self.sparks:
            if g[s.y * GW + s.x] != EDGE:
                s.x, s.y = self.nearest_edge(s.x, s.y)
        for q in self.creatures:
            for k in (0, 1):
                cx, cy = int(q.p[k][0]), int(q.p[k][1])
                if g[cy * GW + cx] != EMPTY:
                    q.p[k] = list(q.p[1 - k])

        if len(self.creatures) > 1 and regions > 1:
            bonus = 5000 * self.level
            self.score += bonus
            self.level_clear(f"SPLIT!  +{bonus}")
        elif self.pct >= TARGET:
            bonus = int((self.pct - TARGET) * 100) * 1000
            self.score += bonus
            self.level_clear(f"{int(self.pct * 100)}% CLAIMED  +{bonus} BONUS")

    def level_clear(self, msg):
        self.state = "clear"
        self.message = msg
        self.timer = 3.5

    def check_deaths(self):
        for s in self.sparks:
            if abs(s.x - self.px) + abs(s.y - self.py) <= 1:
                self.die("A SPARK GOT YOU")
                return
        if not self.drawing:
            return
        for q in self.creatures:
            if q.hit_trail:
                self.die("THE LINE WAS CUT")
                return
            for x, y in q.samples():
                cx, cy = min(GW - 1, max(0, int(x))), min(GH - 1, max(0, int(y)))
                if self.grid[cy * GW + cx] == TRAIL:
                    self.die("THE LINE WAS CUT")
                    return

    def die(self, msg):
        self.state = "dying"
        self.message = msg
        self.timer = 1.6
        self.lives -= 1

    def respawn(self):
        if self.trail:
            for x, y in self.trail[1:]:
                self.grid[y * GW + x] = EMPTY
                self.paint(x, y)
            self.px, self.py = self.trail[0]
        self.drawing = False
        self.trail = []
        self.stall = self.fuse = 0.0
        if self.lives <= 0:
            self.state = "gameover"
            return
        n = len(self.sparks)
        self.sparks = []
        self.spawn_sparks(n)
        self.spark_timer = SPARK_INTERVAL
        self.state = "playing"

    # -- drawing
    def draw(self, surf):
        surf.fill((0, 0, 0))
        surf.blit(pygame.transform.scale(self.field, (GW * CELL, GH * CELL)), (OX, OY))
        for q in self.creatures:
            q.draw(surf)
        for s in self.sparks:
            s.draw(surf, self.t)

        # fuse
        if self.drawing and self.fuse > 0 and len(self.trail) > 1:
            i = min(int(self.fuse), len(self.trail) - 1)
            fx, fy = self.trail[i]
            cx, cy = to_screen(fx + 0.5, fy + 0.5)
            pygame.draw.circle(surf, (255, 80, 40), (cx, cy), 4 + int(self.t * 20) % 3)

        # player marker (diamond)
        if self.state != "dying" or int(self.t * 10) % 2:
            cx, cy = to_screen(self.px + 0.5, self.py + 0.5)
            col = (255, 60, 60) if self.drawing else (255, 255, 255)
            pygame.draw.polygon(surf, col, [(cx, cy - 7), (cx + 7, cy), (cx, cy + 7), (cx - 7, cy)], 2)

        self.draw_hud(surf)

    def draw_hud(self, surf):
        def txt(s, x, y, font=None, col=WHITE):
            surf.blit((font or self.font).render(s, True, col), (x, y))

        txt(f"SCORE  {self.score}", OX, 20)
        txt(f"LEVEL  {self.level}", OX, 46)
        txt("LIVES  " + "\u25c6 " * self.lives, OX, 72)
        pct = int(self.pct * 100)
        txt(f"CLAIMED  {pct}%   (TARGET {int(TARGET * 100)}%)", W - OX - 270, 20)
        txt("FAST  Z / SPACE", W - OX - 270, 46, col=(120, 150, 255))
        txt("SLOW  X / SHIFT  (2x)", W - OX - 270, 72, col=(255, 150, 90))

        # progress bar
        bx, by, bw = OX + 220, 30, 200
        pygame.draw.rect(surf, WHITE, (bx, by, bw, 12), 1)
        pygame.draw.rect(surf, (80, 200, 120), (bx + 2, by + 2, int((bw - 4) * min(1, self.pct / TARGET)), 8))

        def center(s, y, font):
            img = font.render(s, True, WHITE)
            box = img.get_rect(center=(W // 2, y)).inflate(24, 12)
            pygame.draw.rect(surf, (0, 0, 0), box)
            pygame.draw.rect(surf, WHITE, box, 1)
            surf.blit(img, img.get_rect(center=(W // 2, y)))

        if self.state == "dying":
            center(self.message, OY + GH * CELL // 2, self.big)
        elif self.state == "clear":
            center(f"LEVEL {self.level} CLEAR", OY + GH * CELL // 2 - 30, self.big)
            center(self.message, OY + GH * CELL // 2 + 25, self.font)
        elif self.state == "gameover":
            center("GAME OVER", OY + GH * CELL // 2 - 30, self.big)
            center(f"FINAL SCORE {self.score}  -  PRESS ENTER", OY + GH * CELL // 2 + 25, self.font)


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Line Claim")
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
        game.update(dt, pygame.key.get_pressed())
        game.draw(screen)
        pygame.display.flip()


if __name__ == "__main__":
    main()
