"""
Rock Drift - a wrap-around space shooter in Python/pygame.

Controls:
    LEFT / RIGHT  (A / D)    rotate
    UP  (W)                  thrust
    SPACE                    fire: tap for the fastest rate, hold for autofire
    DOWN / SHIFT  (S)        shield, while it has charge
    P                        pause
    ENTER                    restart after game over
    ESC                      quit

Rules:
    The field wraps at every edge. Shoot the tumbling rocks: large ones split
    into two medium, medium into two small, and small ones crumble. Clearing
    the field starts the next wave, with more and faster rocks.
        large 25    medium 60    small 120
    Drones cross the field now and then, and their cores flash just before
    they fire. The big drifter (250) shoots at random; the small hunter (800)
    leads its shots at you and gets more accurate every wave. Drone shots
    break rocks too, but score nothing.

    The shield absorbs shots and bounces rocks away (heavy rocks shove you
    back). It drains while held, each bounce costs extra charge, and it
    recharges slowly while down. Clearing a wave pays an accuracy bonus.
    Extra ship every 10,000 points.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Run:  python rock_drift.py
"""
import math
import random
import sys

import pygame

# ---------------------------------------------------------------- settings
W, H = 1024, 768
FPS = 60
MAX_STEP = 1 / 120               # s; physics substep, so fast shots can't skip past small rocks

ROT_SPEED = math.radians(270)    # rad/s
THRUST = 330.0                   # px/s^2
DRAG = 0.55                      # 1/s; speed decays as exp(-DRAG * t) while coasting
MAX_SPEED = 430.0                # px/s
SHIP_R = 17.0                    # bounding radius of the hull
SHIP_MASS = 400.0                # rock mass is mean radius^2, so this sits between small and medium
LIVES, MAX_LIVES = 3, 9
EXTRA_LIFE = 10_000
RESPAWN_DELAY = 2.0              # s after a crash before the next ship tries to launch
SPAWN_CLEAR = 120.0              # px of open space the centre needs before a ship launches
SPAWN_GRACE = 2.0                # s of blinking invulnerability after launch

SHOT_SPEED = 640.0               # px/s, on top of the ship's velocity
SHOT_LIFE = 0.85                 # s
MAX_SHOTS = 5                    # player shots alive at once
TAP_GAP, HOLD_GAP = 0.07, 0.22   # s between shots when tapping / holding SPACE

SHIELD_R = 24.0
SHIELD_MIN = 0.2                 # charge needed to raise the shield
SHIELD_DRAIN = 0.4               # charge/s while up
SHIELD_RECHARGE = 0.07           # charge/s while down
SHIELD_HIT = 0.12                # charge per rock bounce or absorbed shot
RESTITUTION = 0.9                # shield-rock bounces

# rock sizes, indexed 0 large, 1 medium, 2 small
ROCK_R = (46.0, 25.0, 13.0)
ROCK_VERTS = ((10, 13), (8, 11), (6, 9))
ROCK_SPEED = ((30, 70), (50, 110), (80, 150))     # px/s at spawn, before the wave speed-up
ROCK_MAX_SPEED = (110.0, 170.0, 230.0)            # px/s, before the wave speed-up
ROCK_POINTS = (25, 60, 120)
IMPACT_PUSH = 25.0               # px/s fragments gain along the direction of the hit
MAX_ROCKS = 60
WAVE_ROCKS_MAX = 11
WAVE_SPEEDUP, WAVE_SPEED_MAX = 0.06, 1.6           # rock speed factor added per wave, and its cap
WAVE_DELAY = 3.0                 # s between a wave clear and the next wave
ACC_BONUS = 250                  # wave-clear bonus = ACC_BONUS * min(wave, 10) * accuracy

DRONES = {
    #          radius  speed  reload  points  color
    "drifter": (20,    110.0, 1.3,    250,    (240, 150, 60)),
    "hunter":  (11,    165.0, 1.0,    800,    (240, 70, 120)),
}
DRONE_GAP, DRONE_GAP_MIN = 20.0, 7.0      # s between drones; the gap shrinks 1 s per wave
DRONE_SHOT_SPEED, DRONE_SHOT_LIFE = 330.0, 1.5
TELEGRAPH = 0.25                 # s; a drone's core flashes this long before it fires
AIM_ERR, AIM_ERR_MIN = math.radians(14), math.radians(3)   # hunter aim spread (std dev): wave 1, floor
AIM_ERR_STEP = math.radians(1.5)                            # spread removed per wave

MAX_PARTICLES = 700
POPUP_TIME = 1.2

WHITE = (235, 235, 235)
DIM = (110, 110, 110)
BLACK = (0, 0, 0)
BG = (5, 6, 12)
ROCK_LINE = ((205, 190, 165), (195, 172, 140), (185, 155, 120))
ROCK_FILL = (24, 22, 22)
SHIP_FILL = (20, 24, 34)
SHOT_COLOR = (255, 240, 150)
ENEMY_SHOT = (255, 110, 150)
FLAME = (255, 170, 60)
SHIELD_COLOR = (90, 210, 240)

# Ship hull in local coordinates, nose along +x.
HULL = [(16.0, 0.0), (-9.0, 10.0), (-4.0, 0.0), (-9.0, -10.0)]
FLAME_BASE = 6.0                 # px behind the centre where the tail notch meets the flame


def shade(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


def rotate(pts, a):
    c, s = math.cos(a), math.sin(a)
    return [(x * c - y * s, x * s + y * c) for x, y in pts]


LIFE_ICON = rotate([(x * 0.7, y * 0.7) for x, y in HULL], -math.pi / 2)


# ---------------------------------------------------------------- geometry
def wrap_delta(dx, dy):
    """Shortest displacement between two points on the wrapping W x H field (minimum image)."""
    return (dx + W / 2) % W - W / 2, (dy + H / 2) % H - H / 2


def wrap_copies(x, y, r, wrap_x=True):
    """Centres to draw an object of radius r at, so it shows on both sides of a wrapped edge."""
    xs, ys = [x], [y]
    if wrap_x and x < r:
        xs.append(x + W)
    elif wrap_x and x > W - r:
        xs.append(x - W)
    if y < r:
        ys.append(y + H)
    elif y > H - r:
        ys.append(y - H)
    return [(cx, cy) for cx in xs for cy in ys]


def clamp_speed(vx, vy, vmax):
    sp = math.hypot(vx, vy)
    return (vx * vmax / sp, vy * vmax / sp) if sp > vmax else (vx, vy)


def point_in_poly(x, y, poly):
    """Even-odd ray cast; handles the concave hull and jagged rocks."""
    inside = False
    x1, y1 = poly[-1]
    for x2, y2 in poly:
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
        x1, y1 = x2, y2
    return inside


def segments_cross(a, b, c, d):
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def polys_overlap(p, q):
    """True if two simple polygons overlap: one holds the other's vertex, or their edges cross."""
    if point_in_poly(*p[0], q) or point_in_poly(*q[0], p):
        return True
    edges_q = list(zip(q, q[1:] + q[:1]))
    return any(segments_cross(a, b, c, d)
               for a, b in zip(p, p[1:] + p[:1]) for c, d in edges_q)


def lead_angle(dx, dy, vx, vy, speed):
    """Firing angle for a shot at `speed` to meet a target at offset (dx, dy) moving at (vx, vy).

    Solves |d + v t| = speed * t for the earliest t > 0; aims straight at the
    target when it can't be caught.
    """
    a = vx * vx + vy * vy - speed * speed
    b = 2 * (dx * vx + dy * vy)
    c = dx * dx + dy * dy
    if abs(a) < 1e-9:
        roots = [-c / b] if b < 0 else []
    else:
        disc = b * b - 4 * a * c
        if disc < 0:
            roots = []
        else:
            r = math.sqrt(disc)
            roots = [(-b - r) / (2 * a), (-b + r) / (2 * a)]
    times = [t for t in roots if t > 0]
    if not times:
        return math.atan2(dy, dx)
    t = min(times)
    return math.atan2(dy + vy * t, dx + vx * t)


# ---------------------------------------------------------------- objects
class Rock:
    __slots__ = ("x", "y", "vx", "vy", "size", "shape", "radius", "hit_r", "mass",
                 "angle", "spin", "pts", "dead")

    def __init__(self, x, y, vx, vy, size):
        self.x, self.y, self.vx, self.vy, self.size = x, y, vx, vy, size
        n = random.randint(*ROCK_VERTS[size])
        # Angular jitter under half a vertex spacing keeps the outline simple (no self-crossing).
        self.shape = []
        for i in range(n):
            a = (i + random.uniform(-0.3, 0.3)) * 2 * math.pi / n
            r = ROCK_R[size] * random.uniform(0.7, 1.05)
            self.shape.append((r * math.cos(a), r * math.sin(a)))
        radii = [math.hypot(px, py) for px, py in self.shape]
        self.radius = max(radii)             # bounding circle, for broad-phase tests
        self.hit_r = sum(radii) / n          # mean radius, for circle contacts (shield, drones)
        self.mass = self.hit_r ** 2
        self.angle = random.uniform(0, 2 * math.pi)
        self.spin = random.uniform(-1, 1) * (0.6 + 0.6 * size)   # rad/s; small rocks tumble faster
        self.dead = False
        self.turn(0.0)

    def turn(self, h):
        self.angle += self.spin * h
        self.pts = rotate(self.shape, self.angle)


class Ship:
    def __init__(self):
        self.x, self.y = W / 2, H / 2
        self.vx = self.vy = 0.0
        self.angle = -math.pi / 2
        self.pts = rotate(HULL, self.angle)
        self.thrusting = False
        self.shield = False
        self.energy = 1.0
        self.grace = SPAWN_GRACE
        self.since_shot = 1.0


class Shot:
    __slots__ = ("x", "y", "vx", "vy", "life")

    def __init__(self, x, y, vx, vy, life):
        self.x, self.y, self.vx, self.vy, self.life = x % W, y % H, vx, vy, life

    def move(self, h):
        self.x = (self.x + self.vx * h) % W
        self.y = (self.y + self.vy * h) % H
        self.life -= h


class Drone:
    """Crosses the field once, left to right or back; wraps vertically but not horizontally."""

    def __init__(self, kind, wave):
        self.kind = kind
        self.r, speed, self.reload_time, self.points, self.color = DRONES[kind]
        self.speed = speed * min(1 + 0.03 * (wave - 1), 1.4)
        left = random.random() < 0.5
        # Enter exactly one radius in from the side, so no wrapped copy ever shows horizontally.
        self.x = self.r if left else W - self.r
        self.vx = self.speed if left else -self.speed
        self.y = random.uniform(0.15, 0.85) * H
        self.vy = 0.0
        self.turn_in = random.uniform(0.6, 1.6)
        self.reload = 0.8
        self.phase = 0.0


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 30)
        self.small = pygame.font.Font(None, 24)
        self.big = pygame.font.Font(None, 56)
        self.stars = [(random.randrange(W), random.randrange(H), random.randint(40, 110))
                      for _ in range(140)]
        self.fire_req = False
        self.paused = False
        self.t = 0.0
        self.best = self.score = 0     # best covers earlier games this session
        self.new_game()

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.lives = LIVES
        self.next_life = EXTRA_LIFE
        self.wave = 0
        self.rocks, self.shots, self.enemy_shots = [], [], []
        self.particles, self.debris, self.popups = [], [], []
        self.drone = None
        self.ship = Ship()
        self.respawn_timer = 0.0
        self.state = "play"
        self.banner = None             # (title, subtitle, time it disappears)
        self.next_wave()

    def next_wave(self):
        self.wave += 1
        self.wave_timer = None         # counts down between a clear and the next wave
        self.fired = self.hits = 0
        self.speed_scale = min(1 + WAVE_SPEEDUP * (self.wave - 1), WAVE_SPEED_MAX)
        self.drone_timer = self.drone_gap()
        for _ in range(min(3 + self.wave, WAVE_ROCKS_MAX)):
            self.rocks.append(self.edge_rock())
        self.banner = (f"WAVE {self.wave}", "", self.t + 2.0)

    def drone_gap(self):
        return max(DRONE_GAP_MIN, DRONE_GAP - (self.wave - 1)) * random.uniform(0.75, 1.25)

    def edge_rock(self):
        """A large rock near the wrap seam, well away from the ship (or its launch point)."""
        ox, oy = (self.ship.x, self.ship.y) if self.ship else (W / 2, H / 2)
        for _ in range(30):
            if random.random() < 0.5:
                x, y = random.uniform(0, W), random.uniform(-60, 60) % H
            else:
                x, y = random.uniform(-60, 60) % W, random.uniform(0, H)
            dx, dy = wrap_delta(x - ox, y - oy)
            if dx * dx + dy * dy > 260 ** 2:
                break
        a = random.uniform(0, 2 * math.pi)
        sp = random.uniform(*ROCK_SPEED[0]) * self.speed_scale
        return Rock(x, y, math.cos(a) * sp, math.sin(a) * sp, 0)

    # -- input
    def handle_event(self, e):
        if e.type == pygame.WINDOWFOCUSLOST and self.state == "play":
            self.paused = True
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_SPACE:
                self.fire_req = True
            elif e.key == pygame.K_p and self.state == "play":
                self.paused = not self.paused
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.state == "gameover":
                self.new_game()

    # -- update
    def update(self, dt, keys):
        self.t += dt
        if not self.paused:
            steps = max(1, math.ceil(dt / MAX_STEP))
            for _ in range(steps):
                self.step(dt / steps, keys)
            self.update_effects(dt)
        self.fire_req = False

    def step(self, h, keys):
        if self.ship:
            self.fly(self.ship, h, keys)
        elif self.state == "play":
            self.respawn_timer -= h
            if self.respawn_timer <= 0:
                if self.lives <= 0:
                    self.state = "gameover"
                elif self.spawn_clear():
                    self.ship = Ship()
        for r in self.rocks:
            r.x = (r.x + r.vx * h) % W
            r.y = (r.y + r.vy * h) % H
            r.turn(h)
        for s in self.shots:
            s.move(h)
        for s in self.enemy_shots:
            s.move(h)
        if self.drone:
            self.fly_drone(self.drone, h)
        self.collide()
        if self.state == "play":
            self.update_wave(h)

    def fly(self, s, h, keys):
        turn = (keys[pygame.K_RIGHT] or keys[pygame.K_d]) - (keys[pygame.K_LEFT] or keys[pygame.K_a])
        s.angle += turn * ROT_SPEED * h
        fx, fy = math.cos(s.angle), math.sin(s.angle)
        s.thrusting = bool(keys[pygame.K_UP] or keys[pygame.K_w])
        if s.thrusting:
            s.vx += fx * THRUST * h
            s.vy += fy * THRUST * h
            if random.random() < 0.5:
                self.exhaust(s, fx, fy)
        k = math.exp(-DRAG * h)
        s.vx, s.vy = clamp_speed(s.vx * k, s.vy * k, MAX_SPEED)
        s.x = (s.x + s.vx * h) % W
        s.y = (s.y + s.vy * h) % H
        s.pts = rotate(HULL, s.angle)
        s.grace = max(0.0, s.grace - h)

        want = (keys[pygame.K_DOWN] or keys[pygame.K_s]
                or keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT])
        # Raising needs SHIELD_MIN charge; once up it holds until the charge runs out.
        s.shield = bool(want) and s.energy > 0 and (s.shield or s.energy >= SHIELD_MIN)
        if s.shield:
            s.energy = max(0.0, s.energy - SHIELD_DRAIN * h)
        else:
            s.energy = min(1.0, s.energy + SHIELD_RECHARGE * h)

        s.since_shot += h
        ready = ((self.fire_req and s.since_shot >= TAP_GAP)
                 or (keys[pygame.K_SPACE] and s.since_shot >= HOLD_GAP))
        if ready and len(self.shots) < MAX_SHOTS:
            nx, ny = s.pts[0]
            self.shots.append(Shot(s.x + nx, s.y + ny, s.vx + fx * SHOT_SPEED,
                                   s.vy + fy * SHOT_SPEED, SHOT_LIFE))
            s.since_shot = 0.0
            self.fired += 1
            self.fire_req = False

    def spawn_clear(self):
        def clear(x, y, gap):
            dx, dy = wrap_delta(x - W / 2, y - H / 2)
            return dx * dx + dy * dy > gap * gap
        d = self.drone
        return (all(clear(r.x, r.y, SPAWN_CLEAR + r.radius) for r in self.rocks)
                and (d is None or clear(d.x, d.y, SPAWN_CLEAR + d.r))
                and all(clear(s.x, s.y, SPAWN_CLEAR) for s in self.enemy_shots))

    def fly_drone(self, d, h):
        d.phase += h * (2.5 if d.kind == "hunter" else 1.2)
        d.turn_in -= h
        if d.turn_in <= 0:
            d.vy = random.choice((-0.6, 0.0, 0.6)) * d.speed
            d.turn_in = random.uniform(0.6, 1.6)
        d.x += d.vx * h
        d.y = (d.y + d.vy * h) % H
        if (d.vx > 0 and d.x > W - d.r) or (d.vx < 0 and d.x < d.r):
            self.drone = None          # flew off the far side
            return
        d.reload -= h
        if d.reload <= 0:
            d.reload = d.reload_time
            self.drone_fire(d)

    def drone_fire(self, d):
        s = self.ship
        if d.kind == "hunter" and s:
            # Drone shots don't inherit the drone's velocity, so this intercept is exact
            # for a ship that holds its course.
            dx, dy = wrap_delta(s.x - d.x, s.y - d.y)
            a = lead_angle(dx, dy, s.vx, s.vy, DRONE_SHOT_SPEED)
            a += random.gauss(0, max(AIM_ERR_MIN, AIM_ERR - AIM_ERR_STEP * (self.wave - 1)))
        else:
            a = random.uniform(0, 2 * math.pi)
        ux, uy = math.cos(a), math.sin(a)
        self.enemy_shots.append(Shot(d.x + ux * d.r, d.y + uy * d.r, ux * DRONE_SHOT_SPEED,
                                     uy * DRONE_SHOT_SPEED, DRONE_SHOT_LIFE))

    def update_wave(self, h):
        if self.wave_timer is not None:
            self.wave_timer -= h
            if self.wave_timer <= 0:
                self.next_wave()
        elif not self.rocks:
            # Shots fired before a wave can land in it, so hits may exceed shots counted.
            acc = min(1.0, self.hits / self.fired) if self.fired else 0.0
            bonus = int(round(ACC_BONUS * min(self.wave, 10) * acc, -1))
            self.add_score(bonus)
            self.banner = (f"WAVE {self.wave} CLEAR", f"ACCURACY {acc:.0%}     +{bonus}",
                           self.t + WAVE_DELAY)
            self.wave_timer = WAVE_DELAY
        elif self.drone is None:
            self.drone_timer -= h
            if self.drone_timer <= 0:
                p_hunter = min(0.85, 0.1 + self.score / 25000)
                self.drone = Drone("hunter" if random.random() < p_hunter else "drifter", self.wave)
                self.drone_timer = self.drone_gap()

    # -- collisions
    def collide(self):
        spawned = []                   # fragments join the field after this pass
        for s in self.shots:
            rock = self.rock_at(s.x, s.y)
            if rock:
                s.life = 0
                self.hits += 1
                self.break_rock(rock, s.vx, s.vy, spawned, scored=True)
            elif self.drone and self.touches(s.x, s.y, self.drone, self.drone.r):
                s.life = 0
                self.hits += 1
                self.destroy_drone(scored=True)

        for s in self.enemy_shots:
            ship = self.ship
            if ship and (self.touches(s.x, s.y, ship, SHIELD_R) if ship.shield
                         else self.hull_hit(ship, s.x, s.y)):
                if ship.shield:
                    s.life = 0
                    ship.energy = max(0.0, ship.energy - SHIELD_HIT)
                    self.burst(s.x, s.y, SHIELD_COLOR, 8, 40, 140, 0.2, 0.4)
                elif ship.grace <= 0:
                    s.life = 0
                    self.kill_ship()
                continue
            rock = self.rock_at(s.x, s.y)
            if rock:
                s.life = 0
                self.break_rock(rock, s.vx, s.vy, spawned, scored=False)

        d = self.drone
        if d:
            for r in self.rocks:
                if not r.dead and self.touches(r.x, r.y, d, r.hit_r + d.r):
                    self.break_rock(r, d.vx, d.vy, spawned, scored=False)
                    self.destroy_drone(scored=False)
                    break

        if self.ship:
            self.collide_ship(self.ship, spawned)

        self.rocks = [r for r in self.rocks if not r.dead] + spawned
        self.shots = [s for s in self.shots if s.life > 0]
        self.enemy_shots = [s for s in self.enemy_shots if s.life > 0]

    @staticmethod
    def touches(x, y, obj, reach):
        dx, dy = wrap_delta(x - obj.x, y - obj.y)
        return dx * dx + dy * dy < reach * reach

    @staticmethod
    def hull_hit(ship, x, y):
        dx, dy = wrap_delta(x - ship.x, y - ship.y)
        return dx * dx + dy * dy < SHIP_R * SHIP_R and point_in_poly(dx, dy, ship.pts)

    def rock_at(self, x, y):
        for r in self.rocks:
            if r.dead:
                continue
            dx, dy = wrap_delta(x - r.x, y - r.y)
            if dx * dx + dy * dy <= r.radius * r.radius and point_in_poly(dx, dy, r.pts):
                return r
        return None

    def collide_ship(self, s, spawned):
        d = self.drone
        if d and self.touches(d.x, d.y, s, (SHIELD_R if s.shield else SHIP_R) + d.r):
            if s.shield:
                s.energy = max(0.0, s.energy - 3 * SHIELD_HIT)
                self.destroy_drone(scored=True)
            elif s.grace <= 0:
                self.destroy_drone(scored=True)
                self.kill_ship()
                return
        for r in self.rocks:
            if r.dead:
                continue
            dx, dy = wrap_delta(r.x - s.x, r.y - s.y)
            d2 = dx * dx + dy * dy
            if s.shield:
                if d2 < (SHIELD_R + r.hit_r) ** 2:
                    self.shield_bounce(s, r, dx, dy, d2)
            elif s.grace <= 0 and d2 < (SHIP_R + r.radius) ** 2:
                if polys_overlap(s.pts, [(px + dx, py + dy) for px, py in r.pts]):
                    self.break_rock(r, dx, dy, spawned, scored=True)
                    self.kill_ship()
                    return

    def shield_bounce(self, s, r, dx, dy, d2):
        """Impulse exchange between the shield and a rock along the line of centres."""
        d = math.sqrt(d2)
        nx, ny = (dx / d, dy / d) if d > 1e-6 else (1.0, 0.0)     # ship -> rock
        inv_r, inv_s = 1 / r.mass, 1 / SHIP_MASS
        vn = (r.vx - s.vx) * nx + (r.vy - s.vy) * ny
        if vn < 0:                     # closing
            j = -(1 + RESTITUTION) * vn / (inv_r + inv_s)
            r.vx, r.vy = clamp_speed(r.vx + j * inv_r * nx, r.vy + j * inv_r * ny,
                                     ROCK_MAX_SPEED[r.size] * self.speed_scale)
            s.vx -= j * inv_s * nx
            s.vy -= j * inv_s * ny
            s.energy = max(0.0, s.energy - SHIELD_HIT)
            self.burst(s.x + nx * SHIELD_R, s.y + ny * SHIELD_R, SHIELD_COLOR, 10, 40, 160, 0.2, 0.45)
        # Separate the overlap in inverse proportion to mass, so heavy rocks barely move.
        gap = SHIELD_R + r.hit_r - d
        if gap > 0:
            w = inv_r / (inv_r + inv_s)
            r.x, r.y = (r.x + nx * gap * w) % W, (r.y + ny * gap * w) % H
            s.x, s.y = (s.x - nx * gap * (1 - w)) % W, (s.y - ny * gap * (1 - w)) % H

    # -- destruction, scoring, effects
    def break_rock(self, rock, ix, iy, spawned, scored):
        """Destroy a rock; large and medium ones split in two. (ix, iy) points along the hit."""
        rock.dead = True
        if scored:
            self.add_score(ROCK_POINTS[rock.size])
        self.burst(rock.x, rock.y, ROCK_LINE[rock.size], (18, 12, 7)[rock.size], 30, 170)
        size = rock.size + 1
        if size > 2 or len(self.rocks) + len(spawned) >= MAX_ROCKS:
            return
        n = math.hypot(ix, iy)
        kx, ky = (ix / n, iy / n) if n > 1e-9 else (1.0, 0.0)
        # Fragments keep the parent's velocity, gain a little along the hit, and fly apart
        # across it with equal and opposite kicks.
        px, py = rotate([(-ky, kx)], random.uniform(-0.6, 0.6))[0]
        kick = random.uniform(*ROCK_SPEED[size]) * 0.6 * self.speed_scale
        vmax = ROCK_MAX_SPEED[size] * self.speed_scale
        for sgn in (1, -1):
            vx, vy = clamp_speed(rock.vx + kx * IMPACT_PUSH + sgn * px * kick,
                                 rock.vy + ky * IMPACT_PUSH + sgn * py * kick, vmax)
            off = sgn * ROCK_R[size] * 0.6
            spawned.append(Rock((rock.x + px * off) % W, (rock.y + py * off) % H, vx, vy, size))

    def destroy_drone(self, scored):
        d, self.drone = self.drone, None
        self.burst(d.x, d.y, d.color, 26, 60, 260, 0.4, 0.9)
        if scored:
            self.add_score(d.points)
            self.popups.append([f"+{d.points}", d.x, d.y, d.color, self.t])

    def kill_ship(self):
        s, self.ship = self.ship, None
        # Each hull edge becomes a tumbling segment flung outward from the centre.
        for (x1, y1), (x2, y2) in zip(s.pts, s.pts[1:] + s.pts[:1]):
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            self.debris.append([s.x + mx, s.y + my,
                                s.vx * 0.3 + mx * 4 + random.uniform(-30, 30),
                                s.vy * 0.3 + my * 4 + random.uniform(-30, 30),
                                math.atan2(y2 - y1, x2 - x1), random.uniform(-6, 6),
                                math.hypot(x2 - x1, y2 - y1) / 2, 2.0])
        self.burst(s.x, s.y, WHITE, 30, 40, 240, 0.5, 1.2)
        self.burst(s.x, s.y, FLAME, 20, 20, 140, 0.4, 0.9)
        self.lives -= 1
        self.respawn_timer = RESPAWN_DELAY

    def add_score(self, pts):
        self.score += pts
        while self.score >= self.next_life:
            self.next_life += EXTRA_LIFE
            if self.lives < MAX_LIVES:
                self.lives += 1
                self.popups.append(["EXTRA SHIP", 110, 96, SHIELD_COLOR, self.t])

    def exhaust(self, s, fx, fy):
        a = random.uniform(-0.35, 0.35)
        c, sn = math.cos(a), math.sin(a)
        ex, ey = -(fx * c - fy * sn), -(fx * sn + fy * c)      # backwards, with some spread
        sp, life = random.uniform(90, 200), random.uniform(0.2, 0.4)
        self.particles.append([s.x - fx * FLAME_BASE, s.y - fy * FLAME_BASE,
                               s.vx + ex * sp, s.vy + ey * sp, life, life, FLAME])

    def burst(self, x, y, color, n, smin, smax, lmin=0.3, lmax=0.8):
        for _ in range(n):
            a, sp, life = random.uniform(0, 2 * math.pi), random.uniform(smin, smax), random.uniform(lmin, lmax)
            self.particles.append([x, y, math.cos(a) * sp, math.sin(a) * sp, life, life, color])
        del self.particles[:-MAX_PARTICLES]

    def update_effects(self, dt):
        k = math.exp(-1.5 * dt)
        for p in self.particles:
            p[0] = (p[0] + p[2] * dt) % W
            p[1] = (p[1] + p[3] * dt) % H
            p[2] *= k
            p[3] *= k
            p[4] -= dt
        self.particles = [p for p in self.particles if p[4] > 0]
        for d in self.debris:
            d[0] = (d[0] + d[2] * dt) % W
            d[1] = (d[1] + d[3] * dt) % H
            d[4] += d[5] * dt
            d[7] -= dt
        self.debris = [d for d in self.debris if d[7] > 0]
        self.popups = [p for p in self.popups if self.t - p[4] < POPUP_TIME]

    # -- drawing
    def draw(self, surf):
        surf.fill(BG)
        for x, y, c in self.stars:
            surf.set_at((x, y), (c, c, min(255, c + 25)))
        for r in self.rocks:
            self.draw_shape(surf, r.pts, r.x, r.y, r.radius, ROCK_LINE[r.size], ROCK_FILL)
        for s in self.enemy_shots:
            self.draw_shot(surf, s, ENEMY_SHOT)
        for s in self.shots:
            self.draw_shot(surf, s, SHOT_COLOR)
        for p in self.particles:
            surf.fill(shade(p[6], p[4] / p[5]), (int(p[0]), int(p[1]), 2, 2))
        for d in self.debris:
            hx, hy = math.cos(d[4]) * d[6], math.sin(d[4]) * d[6]
            pygame.draw.aaline(surf, shade(WHITE, min(1.0, d[7])),
                               (d[0] - hx, d[1] - hy), (d[0] + hx, d[1] + hy))
        if self.drone:
            self.draw_drone(surf, self.drone)
        if self.ship:
            self.draw_ship(surf, self.ship)
        self.draw_hud(surf)

    @staticmethod
    def draw_shape(surf, pts, x, y, r, line, fill=None, wrap_x=True):
        for cx, cy in wrap_copies(x, y, r, wrap_x):
            poly = [(cx + px, cy + py) for px, py in pts]
            if fill:
                pygame.draw.polygon(surf, fill, poly)
            pygame.draw.aalines(surf, line, True, poly)

    @staticmethod
    def draw_shot(surf, s, color):
        # Short streak behind the shot; its tail may run off-screen but never across it.
        pygame.draw.aaline(surf, shade(color, 0.5), (s.x - s.vx * 0.012, s.y - s.vy * 0.012), (s.x, s.y))
        pygame.draw.circle(surf, color, (int(s.x), int(s.y)), 2)

    def draw_ship(self, surf, s):
        if s.shield:
            col = shade(SHIELD_COLOR, 0.45 + 0.55 * s.energy)
            for cx, cy in wrap_copies(s.x, s.y, SHIELD_R):
                pygame.draw.circle(surf, col, (int(cx), int(cy)), int(SHIELD_R), 2)
        if s.grace > 0 and int(s.grace * 10) % 2:
            return                     # blink while invulnerable
        if s.thrusting:
            tip = FLAME_BASE + random.uniform(8, 16)
            flame = rotate([(-FLAME_BASE, 4), (-tip, 0), (-FLAME_BASE, -4)], s.angle)
            self.draw_shape(surf, flame, s.x, s.y, SHIP_R + 16, FLAME, shade(FLAME, 0.5))
        self.draw_shape(surf, s.pts, s.x, s.y, SHIP_R, WHITE, SHIP_FILL)

    def draw_drone(self, surf, d):
        hexa = [(math.cos(d.phase + k * math.pi / 3) * d.r, math.sin(d.phase + k * math.pi / 3) * d.r)
                for k in range(6)]
        tri = [(math.cos(-2 * d.phase + k * 2 * math.pi / 3) * d.r * 0.55,
                math.sin(-2 * d.phase + k * 2 * math.pi / 3) * d.r * 0.55) for k in range(3)]
        self.draw_shape(surf, hexa, d.x, d.y, d.r, d.color, shade(d.color, 0.18), wrap_x=False)
        self.draw_shape(surf, tri, d.x, d.y, d.r, shade(d.color, 0.75), wrap_x=False)
        core = WHITE if d.reload < TELEGRAPH else shade(d.color, 0.9)
        for cx, cy in wrap_copies(d.x, d.y, d.r, wrap_x=False):
            pygame.draw.circle(surf, core, (int(cx), int(cy)), max(2, d.r // 5))

    def draw_hud(self, surf):
        def txt(s, x, y, col=WHITE, font=None, anchor="topleft"):
            img = (font or self.font).render(s, True, col)
            surf.blit(img, img.get_rect(**{anchor: (x, y)}))

        txt(f"SCORE  {self.score}", 20, 16)
        for i in range(self.lives):
            cx, cy = 30 + 22 * i, 62
            pygame.draw.aalines(surf, WHITE, True, [(cx + x, cy + y) for x, y in LIFE_ICON])
        txt(f"WAVE {self.wave}", W // 2, 16, anchor="midtop")

        s = self.ship
        if s:
            bx, by, bw, bh = W - 160, 22, 140, 10
            ready = s.shield or s.energy >= SHIELD_MIN
            col = SHIELD_COLOR if ready else shade(SHIELD_COLOR, 0.4)
            txt("SHIELD", bx - 12, by + bh // 2, col if ready else DIM, self.small, "midright")
            pygame.draw.rect(surf, col, (bx, by, bw, bh), 1)
            surf.fill(col, (bx + 2, by + 2, int((bw - 4) * s.energy), bh - 4))

        for text, x, y, col, t0 in self.popups:
            txt(text, int(x), int(y - 30 * (self.t - t0) / POPUP_TIME), col, self.small, "center")

        def box(s, y, font):
            img = font.render(s, True, WHITE)
            rect = img.get_rect(center=(W // 2, y))
            frame = rect.inflate(24, 12)
            surf.fill(BLACK, frame)
            pygame.draw.rect(surf, WHITE, frame, 1)
            surf.blit(img, rect)

        mid = int(H * 0.34)
        if self.paused:
            box("PAUSED", mid, self.big)
            box("P TO RESUME  -  ESC TO QUIT", mid + 54, self.font)
        elif self.state == "gameover":
            box("GAME OVER", mid, self.big)
            box(f"FINAL SCORE {self.score}  -  PRESS ENTER", mid + 54, self.font)
        else:
            if self.banner and self.t < self.banner[2]:
                txt(self.banner[0], W // 2, mid, WHITE, self.big, "center")
                if self.banner[1]:
                    txt(self.banner[1], W // 2, mid + 46, DIM, self.font, "center")
            if s is None and self.lives > 0 and self.respawn_timer <= 0:
                txt("WAITING FOR CLEAR SPACE", W // 2, H // 2 + 60, DIM, self.small, "center")


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Rock Drift")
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
