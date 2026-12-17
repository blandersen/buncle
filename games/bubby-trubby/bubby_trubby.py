"""
Bubby Trubby - a bubble-popping arcade shooter in Python/pygame.

Controls:
    LEFT / RIGHT  (A / D)    move
    SPACE / UP  (W)          fire the spike line straight up
    P                        pause
    ENTER                    restart after game over
    ESC                      quit

Rules:
    You are a small tin robot with a spike launcher. A shot sends a line
    straight up from where you stand, and only one can be out at a time, so
    stand right under a bubble before you fire. A bubble the line touches pops
    and splits into two smaller, faster bubbles; the smallest ones pop for good.
    Clear every bubble before the clock runs out to finish the level.

    A bubble touching you, or the clock running out, costs a life and restarts
    the level from the beginning.
        giant 50    large 100    medium 150    small 200
    Clearing a level pays 20 points per second left on the clock.
    Extra life every 10,000 points.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Run:  python bubby_trubby.py
"""
import math
import random
import sys

import pygame

# ---------------------------------------------------------------- settings
W, H = 960, 660
FPS = 60
MAX_STEP = 1 / 240                   # s; physics substep

FX0, FX1, FY0, FLOOR = 24, 936, 24, 572    # field: left wall, right wall, ceiling, floor
FIELD_W = FX1 - FX0

GRAVITY = 900.0                      # px/s^2, bubbles only
# bubble sizes, indexed 0 giant .. 3 small
RADII = (46, 30, 18, 10)
BOUNCE_H = (300, 235, 170, 115)      # px a bubble's bottom rises above the floor after each bounce
SPEED_X = (95.0, 112.0, 130.0, 150.0)
POINTS = (50, 100, 150, 200)
COLORS = ((235, 70, 95), (245, 150, 50), (90, 200, 110), (80, 165, 245))
SPLIT_KICK = 0.55                    # children launch upward at this fraction of their bounce speed
POPS = tuple(2 ** (4 - s) - 1 for s in range(4))   # pops needed to clear one bubble of each size

PLAYER_SPEED = 270.0                 # px/s
PLAYER_HALF_W, PLAYER_H = 13, 50     # hitbox (the antenna and treads overhang it)
SPIKE_SPEED = 720.0                  # px/s
LIVES, MAX_LIVES = 3, 6
EXTRA_LIFE = 10_000

TIME_BASE, TIME_PER_POP = 20.0, 2.2  # s; level clock = base + per pop needed to clear it
TIME_BONUS = 20                      # points per second left at a clear
READY_TIME, DEAD_TIME, CLEAR_TIME = 1.6, 2.0, 2.8
SPEED_UP, SPEED_UP_MAX = 0.03, 1.35  # bubble x-speed factor gained per level past the hand-made ones

WHITE = (240, 240, 240)
DIM = (120, 120, 130)
BLACK = (0, 0, 0)
HUD_BG = (18, 18, 26)
WALL = (64, 60, 78)
ROBOT = (80, 195, 185)
SPIKE = (225, 225, 235)
# (top, bottom) background gradient, cycled by level
SKIES = [((40, 70, 120), (120, 170, 210)), ((70, 40, 100), (210, 120, 150)),
         ((20, 70, 70), (110, 190, 160)), ((90, 60, 30), (230, 180, 110)),
         ((25, 30, 60), (90, 100, 170))]

# Hand-made openers: (size, x as a fraction of the field width, direction).
# The player starts at the middle, so nothing begins over it.
LEVELS = [
    [(1, 0.25, 1)],
    [(0, 0.25, 1)],
    [(1, 0.18, 1), (1, 0.82, -1)],
    [(0, 0.2, 1), (2, 0.72, -1), (2, 0.84, -1)],
    [(2, x, d) for x, d in ((0.08, 1), (0.2, -1), (0.32, 1), (0.68, -1), (0.8, 1), (0.92, -1))],
    [(0, 0.15, 1), (0, 0.85, -1)],
    [(0, 0.82, -1), (1, 0.12, 1), (1, 0.3, -1)],
    [(0, 0.12, 1), (0, 0.3, -1), (0, 0.85, -1)],
]


def shade(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


def bounce_speed(size):
    return math.sqrt(2 * GRAVITY * BOUNCE_H[size])


def random_level(n):
    """Bubbles for a level past the hand-made ones: more pops to clear as n grows."""
    budget = min(30 + 6 * (n - len(LEVELS)), 75)
    specs = []
    while budget > 0 and len(specs) < 8:
        size = random.choice([s for s in range(4) if POPS[s] <= budget] or [3])
        budget -= POPS[size]
        for _ in range(40):
            # keep the starting column clear, and space bubbles out
            x = random.uniform(0.06, 0.94)
            if abs(x - 0.5) > 0.14 and all(abs(x - sx) > 0.08 for _, sx, _ in specs):
                break
        specs.append((size, x, random.choice((-1, 1))))
    return specs


# ---------------------------------------------------------------- objects
class Bubble:
    __slots__ = ("x", "y", "vx", "vy", "size", "r")

    def __init__(self, x, y, vx, vy, size):
        self.x, self.y, self.vx, self.vy, self.size = x, y, vx, vy, size
        self.r = RADII[size]


class Spike:
    """A line from the floor at x up to its tip; it vanishes at the ceiling or on a pop."""

    def __init__(self, x):
        self.x = x
        self.tip = float(FLOOR)


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 30)
        self.small = pygame.font.Font(None, 24)
        self.big = pygame.font.Font(None, 60)
        self.fire_req = False
        self.paused = False
        self.t = 0.0
        self.skies = [self.make_sky(top, bot) for top, bot in SKIES]
        self.best = self.score = 0     # best covers earlier games this session
        self.new_game()

    @staticmethod
    def make_sky(top, bot):
        surf = pygame.Surface((FIELD_W, FLOOR - FY0))
        h = surf.get_height()
        for y in range(h):
            f = y / (h - 1)
            surf.fill(tuple(int(a + (b - a) * f) for a, b in zip(top, bot)), (0, y, FIELD_W, 1))
        return surf

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.lives = LIVES
        self.next_life = EXTRA_LIFE
        self.level = 1
        self.particles, self.rings, self.popups = [], [], []
        self.start_level(new=True)

    def start_level(self, new):
        """Set the level up from its start; new=False replays the same layout after a death."""
        if new:
            n = self.level
            self.specs = LEVELS[n - 1] if n <= len(LEVELS) else random_level(n)
            self.speed_scale = min(1 + SPEED_UP * max(0, n - len(LEVELS)), SPEED_UP_MAX)
        self.bubbles = []
        for size, fx, d in self.specs:
            x = FX0 + fx * FIELD_W
            x = min(max(x, FX0 + RADII[size]), FX1 - RADII[size])
            # start at the top of a bounce, so each bubble falls into its normal arc
            self.bubbles.append(Bubble(x, FLOOR - RADII[size] - BOUNCE_H[size],
                                       d * SPEED_X[size] * self.speed_scale, 0.0, size))
        self.time_left = self.time_max = TIME_BASE + TIME_PER_POP * sum(POPS[s] for s, _, _ in self.specs)
        self.px = (FX0 + FX1) / 2
        self.face = 1
        self.walk = 0.0              # distance walked, drives the tread animation
        self.spike = None
        self.state, self.timer = "ready", READY_TIME
        self.message = ""
        self.fall = None             # (x, y, vy) of the knocked-out robot while state == "dead"

    # -- input
    def handle_event(self, e):
        if e.type == pygame.WINDOWFOCUSLOST and self.state != "gameover":
            self.paused = True
        elif e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_SPACE, pygame.K_UP, pygame.K_w):
                self.fire_req = True
            elif e.key == pygame.K_p and self.state != "gameover":
                self.paused = not self.paused
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.state == "gameover":
                self.new_game()

    # -- update
    def update(self, dt, keys):
        self.t += dt
        if self.paused:
            self.fire_req = False
            return
        self.update_effects(dt)
        if self.state == "play":
            steps = max(1, math.ceil(dt / MAX_STEP))
            for _ in range(steps):
                self.step(dt / steps, keys)
                if self.state != "play":
                    break
        else:
            if self.state in ("ready", "clear"):
                self.move_player(dt, keys)
            if self.state == "dead" and self.fall:
                x, y, vy = self.fall
                self.fall = (x, y + vy * dt, vy + 1400 * dt)
            if self.state != "gameover":
                self.timer -= dt
                if self.timer <= 0:
                    self.advance()
        self.fire_req = False

    def advance(self):
        if self.state == "ready":
            self.state = "play"
        elif self.state == "clear":
            self.level += 1
            self.start_level(new=True)
        elif self.state == "dead":
            if self.lives <= 0:
                self.state = "gameover"
            else:
                self.start_level(new=False)

    def move_player(self, h, keys):
        d = (keys[pygame.K_RIGHT] or keys[pygame.K_d]) - (keys[pygame.K_LEFT] or keys[pygame.K_a])
        if d:
            self.face = d
            x = min(max(self.px + d * PLAYER_SPEED * h, FX0 + PLAYER_HALF_W), FX1 - PLAYER_HALF_W)
            self.walk += abs(x - self.px)
            self.px = x

    def step(self, h, keys):
        self.move_player(h, keys)
        if self.fire_req and self.spike is None:
            self.spike = Spike(self.px)
            self.fire_req = False

        for b in self.bubbles:
            b.vy += GRAVITY * h
            b.x += b.vx * h
            b.y += b.vy * h
            if b.x < FX0 + b.r:
                b.x, b.vx = FX0 + b.r, abs(b.vx)
            elif b.x > FX1 - b.r:
                b.x, b.vx = FX1 - b.r, -abs(b.vx)
            if b.y > FLOOR - b.r:
                # Bounce at a fixed speed per size, so every bubble keeps its own arc height.
                b.y, b.vy = FLOOR - b.r, -bounce_speed(b.size)
            elif b.y < FY0 + b.r:
                b.y, b.vy = FY0 + b.r, abs(b.vy)

        if self.spike:
            self.spike.tip -= SPIKE_SPEED * h
            hit = self.spike_hit(self.spike)
            if hit:
                self.pop(hit)
                self.spike = None
            elif self.spike.tip <= FY0:
                self.spike = None

        if any(self.touches_player(b) for b in self.bubbles):
            self.die("OUCH!")
            return
        self.time_left -= h
        if not self.bubbles:
            bonus = TIME_BONUS * math.ceil(self.time_left)
            self.add_score(bonus)
            self.state, self.timer = "clear", CLEAR_TIME
            self.message = f"TIME BONUS +{bonus}"
            self.spike = None
        elif self.time_left <= 0:
            self.time_left = 0.0
            self.die("TIME UP")

    def spike_hit(self, s):
        for b in self.bubbles:
            cy = min(max(b.y, s.tip), FLOOR)      # closest point on the line to the centre
            if (b.x - s.x) ** 2 + (b.y - cy) ** 2 < b.r * b.r:
                return b
        return None

    def touches_player(self, b):
        x0, x1 = self.px - PLAYER_HALF_W, self.px + PLAYER_HALF_W
        y0 = FLOOR - PLAYER_H
        qx, qy = min(max(b.x, x0), x1), min(max(b.y, y0), FLOOR)
        return (b.x - qx) ** 2 + (b.y - qy) ** 2 < b.r * b.r

    def pop(self, b):
        self.bubbles.remove(b)
        self.add_score(POINTS[b.size])
        self.popups.append([f"+{POINTS[b.size]}", b.x, b.y, self.t])
        self.rings.append([b.x, b.y, b.r, self.t, COLORS[b.size]])
        for _ in range(6 + 2 * (4 - b.size)):
            a, sp = random.uniform(0, 2 * math.pi), random.uniform(80, 260)
            self.particles.append([b.x + math.cos(a) * b.r * 0.6, b.y + math.sin(a) * b.r * 0.6,
                                   math.cos(a) * sp, math.sin(a) * sp - 80,
                                   random.uniform(0.3, 0.6), COLORS[b.size]])
        size = b.size + 1
        if size > 3:
            return
        r, vx = RADII[size], SPEED_X[size] * self.speed_scale
        vy = -SPLIT_KICK * bounce_speed(size)
        for sgn in (-1, 1):
            x = min(max(b.x + sgn * r * 0.5, FX0 + r), FX1 - r)
            self.bubbles.append(Bubble(x, min(b.y, FLOOR - r), sgn * vx, vy, size))

    def die(self, message):
        self.lives -= 1
        self.state, self.timer = "dead", DEAD_TIME
        self.message = message
        self.spike = None
        self.fall = (self.px, float(FLOOR), -420.0)

    def add_score(self, pts):
        self.score += pts
        while self.score >= self.next_life:
            self.next_life += EXTRA_LIFE
            if self.lives < MAX_LIVES:
                self.lives += 1
                self.popups.append(["EXTRA LIFE", self.px, FLOOR - 80, self.t])

    def update_effects(self, dt):
        for p in self.particles:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[3] += 600 * dt
            p[4] -= dt
        self.particles = [p for p in self.particles if p[4] > 0]
        self.rings = [r for r in self.rings if self.t - r[3] < 0.3]
        self.popups = [p for p in self.popups if self.t - p[3] < 1.0]

    # -- drawing
    def draw(self, surf):
        surf.fill(HUD_BG)
        surf.blit(self.skies[(self.level - 1) % len(self.skies)], (FX0, FY0))
        self.draw_frame(surf)
        if self.spike:
            self.draw_spike(surf, self.spike)
        if self.state == "dead" and self.fall:
            x, y, _ = self.fall
            if y < H + 60:
                self.draw_robot(surf, x, y, upside_down=True)
        elif self.state != "gameover":
            self.draw_robot(surf, self.px, FLOOR)
        for b in self.bubbles:
            self.draw_bubble(surf, b)
        for x, y, r, t0, col in self.rings:
            k = (self.t - t0) / 0.3
            pygame.draw.circle(surf, shade(col, 1.3), (int(x), int(y)), int(r * (1 + 0.6 * k)), 2)
        for p in self.particles:
            pygame.draw.circle(surf, shade(p[5], 1.25), (int(p[0]), int(p[1])), 2)
        for text, x, y, t0 in self.popups:
            img = self.small.render(text, True, WHITE)
            surf.blit(img, img.get_rect(center=(int(x), int(y - 40 * (self.t - t0)))))
        self.draw_hud(surf)

    def draw_frame(self, surf):
        # ground strip below the floor, then side walls and ceiling as brick bands
        surf.fill((70, 56, 48), (FX0, FLOOR, FIELD_W, 10))
        for x in range(FX0, FX1, 24):
            surf.fill((90, 72, 60), (x + 1, FLOOR + 1, 22, 4))
        surf.fill(WALL, (0, 0, W, FY0))
        surf.fill(WALL, (0, 0, FX0, FLOOR + 10))
        surf.fill(WALL, (FX1, 0, W - FX1, FLOOR + 10))
        for y in range(0, FLOOR + 10, 16):
            off = 0 if (y // 16) % 2 else 12
            for x0, x1 in ((0, FX0), (FX1, W)):
                for x in range(x0 - off, x1, 24):
                    pygame.draw.line(surf, shade(WALL, 0.75), (max(x, x0), y), (min(x + 22, x1), y))
        surf.fill(HUD_BG, (0, FLOOR + 10, W, H - FLOOR - 10))

    def draw_bubble(self, surf, b):
        x, y, r = int(b.x), int(b.y), b.r
        col = COLORS[b.size]
        pygame.draw.circle(surf, shade(col, 0.6), (x, y), r)
        pygame.draw.circle(surf, col, (x - r // 8, y - r // 8), int(r * 0.85))
        hl = pygame.Rect(0, 0, max(3, int(r * 0.55)), max(2, int(r * 0.32)))
        hl.center = (x - int(r * 0.35), y - int(r * 0.45))
        pygame.draw.ellipse(surf, shade(col, 1.6), hl)
        pygame.draw.circle(surf, shade(col, 0.4), (x, y), r, 2)

    def draw_spike(self, surf, s):
        # zigzag line from the floor to a barbed tip
        x, tip = int(s.x), int(s.tip)
        pts, k = [], 0
        for y in range(FLOOR, tip + 8, -8):
            pts.append((x + (3 if k % 2 else -3), y))
            k += 1
        if len(pts) > 1:
            # dark outline under a light line, so it reads against every sky
            pygame.draw.lines(surf, (30, 30, 40), False, pts, 5)
            pygame.draw.lines(surf, SPIKE, False, pts, 2)
        head = [(x, tip - 7), (x - 7, tip + 9), (x + 7, tip + 9)]
        pygame.draw.polygon(surf, SPIKE, head)
        pygame.draw.polygon(surf, (30, 30, 40), head, 2)

    def draw_robot(self, surf, x, feet, upside_down=False):
        """Small tin robot standing with its treads on y = feet; upside_down when knocked out."""
        x = int(x)

        def rect(dx, dy, w, h):
            # box spanning dy..dy+h above the feet, or below them when upside down
            top = feet + dy if upside_down else feet - dy - h
            return pygame.Rect(x + dx, int(top), w, h)

        bob = 1 if self.state == "play" and int(self.walk / 10) % 2 else 0
        tread = rect(-17, 0, 34, 10)
        pygame.draw.rect(surf, (50, 50, 60), tread, border_radius=5)
        for i in range(4):
            wx = tread.x + 5 + ((i * 8 + int(self.walk * self.face * 0.4)) % 32)
            if wx < tread.right - 3:
                pygame.draw.circle(surf, (110, 110, 125), (wx, tread.centery), 2)
        body = rect(-14, 9 + bob, 28, 24)
        pygame.draw.rect(surf, ROBOT, body, border_radius=6)
        pygame.draw.rect(surf, shade(ROBOT, 0.6), body, 2, border_radius=6)
        pygame.draw.circle(surf, (250, 210, 80), body.center, 4)
        head = rect(-11, 33 + bob, 22, 16)
        pygame.draw.rect(surf, shade(ROBOT, 1.2), head, border_radius=5)
        visor = pygame.Rect(head.x + 3, head.y + 4, 16, 7)
        pygame.draw.rect(surf, (25, 30, 40), visor, border_radius=3)
        if upside_down:
            for ex in (visor.x + 4, visor.x + 12):
                pygame.draw.line(surf, WHITE, (ex - 2, visor.y + 1), (ex + 2, visor.y + 5))
                pygame.draw.line(surf, WHITE, (ex - 2, visor.y + 5), (ex + 2, visor.y + 1))
        else:
            for ex in (visor.x + 5, visor.x + 11):
                pygame.draw.circle(surf, (120, 240, 255), (ex + 2 * self.face, visor.centery), 2)
        # launcher barrel on top of the head; its tip glows while a shot is out
        barrel = rect(-3, 49 + bob, 6, 8)
        surf.fill((150, 150, 165), barrel)
        tip = (x, barrel.top if not upside_down else barrel.bottom)
        pygame.draw.circle(surf, (255, 90, 90) if self.spike else (200, 200, 210), tip, 3)

    def draw_hud(self, surf):
        def txt(s, x, y, col=WHITE, font=None, anchor="topleft"):
            img = (font or self.font).render(s, True, col)
            surf.blit(img, img.get_rect(**{anchor: (x, y)}))

        y = FLOOR + 26
        txt(f"SCORE  {self.score}", FX0, y)
        txt(f"LEVEL {self.level}", W // 2, y, anchor="midtop")
        txt("LIVES", FX1 - 24 * MAX_LIVES - 6, y, anchor="topright")
        for i in range(self.lives):
            cx = FX1 - 8 - 24 * i
            pygame.draw.rect(surf, ROBOT, (cx - 8, y, 16, 14), border_radius=4)
            surf.fill((25, 30, 40), (cx - 5, y + 4, 10, 4))

        # level clock as a shrinking bar
        bx, by, bw = FX0, y + 30, FIELD_W
        f = max(0.0, self.time_left / self.time_max)
        col = (240, 200, 80) if f > 0.25 or int(self.t * 6) % 2 else (240, 80, 70)
        pygame.draw.rect(surf, DIM, (bx, by, bw, 8), 1)
        surf.fill(col, (bx + 2, by + 2, int((bw - 4) * f), 4))

        def box(s, y, font):
            img = font.render(s, True, WHITE)
            rect = img.get_rect(center=(W // 2, y))
            frame = rect.inflate(24, 12)
            surf.fill(BLACK, frame)
            pygame.draw.rect(surf, WHITE, frame, 1)
            surf.blit(img, rect)

        mid = int(FLOOR * 0.42)
        if self.paused:
            box("PAUSED", mid, self.big)
            box("P TO RESUME  -  ESC TO QUIT", mid + 54, self.font)
        elif self.state == "ready":
            box(f"LEVEL {self.level}", mid, self.big)
            box("GET READY", mid + 54, self.font)
        elif self.state == "clear":
            box(f"LEVEL {self.level} CLEAR", mid, self.big)
            box(self.message, mid + 54, self.font)
        elif self.state == "dead":
            box(self.message, mid, self.big)
            if self.lives <= 0:
                box("OUT OF LIVES", mid + 54, self.font)
        elif self.state == "gameover":
            box("GAME OVER", mid, self.big)
            box(f"FINAL SCORE {self.score}  -  PRESS ENTER", mid + 54, self.font)


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Bubby Trubby")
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
