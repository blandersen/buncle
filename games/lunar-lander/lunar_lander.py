"""
Lunar Lander - a vector-style arcade lander game in Python/pygame.

Controls:
    LEFT / RIGHT   rotate the lander
    UP             fire the descent engine
    SPACE          continue after a landing/crash, restart after game over
    ESC            quit

Rules:
    Land gently on a flat pad. Narrow pads pay more (x2, x3, x5).
    Perfect landing  = 50 x multiplier (+50 fuel bonus)
    Hard landing     = 15 x multiplier
    Crashing costs 150 fuel. The game ends when you run out of fuel.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Install:  pip install pygame
Run:      python lunar_lander.py
"""
import bisect
import math
import random
import sys

import pygame

# ---------------------------------------------------------------- settings
W, H = 1024, 768
FPS = 60

GRAVITY = 16.0          # px/s^2 (downward)
THRUST = 42.0           # px/s^2 at full engine
ROT_SPEED = 120.0       # deg/s
FUEL_START = 1000.0
FUEL_RATE = 18.0        # fuel units per second of thrust
CRASH_FUEL_PENALTY = 150
PERFECT_FUEL_BONUS = 50

SAFE_VY = 20.0          # max descent speed for a perfect landing
HARD_VY = 40.0          # max descent speed for a survivable landing
SAFE_VX = 15.0          # max sideways drift
SAFE_ANGLE = 8.0        # max tilt in degrees

ZOOM_IN_ALT, ZOOM_OUT_ALT, ZOOM = 100, 150, 2.5

WHITE = (235, 235, 235)
DIM = (110, 110, 110)
BLACK = (0, 0, 0)

# Lander drawn in local coords (y down, origin at body center).
LANDER_SHAPE = [
    # cabin (octagon)
    ([(math.cos(math.radians(22.5 + 45 * i)) * 8,
       -4 + math.sin(math.radians(22.5 + 45 * i)) * 8) for i in range(8)], True),
    # descent stage
    ([(-9, 4), (9, 4), (9, 9), (-9, 9)], True),
    # legs and feet
    ([(-7, 9), (-12, 15)], False),
    ([(7, 9), (12, 15)], False),
    ([(-15, 15), (-9, 15)], False),
    ([(9, 15), (15, 15)], False),
    # engine bell
    ([(-3, 9), (-5, 13), (5, 13), (3, 9)], False),
]
COLLIDE_POINTS = [(-12, 15), (12, 15), (0, -12), (-9, 4), (9, 4),
                  (-8, -4), (8, -4)]
FOOT_Y = 15


def rotate(px, py, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return px * c - py * s, px * s + py * c


# ---------------------------------------------------------------- terrain
def generate_terrain():
    """Random jagged moonscape with four flat landing pads; wraps at edges."""
    mults = [2, 2, 3, 5]
    random.shuffle(mults)
    pad_width = {2: 80, 3: 55, 5: 38}
    specs = []
    for r, m in enumerate(mults):
        lo = r * W / 4 + 30
        hi = (r + 1) * W / 4 - pad_width[m] - 30
        specs.append((random.uniform(lo, hi), pad_width[m], m))

    y0 = random.uniform(H * 0.6, H * 0.85)
    points, pads = [(0.0, y0)], []
    x, y, i = 0.0, y0, 0
    while x < W:
        nx = x + random.uniform(10, 26)
        if i < len(specs) and nx >= specs[i][0]:
            px, pw, m = specs[i]
            y = min(max(y + random.uniform(-25, 25), H * 0.45), H * 0.9)
            points.append((px, y))
            points.append((px + pw, y))
            pads.append((px, px + pw, y, m))
            x, i = px + pw, i + 1
            continue
        if nx >= W:
            points.append((float(W), y0))   # match the left edge for wrapping
            break
        jag = 70 if random.random() < 0.25 else 30
        y = min(max(y + random.uniform(-jag, jag), H * 0.45), H * 0.92)
        points.append((nx, y))
        x = nx
    return points, pads


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 26)
        self.big = pygame.font.Font(None, 48)
        self.stars = [(random.randint(0, W), random.randint(0, H // 2))
                      for _ in range(80)]
        self.best = self.score = 0     # best covers earlier games this session
        self.reset()

    def reset(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.fuel = FUEL_START
        self.time = 0.0
        self.new_round()

    def new_round(self):
        self.points, self.pads = generate_terrain()
        self.xs = [p[0] for p in self.points]
        self.x = random.uniform(100, W - 100)
        self.y = 60.0
        self.vx = random.choice([-1, 1]) * random.uniform(20, 40)
        self.vy = 0.0
        self.angle = 0.0
        self.thrusting = False
        self.state = "flying"
        self.message = ""
        self.timer = 0.0
        self.debris = []
        self.zoomed = False

    # -- geometry helpers
    def ground_y(self, x):
        x %= W
        j = max(1, min(bisect.bisect_right(self.xs, x), len(self.xs) - 1))
        (x1, y1), (x2, y2) = self.points[j - 1], self.points[j]
        t = 0 if x2 == x1 else (x - x1) / (x2 - x1)
        return y1 + t * (y2 - y1)

    def world_point(self, px, py):
        rx, ry = rotate(px, py, self.angle)
        return self.x + rx, self.y + ry

    def altitude(self):
        return self.ground_y(self.x) - (self.y + FOOT_Y)

    def pad_under(self, xa, xb):
        xa, xb = xa % W, xb % W
        for pad in self.pads:
            if pad[0] <= xa <= pad[1] and pad[0] <= xb <= pad[1]:
                return pad
        return None

    # -- update
    def update(self, dt, keys):
        if self.state == "flying":
            if keys[pygame.K_LEFT]:
                self.angle -= ROT_SPEED * dt
            if keys[pygame.K_RIGHT]:
                self.angle += ROT_SPEED * dt
            self.angle = (self.angle + 180) % 360 - 180

            self.thrusting = keys[pygame.K_UP] and self.fuel > 0
            ax, ay = 0.0, GRAVITY
            if self.thrusting:
                a = math.radians(self.angle)
                ax += THRUST * math.sin(a)
                ay -= THRUST * math.cos(a)
                self.fuel = max(0.0, self.fuel - FUEL_RATE * dt)

            self.vx += ax * dt
            self.vy += ay * dt
            self.x = (self.x + self.vx * dt) % W
            self.y += self.vy * dt
            if self.y < -40:
                self.y, self.vy = -40, max(self.vy, 0)
            self.time += dt
            self.check_contact()
        else:
            self.thrusting = False
            self.timer -= dt
            for d in self.debris:
                if d["rest"]:
                    continue
                d["vy"] += GRAVITY * dt
                d["x"] = (d["x"] + d["vx"] * dt) % W
                d["y"] += d["vy"] * dt
                d["ang"] += d["spin"] * dt
                if d["y"] >= self.ground_y(d["x"]):
                    d["y"] = self.ground_y(d["x"])
                    d["rest"] = True

        alt = self.altitude()
        if not self.zoomed and alt < ZOOM_IN_ALT:
            self.zoomed = True
        elif self.zoomed and alt > ZOOM_OUT_ALT:
            self.zoomed = False

    def check_contact(self):
        hit = any(wy >= self.ground_y(wx)
                  for wx, wy in (self.world_point(*p) for p in COLLIDE_POINTS))
        if not hit:
            return
        lf = self.world_point(-12, FOOT_Y)
        rf = self.world_point(12, FOOT_Y)
        pad = self.pad_under(lf[0], rf[0])
        ok = (pad and abs(self.angle) <= SAFE_ANGLE
              and abs(self.vx) <= SAFE_VX and self.vy <= HARD_VY)
        if ok:
            mult = pad[3]
            if self.vy <= SAFE_VY:
                pts = 50 * mult
                self.fuel += PERFECT_FUEL_BONUS
                self.message = f"PERFECT LANDING   +{pts}   +{PERFECT_FUEL_BONUS} FUEL"
            else:
                pts = 15 * mult
                self.message = f"HARD LANDING   +{pts}"
            self.score += pts
            self.angle, self.vx, self.vy = 0.0, 0.0, 0.0
            self.y = pad[2] - FOOT_Y
            self.state = "landed"
        else:
            self.explode()
            self.fuel = max(0.0, self.fuel - CRASH_FUEL_PENALTY)
            self.message = f"LANDER DESTROYED   -{CRASH_FUEL_PENALTY} FUEL"
            self.state = "crashed"
        self.timer = 4.0

    def explode(self):
        for pts, closed in LANDER_SHAPE:
            seq = pts + [pts[0]] if closed else pts
            for (x1, y1), (x2, y2) in zip(seq, seq[1:]):
                cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                wx, wy = self.world_point(cx, cy)
                hx, hy = rotate((x2 - x1) / 2, (y2 - y1) / 2, self.angle)
                ang = math.degrees(math.atan2(hy, hx))
                self.debris.append({
                    "x": wx, "y": wy, "half": math.hypot(hx, hy), "ang": ang,
                    "vx": self.vx * 0.3 + random.uniform(-60, 60),
                    "vy": min(self.vy, 0) * 0.3 - random.uniform(30, 90),
                    "spin": random.uniform(-400, 400), "rest": False,
                })
        self.vx = self.vy = 0.0

    def advance(self):
        if self.state == "gameover":
            self.reset()
        elif self.state in ("landed", "crashed"):
            if self.fuel <= 0:
                self.state = "gameover"
            else:
                self.new_round()

    # -- drawing
    def camera(self):
        if self.zoomed:
            return (self.x, self.y + 50), ZOOM
        return (W / 2, H / 2), 1.0

    def draw(self, surf):
        surf.fill(BLACK)
        cam, zoom = self.camera()
        lw = 2 if zoom > 1 else 1

        def scr(wx, wy):
            return ((wx - cam[0]) * zoom + W / 2, (wy - cam[1]) * zoom + H / 2)

        if not self.zoomed:
            for sx, sy in self.stars:
                if sy < self.ground_y(sx) - 10:
                    surf.set_at((sx, sy), DIM)

        for off in (-W, 0, W):
            pygame.draw.lines(surf, WHITE, False,
                              [scr(x + off, y) for x, y in self.points], lw)
            for x1, x2, y, m in self.pads:
                a, b = scr(x1 + off, y), scr(x2 + off, y)
                pygame.draw.line(surf, WHITE, a, b, lw + 2)
                label = self.font.render(f"x{m}", True, WHITE)
                surf.blit(label, ((a[0] + b[0]) / 2 - label.get_width() / 2,
                                  a[1] + 8))

        for off in (-W, 0, W):
            if self.state in ("flying", "landed"):
                self.draw_lander(surf, scr, off, lw)
            for d in self.debris:
                hx, hy = rotate(d["half"], 0, d["ang"])
                pygame.draw.line(surf, WHITE,
                                 scr(d["x"] + off - hx, d["y"] - hy),
                                 scr(d["x"] + off + hx, d["y"] + hy), lw)

        self.draw_hud(surf)

    def draw_lander(self, surf, scr, off, lw):
        def tf(px, py):
            wx, wy = self.world_point(px, py)
            return scr(wx + off, wy)

        for pts, closed in LANDER_SHAPE:
            pygame.draw.lines(surf, WHITE, closed, [tf(*p) for p in pts], lw)
        if self.thrusting:
            flame = 6 + random.uniform(0, 10)
            pygame.draw.lines(surf, WHITE, False,
                              [tf(-3, 13), tf(0, 13 + flame), tf(3, 13)], lw)

    def draw_hud(self, surf):
        t = int(self.time)
        left = [f"SCORE  {self.score:04d}",
                f"TIME   {t // 60}:{t % 60:02d}",
                f"FUEL   {int(self.fuel):04d}"]
        hdir = "RIGHT" if self.vx > 0.5 else "LEFT" if self.vx < -0.5 else ""
        vdir = "DOWN" if self.vy > 0.5 else "UP" if self.vy < -0.5 else ""
        right = [f"ALTITUDE           {max(0, int(self.altitude())):4d}",
                 f"HORIZONTAL SPEED   {int(abs(self.vx)):4d} {hdir:>5}",
                 f"VERTICAL SPEED     {int(abs(self.vy)):4d} {vdir:>5}"]
        for i, line in enumerate(left):
            surf.blit(self.font.render(line, True, WHITE), (20, 16 + i * 24))
        for i, line in enumerate(right):
            img = self.font.render(line, True, WHITE)
            surf.blit(img, (W - 330, 16 + i * 24))

        if self.state == "flying" and 0 < self.fuel < 150 and int(self.time * 3) % 2:
            self.center_text(surf, "LOW ON FUEL", 140, self.font)
        if self.state == "flying" and self.fuel <= 0:
            self.center_text(surf, "OUT OF FUEL", 140, self.font)
        if self.state in ("landed", "crashed"):
            self.center_text(surf, self.message, 180, self.big)
            self.center_text(surf, "PRESS SPACE", 230, self.font)
        if self.state == "gameover":
            self.center_text(surf, "GAME OVER", 180, self.big)
            self.center_text(surf, f"FINAL SCORE  {self.score}", 230, self.font)
            self.center_text(surf, "PRESS SPACE TO PLAY AGAIN", 260, self.font)

    @staticmethod
    def center_text(surf, text, y, font):
        img = font.render(text, True, WHITE)
        surf.blit(img, (W / 2 - img.get_width() / 2, y))


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Lunar Lander")
    clock = pygame.time.Clock()
    game = Game()

    while True:
        dt = min(clock.tick(FPS) / 1000.0, 0.05)
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (
                    event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                report_score(max(game.best, game.score))
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
                game.advance()
        game.update(dt, pygame.key.get_pressed())
        if game.state in ("landed", "crashed") and game.timer <= 0:
            game.advance()
        game.draw(screen)
        pygame.display.flip()


if __name__ == "__main__":
    main()
