"""
Jelly Jet - a one-button deep-sea swimmer in Python/pygame.

Controls:
    SPACE / UP  (W) / CLICK  pulse (swim up)
    P                        pause
    ENTER                    restart after a wipeout (SPACE and CLICK work too)
    ESC                      quit

Rules:
    You are a small glowing jellyfish drifting through an endless reef. Each
    pulse of the bell sets you rising at a fixed speed; between pulses you sink,
    and water drag caps how fast. Slip through the gap in every reef gate:
    touching coral, rock or the seabed ends the run.
        gate passed  1    pearl  3
    Gaps narrow and the current speeds up with every gate, and from gate 15 on
    the gaps sway up and down. Pearls float in open water off the safe line.

On exit it prints `BUNCLE_SCORE <best score this session>` for the Buncle launcher.

Run:  python jelly_jet.py
"""
import math
import random
import sys

import pygame

# ---------------------------------------------------------------- settings
W, H = 540, 760
FPS = 60
MAX_STEP = 1 / 240                   # s; physics substep

SEABED = 700                         # y of the sand; touching it ends the run
JELLY_X = 150                        # the jellyfish stays at this x while the reef scrolls past
JELLY_R = 13                         # collision radius of the bell; tentacles never collide
READY_Y = 330                        # y the jellyfish bobs at before a run

GRAVITY = 1500.0                     # px/s^2, net of buoyancy
SINK_MAX = 540.0                     # px/s; terminal sink speed
DRAG = GRAVITY / SINK_MAX ** 2       # 1/px; quadratic drag, dv/dt = g - DRAG * v|v|
PULSE_V = 540.0                      # px/s; a pulse sets the upward speed to this

GATE_W = 76                          # px; column width
CORNER = 18                          # px; corner radius at the gap end of a column, drawn and collided
GATE_DX = 270                        # px from one gate's left edge to the next
FIRST_GATE = W + 20                  # x of the first gate's left edge when a run starts
GAP_START, GAP_MIN, GAP_SHRINK = 190.0, 140.0, 1.5    # px; gap height, shrinking per gate
GAP_MARGIN = 60                      # px; a gap edge stays this far from the top and the seabed
MAX_SHIFT = 210.0                    # px; most a gap centre moves from one gate to the next
SPEED_START, SPEED_MAX, SPEED_GAIN = 150.0, 215.0, 1.2    # px/s; scroll speed, gained per gate passed
SWAY_FROM, SWAY_GROW, SWAY_AMP = 15, 2.5, 55.0    # gates past SWAY_FROM sway SWAY_GROW px more each, up to SWAY_AMP
SWAY_W = 1.7                         # rad/s
PEARL_FROM, PEARL_CHANCE = 3, 0.35   # from this gate on, a pearl may float before each gate
PEARL_R = 8
PEARL_OFF = (70.0, 120.0)            # px; a pearl sits this far above or below the line between two gaps
GATE_POINTS, PEARL_POINTS = 1, 3

DEAD_TIME = 0.9                      # s after a wipeout before a restart is accepted
SHAKE_TIME, FLASH_TIME = 0.3, 0.15
JELLY_OX, JELLY_OY = 64, 44          # bell centre inside the jellyfish's scratch surface

WHITE = (240, 240, 240)
DIM = (150, 160, 185)
BLACK = (0, 0, 0)
OUTLINE = (10, 16, 34)
WATER_TOP, WATER_BOT = (24, 86, 128), (6, 18, 44)
FAR_REEF, NEAR_REEF = (16, 48, 84), (10, 30, 60)
SAND_TOP, SAND_BOT = (178, 152, 106), (116, 94, 64)
CORALS = ((232, 102, 92), (240, 150, 70), (178, 98, 206))
ROCK = (62, 72, 100)
BELL = (236, 112, 212)
BELL_DEAD = (150, 130, 160)
PEARL = (236, 232, 246)
BUBBLE = (190, 230, 250)


def shade(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


def lerp_color(a, b, f):
    return tuple(int(x + (y - x) * f) for x, y in zip(a, b))


def hits_column(cx, cy, x0, y0, x1, y1):
    """Bell circle at (cx, cy) against the column x0..x1, y0..y1 with CORNER-rounded corners."""
    # a rounded rect is the rect shrunk by CORNER, then grown by CORNER in every direction
    qx = min(max(cx, x0 + CORNER), x1 - CORNER)
    qy = min(max(cy, y0 + CORNER), y1 - CORNER)
    return (cx - qx) ** 2 + (cy - qy) ** 2 < (JELLY_R + CORNER) ** 2


# ---------------------------------------------------------------- pre-rendered art
def vertical_gradient(w, h, top, bot):
    surf = pygame.Surface((w, h))
    for y in range(h):
        surf.fill(lerp_color(top, bot, y / max(1, h - 1)), (0, y, w, 1))
    return surf


def make_rays():
    """Faint light shafts slanting down from the surface, fading with depth."""
    surf = pygame.Surface((W + 120, SEABED), pygame.SRCALPHA)
    rng = random.Random(7)
    for x0 in (60, 190, 320, 450, 580):
        wt, wb, slant = rng.uniform(24, 46), rng.uniform(90, 150), rng.uniform(120, 200)
        ray = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        pygame.draw.polygon(ray, (190, 235, 255, rng.randint(12, 22)),
                            [(x0, 0), (x0 + wt, 0), (x0 - slant + wb, SEABED), (x0 - slant, SEABED)])
        surf.blit(ray, (0, 0))
    fade = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    for y in range(SEABED):
        fade.fill((255, 255, 255, int(255 * (1 - y / SEABED) ** 1.5)), (0, y, fade.get_width(), 1))
    surf.blit(fade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return surf


def make_reef(base, amps, color, seed):
    """Reef silhouette standing on the seabed, 2W wide; integer wave counts make it tile."""
    sw, sh = 2 * W, int(base + sum(amps)) + 4
    rng = random.Random(seed)
    waves = [(a, f, rng.uniform(0, 2 * math.pi)) for a, f in zip(amps, (3, 8, 19))]
    pts = [(0, sh)]
    for x in range(0, sw + 1, 4):
        y = base + sum(a * math.sin(2 * math.pi * f * x / sw + p) for a, f, p in waves)
        pts.append((x, sh - y))
    pts.append((sw, sh))
    surf = pygame.Surface((sw, sh), pygame.SRCALPHA)
    pygame.draw.polygon(surf, color, pts)
    return surf


def make_sand():
    """W-wide tileable seabed strip; its wavy top edge sits about 4 px into the surface."""
    sh = H - SEABED + 4
    surf = pygame.Surface((W, sh), pygame.SRCALPHA)
    surf.blit(vertical_gradient(W, sh, SAND_TOP, SAND_BOT), (0, 0))
    for x in range(W):
        edge = int(4 + 2.5 * math.sin(2 * math.pi * 6 * x / W))
        surf.fill((0, 0, 0, 0), (x, 0, 1, edge))
        surf.fill(shade(SAND_TOP, 1.15), (x, edge, 1, 2))
    rng = random.Random(3)
    # speckles and pebbles drawn at x - W, x, x + W so they wrap across the tile seam
    for _ in range(260):
        x, y = rng.uniform(0, W), rng.uniform(10, sh)
        col = shade(SAND_BOT, rng.uniform(0.7, 1.3))
        for dx in (-W, 0, W):
            pygame.draw.circle(surf, col, (int(x + dx), int(y)), 1)
    for _ in range(16):
        x, y = rng.uniform(0, W), rng.uniform(16, sh - 10)
        w, h = rng.randint(6, 12), rng.randint(4, 7)
        col = shade((120, 112, 104), rng.uniform(0.7, 1.2))
        for dx in (-W, 0, W):
            r = pygame.Rect(int(x + dx), int(y), w, h)
            pygame.draw.ellipse(surf, col, r)
            pygame.draw.ellipse(surf, shade(col, 0.6), r, 1)
    return surf


def make_column(base, coral, seed):
    """One column texture, H + 40 tall: coral (rounded top) or rock (rounded bottom)."""
    w, h = GATE_W, H + 40
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    for x in range(w):
        surf.fill(shade(base, 0.6 + 0.55 * math.sin(math.pi * (x + 0.5) / w)), (x, 0, 1, h))
    rng = random.Random(seed)
    if coral:
        # wavy growth bands, then polyps
        for y in range(10, h, 26):
            pts = [(x, y + 2 * math.sin(0.25 * x + y)) for x in range(0, w + 1, 4)]
            pygame.draw.lines(surf, shade(base, 0.78), False, pts, 2)
        for _ in range(w * h // 240):
            x, y, r = rng.randint(4, w - 5), rng.randint(4, h - 5), rng.randint(2, 4)
            pygame.draw.circle(surf, shade(base, 0.62), (x, y), r)
            pygame.draw.circle(surf, shade(base, 1.3), (x, y), max(1, r - 1))
        radii = dict(border_top_left_radius=CORNER, border_top_right_radius=CORNER)
    else:
        # strata lines with a lit edge, then barnacles
        y = 6
        while y < h:
            ph = rng.uniform(0, 6.3)
            pts = [(x, y + 2.5 * math.sin(0.12 * x + ph)) for x in range(0, w + 1, 4)]
            pygame.draw.lines(surf, shade(base, 0.7), False, pts, 2)
            pygame.draw.lines(surf, shade(base, 1.18), False, [(x, py + 2) for x, py in pts], 1)
            y += rng.randint(12, 24)
        for _ in range(w * h // 900):
            x, y = rng.randint(6, w - 7), rng.randint(6, h - 7)
            pygame.draw.circle(surf, shade(base, 1.8), (x, y), 3)
            pygame.draw.circle(surf, shade(base, 0.5), (x, y), 1)
        radii = dict(border_bottom_left_radius=CORNER, border_bottom_right_radius=CORNER)
    mask = pygame.Surface((w, h), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), **radii)
    surf.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    pygame.draw.rect(surf, shade(base, 0.4), surf.get_rect(), 2, **radii)
    return surf


def make_glow(radius, color, peak):
    """Radial glow: alpha rises toward the centre to peak."""
    surf = pygame.Surface((2 * radius, 2 * radius), pygame.SRCALPHA)
    for r in range(radius, 0, -1):
        pygame.draw.circle(surf, (*color, int(peak * (1 - r / radius) ** 2)), (radius, radius), r)
    return surf


# ---------------------------------------------------------------- objects
class Gate:
    __slots__ = ("x", "base", "gap", "amp", "phase", "style", "passed")

    def __init__(self, x, base, gap, amp, phase, style):
        self.x, self.base, self.gap, self.amp, self.phase, self.style = x, base, gap, amp, phase, style
        self.passed = False

    def center(self, t):
        """Gap centre y at run time t; amp is 0 until the gates start to sway."""
        return self.base + self.amp * math.sin(SWAY_W * t + self.phase)


# ---------------------------------------------------------------- game
class Game:
    def __init__(self):
        self.font = pygame.font.Font(None, 30)
        self.small = pygame.font.Font(None, 24)
        self.big = pygame.font.Font(None, 64)
        self.huge = pygame.font.Font(None, 88)
        self.canvas = pygame.Surface((W, H))
        self.water = vertical_gradient(W, SEABED, WATER_TOP, WATER_BOT)
        self.rays = make_rays()
        self.far_reef = make_reef(150, (40, 22, 10), FAR_REEF, 1)
        self.near_reef = make_reef(70, (30, 18, 9), NEAR_REEF, 2)
        self.sand = make_sand()
        self.corals = [make_column(c, True, i) for i, c in enumerate(CORALS)]
        self.rock = make_column(ROCK, False, 9)
        self.glow = make_glow(46, BELL, 70)
        self.pearl_glow = make_glow(20, PEARL, 90)
        self.jelly_surf = pygame.Surface((128, 128), pygame.SRCALPHA)
        self.flash = pygame.Surface((W, H))
        self.flash.fill(WHITE)
        # marine snow: [x, y, depth]; deeper flakes drift slower and look dimmer
        self.snow = [[random.uniform(0, W), random.uniform(0, SEABED), random.uniform(0.15, 0.6)]
                     for _ in range(70)]
        self.t = 0.0
        self.scroll = 0.0              # distance scrolled, for the parallax layers
        self.pulse_req = False
        self.paused = False
        self.bubbles, self.sparks, self.popups = [], [], []
        self.best = self.score = 0     # best covers earlier runs this session
        self.new_game()

    def new_game(self):
        self.best = max(self.best, self.score)
        self.score = 0
        self.passed = 0                # gates passed this run
        self.spawned = 0               # gates created this run
        self.gates, self.pearls = [], []
        self.y, self.vy = float(READY_Y), 0.0
        self.speed = SPEED_START
        self.play_t = 0.0              # run clock; drives the gap sway
        self.pulse_t = -1.0
        self.state, self.timer = "ready", 0.0
        self.shake, self.flash_t = 0.0, -1.0
        self.paused = False

    # -- input
    def handle_event(self, e):
        pulse = ((e.type == pygame.KEYDOWN and e.key in (pygame.K_SPACE, pygame.K_UP, pygame.K_w))
                 or (e.type == pygame.MOUSEBUTTONDOWN and e.button == 1))
        if e.type == pygame.WINDOWFOCUSLOST and self.state == "play":
            self.paused = True
        elif e.type == pygame.KEYDOWN and e.key == pygame.K_p and self.state == "play":
            self.paused = not self.paused
        elif self.state == "dead":
            enter = e.type == pygame.KEYDOWN and e.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
            if (pulse or enter) and self.timer >= DEAD_TIME:
                self.new_game()
        elif pulse:
            self.pulse_req = True

    # -- update
    def update(self, dt):
        self.t += dt
        if self.paused:
            self.pulse_req = False
            return
        self.update_effects(dt)
        if self.state == "ready":
            self.scroll += self.speed * dt
            self.y = READY_Y + 10 * math.sin(2.6 * self.t)
            self.vy = 26 * math.cos(2.6 * self.t)
            if self.pulse_req:
                self.state = "play"
                self.spawn_gate(FIRST_GATE)
                self.pulse()
        elif self.state == "play":
            if self.pulse_req:
                self.pulse()
            steps = max(1, math.ceil(dt / MAX_STEP))
            for _ in range(steps):
                self.step(dt / steps)
                if self.state != "play":
                    break
        elif self.state == "dead":
            # the body goes limp and settles onto the sand
            self.timer += dt
            self.vy += (0.6 * GRAVITY - DRAG * self.vy * abs(self.vy)) * dt
            self.y += self.vy * dt
            if self.y > SEABED - 6:
                self.y, self.vy = SEABED - 6, 0.0
        self.pulse_req = False

    def pulse(self):
        self.vy = -PULSE_V
        self.pulse_t = self.t
        for _ in range(4):
            self.bubbles.append([JELLY_X + random.uniform(-9, 9), self.y + 12,
                                 random.uniform(-40, 10), random.uniform(40, 90),
                                 random.uniform(0.6, 1.0), random.randint(2, 4)])

    def step(self, h):
        self.vy += (GRAVITY - DRAG * self.vy * abs(self.vy)) * h
        self.y += self.vy * h
        if self.y < JELLY_R:
            # bumping the surface just stops the rise
            self.y, self.vy = float(JELLY_R), max(self.vy, 0.0)
        self.play_t += h
        dx = self.speed * h
        self.scroll += dx
        for g in self.gates:
            g.x -= dx
        for p in self.pearls:
            p[0] -= dx
        self.gates = [g for g in self.gates if g.x + GATE_W > -10]
        self.pearls = [p for p in self.pearls if p[0] + PEARL_R > -10]
        # create each gate a full spacing before it scrolls on, so its pearl is off-screen too
        while self.gates[-1].x <= W + 40:
            self.spawn_gate(self.gates[-1].x + GATE_DX)

        for g in self.gates:
            if not g.passed and g.x + GATE_W < JELLY_X:
                g.passed = True
                self.passed += 1
                self.score += GATE_POINTS
                self.speed = min(SPEED_MAX, SPEED_START + SPEED_GAIN * self.passed)

        r2 = (JELLY_R + PEARL_R) ** 2
        for p in self.pearls:
            if (p[0] - JELLY_X) ** 2 + (p[1] - self.y) ** 2 < r2:
                self.collect(p)
        self.pearls = [p for p in self.pearls if p[2]]

        if self.y + JELLY_R >= SEABED:
            self.y = SEABED - JELLY_R
            self.die()
            return
        for g in self.gates:
            if g.x - JELLY_R < JELLY_X < g.x + GATE_W + JELLY_R:
                c = g.center(self.play_t)
                x0, x1 = g.x, g.x + GATE_W
                if (hits_column(JELLY_X, self.y, x0, -200, x1, c - g.gap / 2)
                        or hits_column(JELLY_X, self.y, x0, c + g.gap / 2, x1, SEABED + 200)):
                    self.die()
                    return

    def spawn_gate(self, x):
        n = self.spawned
        self.spawned += 1
        gap = max(GAP_MIN, GAP_START - GAP_SHRINK * n)
        amp = min(SWAY_AMP, SWAY_GROW * (n - SWAY_FROM)) if n > SWAY_FROM else 0.0
        # keep the swaying gap inside the margins, and the jump from the last gap climbable
        lo = GAP_MARGIN + gap / 2 + amp
        hi = SEABED - GAP_MARGIN - gap / 2 - amp
        prev = self.gates[-1] if self.gates else None
        ref = prev.base if prev else self.y
        shift = MAX_SHIFT - amp
        a, b = max(lo, ref - shift), min(hi, ref + shift)
        base = random.uniform(a, b) if a < b else min(max(ref, lo), hi)
        if prev and n >= PEARL_FROM and random.random() < PEARL_CHANCE:
            py = (prev.base + base) / 2 + random.choice((-1, 1)) * random.uniform(*PEARL_OFF)
            py = min(max(py, GAP_MARGIN), SEABED - GAP_MARGIN)
            # [x, y, still there]
            self.pearls.append([prev.x + (GATE_W + GATE_DX) / 2, py, True])
        self.gates.append(Gate(x, base, gap, amp, random.uniform(0, 2 * math.pi),
                               random.randrange(len(CORALS))))

    def collect(self, p):
        p[2] = False
        self.score += PEARL_POINTS
        self.popups.append([f"+{PEARL_POINTS}", p[0], p[1], self.t])
        for _ in range(10):
            a, sp = random.uniform(0, 2 * math.pi), random.uniform(60, 180)
            self.sparks.append([p[0], p[1], math.cos(a) * sp, math.sin(a) * sp,
                                random.uniform(0.3, 0.5), PEARL])

    def die(self):
        self.state, self.timer = "dead", 0.0
        self.speed = 0.0
        self.vy = -120.0                # small recoil before it sinks
        self.shake, self.flash_t = SHAKE_TIME, self.t
        for _ in range(18):
            a, sp = random.uniform(0, 2 * math.pi), random.uniform(80, 240)
            self.sparks.append([JELLY_X, self.y, math.cos(a) * sp, math.sin(a) * sp,
                                random.uniform(0.4, 0.7), shade(BELL, 1.2)])

    def update_effects(self, dt):
        # bubbles drift with the water (so scroll with the reef) and rise
        for b in self.bubbles:
            b[0] += (b[2] - self.speed) * dt
            b[1] += b[3] * dt
            b[3] -= 300 * dt
            b[4] -= dt
        self.bubbles = [b for b in self.bubbles if b[4] > 0]
        damp = max(0.0, 1 - 3 * dt)
        for p in self.sparks:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[2] *= damp
            p[3] *= damp
            p[4] -= dt
        self.sparks = [p for p in self.sparks if p[4] > 0]
        for s in self.snow:
            s[0] -= (self.speed * s[2] + 6) * dt
            s[1] += 10 * s[2] * dt
            if s[0] < 0:
                s[0], s[1] = s[0] + W, random.uniform(0, SEABED)
            if s[1] > SEABED:
                s[1] -= SEABED
        self.popups = [p for p in self.popups if self.t - p[3] < 0.9]
        self.shake = max(0.0, self.shake - dt)

    # -- drawing
    def draw(self, surf):
        c = self.canvas
        c.blit(self.water, (0, 0))
        c.blit(self.rays, (int(-60 + 30 * math.sin(0.25 * self.t)), 0))
        for img, k in ((self.far_reef, 0.15), (self.near_reef, 0.35)):
            sw, ox = img.get_width(), int(self.scroll * k) % img.get_width()
            y = SEABED - img.get_height()
            c.blit(img, (-ox, y))
            c.blit(img, (sw - ox, y))
        for x, y, d in self.snow:
            col = lerp_color(WATER_BOT, (170, 205, 225), d)
            pygame.draw.circle(c, col, (int(x), int(y)), 2 if d > 0.45 else 1)
        for p in self.pearls:
            self.draw_pearl(c, p[0], p[1])
        for g in self.gates:
            if g.x < W and g.x + GATE_W > 0:
                gc = g.center(self.play_t)
                c.blit(self.rock, (int(g.x), int(gc - g.gap / 2) - self.rock.get_height()))
                c.blit(self.corals[g.style], (int(g.x), int(gc + g.gap / 2)))
        ox = int(self.scroll) % W
        c.blit(self.sand, (-ox, SEABED - 4))
        c.blit(self.sand, (W - ox, SEABED - 4))
        for x, y, _, _, life, r in self.bubbles:
            pygame.draw.circle(c, BUBBLE, (int(x), int(y)), r, 1)
        self.draw_jelly(c, JELLY_X, self.y)
        for p in self.sparks:
            pygame.draw.circle(c, p[5], (int(p[0]), int(p[1])), 2)
        for text, x, y, t0 in self.popups:
            self.outlined(c, text, self.font, (int(x), int(y - 40 * (self.t - t0))))
        if self.t - self.flash_t < FLASH_TIME:
            self.flash.set_alpha(int(170 * (1 - (self.t - self.flash_t) / FLASH_TIME)))
            c.blit(self.flash, (0, 0))
        self.draw_hud(c)

        if self.shake > 0:
            m = int(7 * self.shake / SHAKE_TIME)
            surf.fill(OUTLINE)
            surf.blit(c, (random.randint(-m, m), random.randint(-m, m)))
        else:
            surf.blit(c, (0, 0))

    def draw_pearl(self, surf, x, y):
        x, y = int(x), int(y)
        surf.blit(self.pearl_glow, self.pearl_glow.get_rect(center=(x, y)))
        pygame.draw.circle(surf, PEARL, (x, y), PEARL_R)
        pygame.draw.circle(surf, shade(PEARL, 0.7), (x, y), PEARL_R, 1)
        hx = x - 3 + int(1.5 * math.sin(3 * self.t))
        pygame.draw.circle(surf, WHITE, (hx, y - 3), 2)

    def draw_jelly(self, surf, x, y):
        """Jellyfish with its bell centred on (x, y), drawn translucent via a scratch surface."""
        alive = self.state != "dead"
        if self.state == "ready":
            k = 0.6 * max(0.0, -math.cos(2.6 * self.t))
        elif self.state == "play":
            k = max(0.0, 1 - (self.t - self.pulse_t) / 0.28)
        else:
            k = 0.0
        js, ox, oy = self.jelly_surf, JELLY_OX, JELLY_OY
        js.fill((0, 0, 0, 0))
        bell = BELL if alive else BELL_DEAD
        bw = 34 * (1 - 0.22 * k)            # contracted bell: narrower and taller
        bh = 26 * (1 + 0.2 * k)
        rim = oy + 0.38 * bh

        # tentacles stream along the water flowing past the bell
        fx, fy = -0.6 * self.speed - 20, 180 - 0.45 * self.vy
        n = math.hypot(fx, fy)
        fx, fy = fx / n, fy / n
        wig = 7.0 if alive else 2.0
        for i in range(5):
            rx = ox + (i - 2) * bw * 0.17
            segs = 6 if i in (0, 4) else 8
            pts = []
            for j in range(segs + 1):
                w = wig * (j / segs) * math.sin(7 * self.t - 0.9 * j + 1.7 * i)
                pts.append((rx + 5 * j * fx - w * fy, rim + 5 * j * fy + w * fx))
            pygame.draw.lines(js, (*shade(bell, 1.15), 170), False, pts, 2)
        for i in (-1, 1):
            # two short, thick oral arms under the centre
            pts = []
            for j in range(5):
                w = 0.5 * wig * (j / 4) * math.sin(5 * self.t - 1.1 * j + 2 * i)
                pts.append((ox + 3 * i + 4 * j * fx - w * fy, rim + 4 * j * fy + w * fx))
            pygame.draw.lines(js, (*shade(bell, 0.85), 200), False, pts, 4)

        dome = [(ox - 0.5 * bw * math.cos(a), rim - bh * math.sin(a))
                for a in (math.pi * s / 16 for s in range(17))]
        pygame.draw.polygon(js, (*bell, 215), dome)
        hl = pygame.Rect(0, 0, int(bw * 0.45), int(bh * 0.35))
        hl.center = (int(ox - bw * 0.14), int(rim - bh * 0.68))
        pygame.draw.ellipse(js, (*shade(bell, 1.4), 150), hl)
        for s in range(7):
            sx = ox - 0.5 * bw + bw * (s + 0.5) / 7
            pygame.draw.circle(js, (*shade(bell, 1.25), 230), (int(sx), int(rim)), int(bw / 14 + 1))
        pygame.draw.lines(js, (*shade(bell, 0.6), 230), False, dome, 2)
        ey = int(rim - 0.35 * bh)
        for ex in (int(ox - 0.17 * bw), int(ox + 0.17 * bw)):
            if alive:
                pygame.draw.circle(js, (40, 16, 60, 255), (ex, ey), 3)
                pygame.draw.circle(js, (255, 255, 255, 255), (ex - 1, ey - 1), 1)
            else:
                pygame.draw.line(js, (40, 16, 60, 255), (ex - 2, ey - 2), (ex + 2, ey + 2), 2)
                pygame.draw.line(js, (40, 16, 60, 255), (ex - 2, ey + 2), (ex + 2, ey - 2), 2)

        x, y = int(x), int(y)
        if alive:
            surf.blit(self.glow, self.glow.get_rect(center=(x, y)))
        surf.blit(js, (x - ox, y - oy))

    def outlined(self, surf, text, font, center, col=WHITE):
        back = font.render(text, True, OUTLINE)
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2), (-2, 2), (2, -2)):
            surf.blit(back, back.get_rect(center=(center[0] + dx, center[1] + dy)))
        img = font.render(text, True, col)
        surf.blit(img, img.get_rect(center=center))

    def draw_hud(self, surf):
        def box(s, y, font, col=WHITE):
            img = font.render(s, True, col)
            rect = img.get_rect(center=(W // 2, y))
            frame = rect.inflate(24, 12)
            surf.fill(BLACK, frame)
            pygame.draw.rect(surf, WHITE, frame, 1)
            surf.blit(img, rect)

        if self.state != "ready":
            self.outlined(surf, str(self.score), self.huge, (W // 2, 60))
        if self.paused:
            box("PAUSED", 280, self.big)
            box("P TO RESUME  -  ESC TO QUIT", 336, self.font)
        elif self.state == "ready":
            box("JELLY JET", 170, self.big)
            box("SPACE / UP / CLICK TO PULSE", 226, self.font)
            if self.best:
                box(f"BEST {self.best}", 266, self.font)
            img = self.small.render("P PAUSE    ESC QUIT", True, OUTLINE)
            surf.blit(img, img.get_rect(center=(W // 2, (SEABED + H) // 2 + 2)))
        elif self.state == "dead" and self.timer >= DEAD_TIME:
            box("WIPEOUT", 250, self.big)
            box(f"SCORE {self.score}    BEST {max(self.best, self.score)}", 306, self.font)
            y = 348
            if self.score > self.best:
                box("NEW BEST!", y, self.font, (255, 220, 120))
                y += 42
            box("SPACE / ENTER TO SWIM AGAIN", y, self.font)


def report_score(score):
    """Print the session's best score; the Buncle launcher reads this line for its leaderboard."""
    print(f"BUNCLE_SCORE {score}", flush=True)


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Jelly Jet")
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
