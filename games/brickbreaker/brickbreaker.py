"""
Brick Bash - a brick-breaker arcade game in Python/pygame.

Controls:
    MOUSE  or  LEFT / RIGHT  (A / D)   move the paddle
    SPACE  or  CLICK                   launch the ball
    P                                  pause
    ENTER                              skip level-clear screen / restart after game over
    ESC                                quit

Rules:
    Break every brick to clear the level. Silver bricks take 2 hits, gold take 3,
    and steel never breaks (it doesn't count toward clearing). Where the ball
    meets the paddle sets its angle: the middle sends it straight up, the ends
    send it out wide. The ball speeds up with every brick it hits.

    Bricks broken before the ball returns to the paddle build a combo
    multiplier, up to x4.

    Broken bricks sometimes drop a capsule. Catch it with the paddle:
        W  wide paddle      M  multi-ball      S  slow ball
        C  catch            F  fireball        +  extra life

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Run:  python brickbreaker.py
"""
import math
import random
import sys
from collections import deque

import pygame

# ---------------------------------------------------------------- settings
W, H = 800, 640
FPS = 60

FX0, FX1, FY0 = 22, 778, 64          # left wall, right wall, ceiling; the bottom is open
COLS, ROWS = 14, 12
CELL_W, CELL_H = 54, 24
BRICK_W, BRICK_H = CELL_W - 2, CELL_H - 2    # 2 px gaps, far narrower than the ball
BRICK_TOP = FY0 + 50

PADDLE_Y, PADDLE_H, PADDLE_W = H - 50, 14, 96
WIDE_SCALE = 1.6
PADDLE_KEY_SPEED = 680.0             # px/s
BALL_R = 7
BOUNCE_MAX = math.radians(62)        # deflection from vertical at the paddle ends
MIN_ANGLE = math.radians(16)         # minimum angle off horizontal, so the ball can't skim forever
STEEL_JITTER = 0.08                  # rad; random turn off steel breaks repeating bounce loops

SPEED_START, SPEED_PER_LEVEL, SPEED_START_MAX = 380.0, 20.0, 600.0   # px/s
SPEED_GAIN = 2.5                     # px/s added per brick hit
SPEED_RAMP = 1.45                    # top speed = level start speed * this
MAX_BALLS = 8
LIVES, MAX_LIVES = 3, 5

POWER_CHANCE = 0.14                  # per broken brick
MAX_CAPSULES = 3
CAPSULE_W, CAPSULE_H, CAPSULE_FALL = 34, 14, 150.0
POWER_TIME = 20.0                    # s, wide and catch
FIRE_TIME = 8.0
CATCH_HOLD = 2.5                     # s before a caught ball launches itself

MSG_Y = 440                          # message boxes sit below the brick rows
WHITE = (235, 235, 235)
DIM = (110, 110, 110)
BLACK = (0, 0, 0)
WALL = (70, 74, 84)
PADDLE_COLOR = (200, 205, 215)
ROW_COLORS = [(230, 70, 70), (240, 140, 50), (235, 205, 60), (110, 200, 80),
              (60, 185, 190), (70, 125, 235), (150, 95, 225), (225, 90, 170)]
TOUGH = {2: (185, 190, 200), 3: (215, 170, 55)}   # silver, gold
STEEL = (90, 96, 108)
BRICK_POINTS = {1: 50, 2: 100, 3: 200}

# kind: (capsule label, name, color, drop weight)
POWERS = {
    "wide":  ("W", "WIDE PADDLE", (90, 210, 110), 3.0),
    "multi": ("M", "MULTI-BALL", (80, 140, 245), 3.0),
    "slow":  ("S", "SLOW BALL", (70, 200, 210), 2.0),
    "catch": ("C", "CATCH", (235, 200, 60), 2.0),
    "fire":  ("F", "FIREBALL", (240, 90, 50), 2.0),
    "life":  ("+", "EXTRA LIFE", (235, 110, 180), 0.6),
}

# One string per brick row, COLS characters each.
# 1 = one hit (colored by row), 2 = silver, 3 = gold, # = steel, . = empty.
# Every breakable brick must be reachable by the ball.
LEVELS = [
    ("WARM UP", [
        "11111111111111",
        "11111111111111",
        "11111111111111",
        "11111111111111",
        "11111111111111",
    ]),
    ("ARCH", [
        "..2222222222..",
        ".211111111112.",
        "21111111111112",
        "2111.1111.1112",
        "2111.1111.1112",
        "21111111111112",
        ".2..........2.",
    ]),
    ("DIAMOND", [
        "......22......",
        ".....2112.....",
        "....211112....",
        "...21111112...",
        "..2111331112..",
        "...21111112...",
        "....211112....",
        ".....2112.....",
        "......22......",
    ]),
    ("GATES", [
        "33333333333333",
        "21111111111112",
        "21111111111112",
        "##..######..##",
        "11111111111111",
        "22222222222222",
    ]),
    ("CHECKER", [
        "2.2.2.2.2.2.2.",
        ".2.2.2.2.2.2.2",
        "1.1.1.1.1.1.1.",
        ".1.1.1.1.1.1.1",
        "3.3.3.3.3.3.3.",
        ".1.1.1.1.1.1.1",
        "1.1.1.1.1.1.1.",
    ]),
    ("VAULT", [
        "..3333333333..",
        "..#11111111#..",
        "..#12222221#..",
        "..#12333321#..",
        "..#12222221#..",
        "..#11111111#..",
        "..####..####..",
        "11111111111111",
    ]),
]
for _name, _rows in LEVELS:
    assert len(_rows) <= ROWS and all(len(r) == COLS for r in _rows), f"bad layout: {_name}"


def shade(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


# ---------------------------------------------------------------- objects
class Brick:
    __slots__ = ("rect", "x0", "y0", "x1", "y1", "hp", "max_hp", "color", "flash_until", "cracks")

    def __init__(self, col, row, ch):
        self.rect = pygame.Rect(FX0 + col * CELL_W + 1, BRICK_TOP + row * CELL_H + 1,
                                BRICK_W, BRICK_H)
        self.x0, self.y0, self.x1, self.y1 = (float(v) for v in (self.rect.left, self.rect.top,
                                                                 self.rect.right, self.rect.bottom))
        if ch == "#":
            self.hp = self.max_hp = 0            # 0 marks steel
            self.color = STEEL
        else:
            self.hp = self.max_hp = int(ch)
            self.color = ROW_COLORS[row % len(ROW_COLORS)] if ch == "1" else TOUGH[self.max_hp]
        self.flash_until = 0.0
        # one jagged top-to-bottom crack per hit taken, drawn on damaged tough bricks
        self.cracks = []
        for _ in range(max(0, self.max_hp - 1)):
            x = random.uniform(self.x0 + 8, self.x1 - 8)
            self.cracks.append([(x + random.uniform(-5, 5), self.y0 + k * BRICK_H / 3)
                                for k in range(4)])

    @property
    def steel(self):
        return self.max_hp == 0


class Ball:
    def __init__(self, speed, x=0.0, y=0.0):
        self.x, self.y = x, y
        self.vx, self.vy = 0.0, -speed
        self.speed = speed
        self.stuck = None    # offset along the paddle (-1..1) while held on it, else None
        self.hold = None     # s until a caught ball launches itself; None waits for the player
        self.trail = deque(maxlen=8)

    def aim(self, dx, dy):
        """Move along (dx, dy) at self.speed, kept at least MIN_ANGLE off horizontal."""
        n = math.hypot(dx, dy)
        dx, dy = (dx / n, dy / n) if n > 1e-12 else (0.0, -1.0)
        lo = math.sin(MIN_ANGLE)
        if abs(dy) < lo:
            dy = math.copysign(lo, dy)
            dx = math.copysign(math.sqrt(1 - lo * lo), dx)
        self.vx, self.vy = dx * self.speed, dy * self.speed


class Capsule:
    def __init__(self, x, y, kind):
        self.x, self.y, self.kind = x, y, kind

    def rect(self):
        return pygame.Rect(int(self.x - CAPSULE_W / 2), int(self.y - CAPSULE_H / 2),
                           CAPSULE_W, CAPSULE_H)


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 26)
        self.small = pygame.font.Font(None, 22)
        self.big = pygame.font.Font(None, 52)
        self.mouse_x = None      # last mouse x; None while the keyboard is steering
        self.launch_req = False
        self.paused = False
        self.t = 0.0
        self.best = self.score = 0     # best covers earlier games this session
        self.new_game()

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.lives = LIVES
        self.level = 1
        self.start_level()

    def start_level(self):
        self.level_name, rows = LEVELS[(self.level - 1) % len(LEVELS)]
        self.grid = [[None] * COLS for _ in range(ROWS)]
        self.breakable = 0
        for r, line in enumerate(rows):
            for c, ch in enumerate(line):
                if ch != ".":
                    br = Brick(c, r, ch)
                    self.grid[r][c] = br
                    self.breakable += not br.steel
        self.speed_start = min(SPEED_START + SPEED_PER_LEVEL * (self.level - 1), SPEED_START_MAX)
        self.speed_max = self.speed_start * SPEED_RAMP
        self.px, self.pw = (FX0 + FX1) / 2, float(PADDLE_W)
        self.particles = []
        self.popup = None        # (text, color, time it disappears)
        self.state = "play"
        self.timer = 0.0
        self.message = ""
        self.serve()

    def serve(self):
        """Fresh ball held on the paddle; power-ups and combo reset."""
        self.wide = self.catch = self.fire = 0.0
        self.capsules = []
        self.combo = 0
        b = Ball(self.speed_start)
        b.stuck = random.uniform(-0.3, 0.3)
        self.balls = [b]
        self.place_stuck(b)

    # -- input
    def handle_event(self, e):
        if e.type == pygame.MOUSEMOTION:
            self.mouse_x = e.pos[0]
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.launch_req = True
        elif e.type == pygame.WINDOWFOCUSLOST and self.state == "play":
            self.paused = True
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_SPACE:
                self.launch_req = True
            elif e.key == pygame.K_p and self.state == "play":
                self.paused = not self.paused
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                if self.state == "gameover":
                    self.new_game()
                elif self.state == "clear":
                    self.timer = 0.0

    # -- update
    def update(self, dt, keys):
        self.t += dt
        if self.paused:
            self.launch_req = False
            return
        self.update_particles(dt)
        if self.state != "gameover":
            self.move_paddle(dt, keys)
        if self.state == "play":
            self.update_play(dt)
        elif self.state in ("lost", "clear"):
            self.timer -= dt
            if self.timer <= 0:
                if self.state == "clear":
                    self.level += 1
                    self.start_level()
                elif self.lives <= 0:
                    self.state = "gameover"
                else:
                    self.serve()
                    self.state = "play"
        self.launch_req = False

    def move_paddle(self, dt, keys):
        d = (keys[pygame.K_RIGHT] or keys[pygame.K_d]) - (keys[pygame.K_LEFT] or keys[pygame.K_a])
        if d:
            self.mouse_x = None
            self.px += d * PADDLE_KEY_SPEED * dt
        elif self.mouse_x is not None:
            self.px = self.mouse_x
        target = PADDLE_W * (WIDE_SCALE if self.wide > 0 else 1.0)
        self.pw += (target - self.pw) * min(1.0, 12 * dt)
        half = self.pw / 2
        self.px = min(max(self.px, FX0 + half), FX1 - half)

    def update_play(self, dt):
        self.wide = max(0.0, self.wide - dt)
        self.catch = max(0.0, self.catch - dt)
        self.fire = max(0.0, self.fire - dt)

        for b in self.balls:
            if b.stuck is not None:
                if b.hold is not None:
                    b.hold -= dt
                if self.launch_req or (b.hold is not None and b.hold <= 0):
                    self.launch(b)
                else:
                    self.place_stuck(b)
            else:
                self.move_ball(b, dt)
            b.trail.append((b.x, b.y))
        self.balls = [b for b in self.balls if b.y - BALL_R < H]
        self.update_capsules(dt)

        if self.breakable == 0:
            bonus = 1000 * self.level
            self.score += bonus
            self.state, self.timer = "clear", 3.0
            self.message = f"+{bonus} BONUS"
            self.balls, self.capsules = [], []
        elif not self.balls:
            self.lives -= 1
            self.state, self.timer = "lost", 1.5
            self.wide = self.catch = self.fire = 0.0
            self.capsules = []

    def place_stuck(self, b):
        b.x = self.px + b.stuck * self.pw / 2
        b.y = PADDLE_Y - BALL_R

    def launch(self, b):
        a = b.stuck * BOUNCE_MAX
        b.stuck = b.hold = None
        b.aim(math.sin(a), -math.cos(a))

    # -- ball physics
    def move_ball(self, b, dt):
        # substeps of at most half a radius, so the ball can't tunnel through bricks or the paddle
        steps = max(1, math.ceil(b.speed * dt / (0.5 * BALL_R)))
        h = dt / steps
        for _ in range(steps):
            b.x += b.vx * h
            b.y += b.vy * h
            self.collide_walls(b)
            self.collide_bricks(b)
            if self.collide_paddle(b) and b.stuck is not None:
                return

    def collide_walls(self, b):
        if b.x < FX0 + BALL_R:
            b.x, b.vx = FX0 + BALL_R, abs(b.vx)
        elif b.x > FX1 - BALL_R:
            b.x, b.vx = FX1 - BALL_R, -abs(b.vx)
        if b.y < FY0 + BALL_R:
            b.y, b.vy = FY0 + BALL_R, abs(b.vy)

    def collide_bricks(self, b):
        r = BALL_R
        c0 = max(0, int((b.x - r - FX0) // CELL_W))
        c1 = min(COLS - 1, int((b.x + r - FX0) // CELL_W))
        r0 = max(0, int((b.y - r - BRICK_TOP) // CELL_H))
        r1 = min(ROWS - 1, int((b.y + r - BRICK_TOP) // CELL_H))
        nx = ny = push = 0.0
        hits = []
        steel_hit = False
        for row in range(r0, r1 + 1):
            for col in range(c0, c1 + 1):
                br = self.grid[row][col]
                if br is None:
                    continue
                # contact normal points from the closest point on the brick to the ball centre
                qx = min(max(b.x, br.x0), br.x1)
                qy = min(max(b.y, br.y0), br.y1)
                dx, dy = b.x - qx, b.y - qy
                d2 = dx * dx + dy * dy
                if d2 >= r * r:
                    continue
                if self.fire > 0 and not br.steel:
                    self.break_brick(br, row, col)
                    continue
                if d2 > 1e-12:
                    d = math.sqrt(d2)
                    ux, uy, pen = dx / d, dy / d, r - d
                else:
                    # centre inside the brick: leave through the nearest face
                    depth, ux, uy = min((b.x - br.x0, -1.0, 0.0), (br.x1 - b.x, 1.0, 0.0),
                                        (b.y - br.y0, 0.0, -1.0), (br.y1 - b.y, 0.0, 1.0))
                    pen = depth + r
                if b.vx * ux + b.vy * uy >= 0:
                    continue                     # already separating
                hits.append((br, row, col))
                steel_hit |= br.steel
                nx, ny, push = nx + ux, ny + uy, max(push, pen)
        if not hits:
            return

        # Reflect once about the summed normal: two bricks touched at a seam act as one flat face.
        n = math.hypot(nx, ny)
        if n < 1e-9:
            b.vx, b.vy = -b.vx, -b.vy
        else:
            ux, uy = nx / n, ny / n
            dot = b.vx * ux + b.vy * uy
            if dot < 0:
                b.vx, b.vy = b.vx - 2 * dot * ux, b.vy - 2 * dot * uy
            b.x, b.y = b.x + ux * push, b.y + uy * push
        for br, row, col in hits:
            self.hit_brick(br, row, col, b)
        if steel_hit:
            a = random.uniform(-STEEL_JITTER, STEEL_JITTER)
            c, s = math.cos(a), math.sin(a)
            b.vx, b.vy = b.vx * c - b.vy * s, b.vx * s + b.vy * c
        b.aim(b.vx, b.vy)

    def collide_paddle(self, b):
        """Bounce off the paddle top; True on contact. Angle depends only on where it lands."""
        if b.vy <= 0 or not (PADDLE_Y - BALL_R <= b.y <= PADDLE_Y + PADDLE_H / 2):
            return False
        half = self.pw / 2
        dx = max(self.px - half - b.x, 0.0, b.x - self.px - half)
        dy = max(PADDLE_Y - b.y, 0.0)
        if dx * dx + dy * dy > BALL_R * BALL_R:
            return False
        self.combo = 0
        offset = max(-1.0, min(1.0, (b.x - self.px) / half))
        if self.catch > 0:
            b.stuck, b.hold = offset, CATCH_HOLD
            self.place_stuck(b)
        else:
            b.y = PADDLE_Y - BALL_R
            a = offset * BOUNCE_MAX
            b.aim(math.sin(a), -math.cos(a))
        return True

    # -- bricks, scoring, power-ups
    def multiplier(self):
        return min(1 + self.combo // 4, 4)

    def hit_brick(self, br, row, col, ball):
        br.flash_until = self.t + 0.08
        if br.steel:
            return
        ball.speed = min(ball.speed + SPEED_GAIN, self.speed_max)
        br.hp -= 1
        if br.hp > 0:
            self.score += 10
        else:
            self.break_brick(br, row, col)

    def break_brick(self, br, row, col):
        self.grid[row][col] = None
        self.breakable -= 1
        self.score += BRICK_POINTS[br.max_hp] * self.multiplier()
        self.combo += 1
        self.burst(br)
        if len(self.capsules) < MAX_CAPSULES and random.random() < POWER_CHANCE:
            kinds = list(POWERS)
            kind = random.choices(kinds, [POWERS[k][3] for k in kinds])[0]
            self.capsules.append(Capsule(br.rect.centerx, br.rect.centery, kind))

    def update_capsules(self, dt):
        paddle = self.paddle_rect()
        keep = []
        for c in self.capsules:
            c.y += CAPSULE_FALL * dt
            if c.rect().colliderect(paddle):
                self.apply_power(c.kind)
            elif c.y - CAPSULE_H / 2 < H:
                keep.append(c)
        self.capsules = keep

    def apply_power(self, kind):
        _, name, color, _ = POWERS[kind]
        self.score += 50
        self.popup = (name, color, self.t + 1.2)
        if kind == "wide":
            self.wide = POWER_TIME
        elif kind == "catch":
            self.catch = POWER_TIME
        elif kind == "fire":
            self.fire = FIRE_TIME
        elif kind == "life":
            self.lives = min(self.lives + 1, MAX_LIVES)
        elif kind == "slow":
            for b in self.balls:
                b.speed = self.speed_start
                if b.stuck is None:
                    b.aim(b.vx, b.vy)
        elif kind == "multi":
            self.split_balls()

    def split_balls(self):
        """Each moving ball spawns two copies turned +-20 degrees, up to MAX_BALLS."""
        moving = [b for b in self.balls if b.stuck is None]
        if not moving:
            for b in self.balls:
                self.launch(b)
            moving = list(self.balls)
        for b in moving:
            for rot in (-0.35, 0.35):
                if len(self.balls) >= MAX_BALLS:
                    return
                c, s = math.cos(rot), math.sin(rot)
                nb = Ball(b.speed, b.x, b.y)
                nb.aim(b.vx * c - b.vy * s, b.vx * s + b.vy * c)
                self.balls.append(nb)

    def burst(self, br):
        cx, cy = br.rect.center
        for _ in range(10):
            a, s = random.uniform(0, 2 * math.pi), random.uniform(60, 240)
            self.particles.append([cx + random.uniform(-20, 20), cy + random.uniform(-6, 6),
                                   math.cos(a) * s, math.sin(a) * s - 60,
                                   random.uniform(0.35, 0.7), br.color])

    def update_particles(self, dt):
        for p in self.particles:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[3] += 700 * dt
            p[4] -= dt
        self.particles = [p for p in self.particles if p[4] > 0]

    def paddle_rect(self):
        return pygame.Rect(int(self.px - self.pw / 2), PADDLE_Y, int(self.pw), PADDLE_H)

    # -- drawing
    def draw(self, surf):
        surf.fill(BLACK)
        surf.fill(WALL, (FX0 - 6, FY0 - 6, 6, H))
        surf.fill(WALL, (FX1, FY0 - 6, 6, H))
        surf.fill(WALL, (FX0 - 6, FY0 - 6, FX1 - FX0 + 12, 6))

        for row in self.grid:
            for br in row:
                if br:
                    self.draw_brick(surf, br)
        for p in self.particles:
            surf.fill(p[5], (int(p[0]), int(p[1]), 3, 3))
        for c in self.capsules:
            self.draw_capsule(surf, c)
        self.draw_paddle(surf)
        for b in self.balls:
            self.draw_ball(surf, b)
        self.draw_hud(surf)

    def draw_brick(self, surf, br):
        r = br.rect
        if self.t < br.flash_until:
            surf.fill(WHITE, r)
            return
        col = br.color if br.max_hp < 2 else shade(br.color, 0.55 + 0.45 * br.hp / br.max_hp)
        surf.fill(col, r)
        surf.fill(shade(col, 1.3), (r.x, r.y, r.w, 3))
        surf.fill(shade(col, 0.6), (r.x, r.bottom - 3, r.w, 3))
        if br.steel:
            for x in (r.x + 7, r.right - 8):
                pygame.draw.circle(surf, (150, 156, 168), (x, r.centery), 2)
        for crack in br.cracks[:br.max_hp - br.hp]:
            pygame.draw.lines(surf, shade(col, 0.4), False, crack, 2)

    def draw_capsule(self, surf, c):
        r = c.rect()
        label, _, color, _ = POWERS[c.kind]
        pygame.draw.rect(surf, color, r, border_radius=7)
        pygame.draw.rect(surf, WHITE, r, 1, border_radius=7)
        img = self.small.render(label, True, BLACK)
        surf.blit(img, img.get_rect(center=r.center))

    def draw_paddle(self, surf):
        if self.state == "gameover":
            return
        r = self.paddle_rect()
        col = POWERS["catch"][2] if self.catch > 0 else PADDLE_COLOR
        pygame.draw.rect(surf, col, r, border_radius=7)
        surf.fill(shade(col, 1.25), (r.x + 7, r.y + 2, r.w - 14, 2))

    def draw_ball(self, surf, b):
        fire = self.fire > 0
        n = len(b.trail)
        for k, (x, y) in enumerate(b.trail):
            f = (k + 1) / n
            col = shade((255, 140, 40) if fire else (120, 120, 130), 0.25 + 0.5 * f)
            pygame.draw.circle(surf, col, (int(x), int(y)), max(1, int(BALL_R * f * 0.8)))
        col = (255, 190, 80) if fire else WHITE
        pygame.draw.circle(surf, col, (int(b.x), int(b.y)), BALL_R)

    def draw_hud(self, surf):
        def txt(s, x, y, col=WHITE, font=None, anchor="topleft"):
            img = (font or self.font).render(s, True, col)
            surf.blit(img, img.get_rect(**{anchor: (x, y)}))

        txt(f"SCORE  {self.score}", FX0, 12)
        txt(f"LEVEL {self.level}  {self.level_name}", W // 2, 12, anchor="midtop")
        txt("LIVES", FX1 - 34 * min(self.lives, MAX_LIVES) - 8, 12, anchor="topright")
        for i in range(self.lives):
            surf.fill(PADDLE_COLOR, (FX1 - 28 - 34 * i, 16, 26, 7))

        # active timed power-ups, blinking in their last 3 s
        x = FX0
        for kind, left in (("wide", self.wide), ("catch", self.catch), ("fire", self.fire)):
            if left > 0 and (left > 3 or int(self.t * 6) % 2):
                _, name, color, _ = POWERS[kind]
                s = f"{name} {math.ceil(left)}"
                txt(s, x, 38, color, self.small)
                x += self.small.size(s)[0] + 24
        if self.state == "play" and self.multiplier() > 1:
            txt(f"COMBO x{self.multiplier()}", FX1, 38, (255, 220, 90), self.small, "topright")

        def box(s, y, font):
            img = font.render(s, True, WHITE)
            rect = img.get_rect(center=(W // 2, y))
            frame = rect.inflate(24, 12)
            surf.fill(BLACK, frame)
            pygame.draw.rect(surf, WHITE, frame, 1)
            surf.blit(img, rect)

        if self.popup and self.t < self.popup[2]:
            txt(self.popup[0], int(self.px), PADDLE_Y - 34, self.popup[1], self.font, "midbottom")
        if self.paused:
            box("PAUSED", MSG_Y - 25, self.big)
            box("P TO RESUME  -  ESC TO QUIT", MSG_Y + 28, self.font)
        elif self.state == "play" and any(b.stuck is not None and b.hold is None for b in self.balls):
            txt("SPACE / CLICK TO LAUNCH", W // 2, MSG_Y + 40, DIM, anchor="center")
        elif self.state == "lost":
            box("BALL LOST" if self.lives > 0 else "OUT OF BALLS", MSG_Y, self.big)
        elif self.state == "clear":
            box(f"LEVEL {self.level} CLEAR", MSG_Y - 25, self.big)
            box(self.message, MSG_Y + 28, self.font)
        elif self.state == "gameover":
            box("GAME OVER", MSG_Y - 25, self.big)
            box(f"FINAL SCORE {self.score}  -  PRESS ENTER", MSG_Y + 28, self.font)


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Brick Bash")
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
        game.update(dt, pygame.key.get_pressed())
        game.draw(screen)
        pygame.display.flip()


if __name__ == "__main__":
    main()
