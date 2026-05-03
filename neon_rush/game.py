"""
game.py
-------
Full Pygame endless-runner game engine – IMPROVED VERSION.
All graphics are procedurally generated – no external assets needed.

Improvements over v1:
  - Larger, clearly distinct obstacles (rectangles) vs coins (gold circles)
  - Fixed coin collision detection – coins now properly collected
  - Game-over on obstacle hit with score/high score display
  - High score persisted in memory + saved to highscore.txt
  - Smooth lane-switch animation with ease-in-out
  - Gradual speed ramp with visual indicator
  - Bigger player for better visibility
  - "+1 COIN" score popup text effects
  - New High Score flash effect
  - Scrolling road markings for forward-motion illusion
  - Sound effects via pygame synthesised (no external files needed)
"""

import pygame
import math
import random
import os
from typing import List, Optional

# ── Palette ───────────────────────────────────────────────────────────────────
C_SKY_TOP      = (10,  14,  32)
C_SKY_BOT      = (22,  40,  80)
C_BUILDING_D   = (16,  22,  42)
C_BUILDING_L   = (22,  35,  58)
C_ROAD         = (32,  35,  42)
C_ROAD_EDGE    = (200, 200, 210)
C_SIDEWALK     = (50,  53,  63)
C_LANE_MARK    = (75,  80,  92)

C_PLAYER_BODY  = (0,   230, 255)
C_PLAYER_DARK  = (0,   150, 210)
C_PLAYER_GLOW  = (0,   255, 200)

# Obstacles: bold red/dark for barriers, orange for crates, purple for floaters
C_OBS_BARRIER  = (220,  45,  35)
C_OBS_BARRIER2 = (155,  22,  18)
C_OBS_CRATE    = (210,  90,  20)
C_OBS_CRATE2   = (148,  54,   8)
C_OBS_FLOATER  = (180,  30, 180)
C_OBS_FLOATER2 = (120,  12, 128)

# Coins: bright gold – clearly different from everything else
C_COIN         = (255, 215,   0)
C_COIN_SHINE   = (255, 255, 160)
C_COIN_DARK    = (200, 155,   0)

C_ACCENT       = (0,   220, 255)
C_WHITE        = (240, 245, 255)
C_RED          = (255,  70,  60)
C_GREEN        = (60,  220, 120)
C_YELLOW       = (255, 215,   0)

# ── Layout constants ───────────────────────────────────────────────────────────
GAME_W, GAME_H = 640, 640

LANE_COUNT          = 3
ROAD_Y_TOP          = int(GAME_H * 0.44)
ROAD_Y_BOT          = GAME_H
ROAD_LEFT           = 55
ROAD_RIGHT          = GAME_W - 55

LANE_CENTRES_NORM   = [0.26, 0.50, 0.74]   # well-spaced lanes

PLAYER_Y_BASE       = int(GAME_H * 0.76)
PLAYER_H            = 88
PLAYER_W            = 40

OBSTACLE_SPAWN_Z    = 0.02
OBSTACLE_HIT_Z      = 0.88
OBSTACLE_DESPAWN    = 1.08

COIN_SPAWN_Z        = 0.02
COIN_HIT_Z          = 0.82

HIGHSCORE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "highscore.txt")


# ── Helpers ───────────────────────────────────────────────────────────────────
def lerp(a, b, t):
    return a + (b - a) * t

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def perspective_scale(z, base):
    return base * (0.22 + 0.78 * z)

def road_x(lane_norm, z):
    horizon_cx = GAME_W / 2
    bot_cx     = ROAD_LEFT + (ROAD_RIGHT - ROAD_LEFT) * lane_norm
    return lerp(horizon_cx, bot_cx, z)

def road_y(z):
    return lerp(ROAD_Y_TOP, ROAD_Y_BOT, z)

def load_hi_score():
    try:
        with open(HIGHSCORE_FILE, "r") as f:
            return int(f.read().strip())
    except Exception:
        return 0

def save_hi_score(score):
    try:
        with open(HIGHSCORE_FILE, "w") as f:
            f.write(str(score))
    except Exception:
        pass


# ── Sound synth (no external files) ──────────────────────────────────────────
def _make_beep(freq=880, duration_ms=80, volume=0.3, wave="sine"):
    try:
        sample_rate = 44100
        n_samples   = int(sample_rate * duration_ms / 1000)
        buf         = bytearray(n_samples * 2)
        for i in range(n_samples):
            t    = i / sample_rate
            fade = min(1.0, (n_samples - i) / max(1, n_samples * 0.2))
            if wave == "sine":
                val = math.sin(2 * math.pi * freq * t)
            elif wave == "square":
                val = 1.0 if math.sin(2 * math.pi * freq * t) > 0 else -1.0
            else:
                val = (t * freq % 1.0) * 2 - 1
            sample = int(val * fade * volume * 32767)
            sample = clamp(sample, -32768, 32767)
            buf[i*2]   = sample & 0xFF
            buf[i*2+1] = (sample >> 8) & 0xFF
        return pygame.mixer.Sound(buffer=bytes(buf))
    except Exception:
        return None


class SoundManager:
    def __init__(self):
        self._coin_snd     = None
        self._gameover_snd = None
        self._newhigh_snd  = None
        try:
            pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
            self._coin_snd     = _make_beep(1200, 60,  0.22, "sine")
            self._gameover_snd = _make_beep(220,  380, 0.32, "square")
            self._newhigh_snd  = _make_beep(1500, 110, 0.28, "sine")
        except Exception:
            pass

    def play_coin(self):
        if self._coin_snd:
            try: self._coin_snd.play()
            except Exception: pass

    def play_gameover(self):
        if self._gameover_snd:
            try: self._gameover_snd.play()
            except Exception: pass

    def play_new_high(self):
        if self._newhigh_snd:
            try: self._newhigh_snd.play()
            except Exception: pass


# ── Popup text ────────────────────────────────────────────────────────────────
class PopupText:
    def __init__(self, x, y, text, colour, size=18, life=0.85):
        pygame.font.init()
        self.x, self.y  = float(x), float(y)
        self.text       = text
        self.colour     = colour
        self.life       = life
        self.max_life   = life
        try:
            self._font = pygame.font.SysFont("Consolas,monospace", size, bold=True)
        except Exception:
            self._font = pygame.font.Font(None, size)

    def update(self, dt):
        self.y    -= dt * 52
        self.life -= dt

    @property
    def alive(self):
        return self.life > 0

    def draw(self, surf):
        alpha = clamp(self.life / self.max_life, 0, 1)
        r, g, b = self.colour
        col = (int(r*alpha), int(g*alpha), int(b*alpha))
        s   = self._font.render(self.text, True, col)
        surf.blit(s, (int(self.x) - s.get_width()//2, int(self.y)))


# ── Particle ──────────────────────────────────────────────────────────────────
class Particle:
    def __init__(self, x, y, colour, vx=0, vy=0, life=0.6, size=5):
        self.x, self.y = float(x), float(y)
        self.colour    = colour
        self.vx = vx + random.uniform(-1.5, 1.5)
        self.vy = vy + random.uniform(-3, -0.5)
        self.life      = life
        self.max_life  = life
        self.size      = size

    def update(self, dt):
        self.x    += self.vx * dt * 60
        self.y    += self.vy * dt * 60
        self.vy   += 0.15
        self.life -= dt

    @property
    def alive(self):
        return self.life > 0

    def draw(self, surf):
        alpha   = clamp(self.life / self.max_life, 0, 1)
        r, g, b = self.colour
        s       = max(1, int(self.size * alpha))
        col     = (int(r*alpha), int(g*alpha), int(b*alpha))
        pygame.draw.circle(surf, col, (int(self.x), int(self.y)), s)


# ── Background ────────────────────────────────────────────────────────────────
class Background:
    def __init__(self):
        self._build_skyline()
        self._road_offset = 0.0
        self._edge_offset = 0.0

    def _build_skyline(self):
        self.buildings = []
        x = 0
        while x < GAME_W + 60:
            w = random.randint(22, 60)
            h = random.randint(45, 150)
            col = C_BUILDING_D if random.random() > 0.4 else C_BUILDING_L
            wins = []
            for wy in range(6, h - 6, 14):
                for wx in range(4, w - 4, 10):
                    lit = random.random() > 0.42
                    wins.append((wx, wy, lit))
            self.buildings.append((x, ROAD_Y_TOP - h, w, h, col, wins))
            x += w + random.randint(2, 10)

    def update(self, speed, dt):
        self._road_offset = (self._road_offset + speed * dt * 200) % 80
        self._edge_offset = (self._edge_offset + speed * dt * 40)  % GAME_H

    def draw(self, surf):
        # Sky gradient
        for y in range(ROAD_Y_TOP):
            t = y / ROAD_Y_TOP
            r = int(lerp(C_SKY_TOP[0], C_SKY_BOT[0], t))
            g = int(lerp(C_SKY_TOP[1], C_SKY_BOT[1], t))
            b = int(lerp(C_SKY_TOP[2], C_SKY_BOT[2], t))
            pygame.draw.line(surf, (r, g, b), (0, y), (GAME_W, y))

        # Buildings
        for (bx, by, bw, bh, col, wins) in self.buildings:
            pygame.draw.rect(surf, col, (bx, by, bw, bh))
            for (wx, wy, lit) in wins:
                wc = (190, 200, 90) if lit else (28, 32, 52)
                pygame.draw.rect(surf, wc, (bx+wx, by+wy, 5, 7))

        # Road base
        road_pts = [
            (ROAD_LEFT,        ROAD_Y_BOT),
            (ROAD_RIGHT,       ROAD_Y_BOT),
            (GAME_W // 2 + 55, ROAD_Y_TOP),
            (GAME_W // 2 - 55, ROAD_Y_TOP),
        ]
        pygame.draw.polygon(surf, C_ROAD, road_pts)

        # Sidewalks
        pygame.draw.polygon(surf, C_SIDEWALK, [
            (0, ROAD_Y_BOT), (ROAD_LEFT, ROAD_Y_BOT),
            (GAME_W//2-55, ROAD_Y_TOP), (0, ROAD_Y_TOP)
        ])
        pygame.draw.polygon(surf, C_SIDEWALK, [
            (ROAD_RIGHT, ROAD_Y_BOT), (GAME_W, ROAD_Y_BOT),
            (GAME_W, ROAD_Y_TOP), (GAME_W//2+55, ROAD_Y_TOP)
        ])

        # Perspective lane lines (dashed, scrolling)
        num_marks = 12
        for i in range(num_marks + 1):
            z = ((i / num_marks) - (self._road_offset / 80)) % 1.0
            if z < 0.04:
                continue
            lx1 = int(road_x(0.375, z))
            ly1 = int(road_y(z))
            lx2 = int(road_x(0.375, min(z+0.055, 1.0)))
            ly2 = int(road_y(min(z+0.055, 1.0)))
            mw  = max(1, int(perspective_scale(z, 3)))
            pygame.draw.line(surf, C_LANE_MARK, (lx1, ly1), (lx2, ly2), mw)
            rx1 = int(road_x(0.625, z))
            rx2 = int(road_x(0.625, min(z+0.055, 1.0)))
            pygame.draw.line(surf, C_LANE_MARK, (rx1, ly1), (rx2, ly2), mw)

        # Road edges
        pygame.draw.line(surf, C_ROAD_EDGE,
                         (ROAD_LEFT, ROAD_Y_BOT), (GAME_W//2-55, ROAD_Y_TOP), 2)
        pygame.draw.line(surf, C_ROAD_EDGE,
                         (ROAD_RIGHT, ROAD_Y_BOT), (GAME_W//2+55, ROAD_Y_TOP), 2)

        # Side scrolling dashes (speed/depth illusion)
        dash_col = (62, 65, 78)
        for side_x in [16, GAME_W - 16]:
            for i in range(7):
                dy = int((self._edge_offset + i * (GAME_H // 7)) % GAME_H)
                pygame.draw.line(surf, dash_col, (side_x, dy), (side_x, min(dy+28, ROAD_Y_BOT)), 2)


# ── Player ────────────────────────────────────────────────────────────────────
class Player:
    def __init__(self):
        self.lane         = 1
        self.target_lane  = 1
        self.lane_t       = 1.0
        self.prev_lane    = 1

        self.is_crouching = False
        self.is_jumping   = False
        self.jump_t       = 0.0

        self._anim_t      = 0.0
        self.alive        = True
        self.flash_t      = 0.0

    @property
    def x(self):
        lx_prev = LANE_CENTRES_NORM[self.prev_lane]
        lx_cur  = LANE_CENTRES_NORM[self.target_lane]
        norm_x  = lerp(lx_prev, lx_cur, self._ease(self.lane_t))
        return road_x(norm_x, 0.95)

    @property
    def y(self):
        base = PLAYER_Y_BASE
        if self.is_jumping:
            arc  = math.sin(self.jump_t * math.pi)
            base -= int(arc * 100)
        return base

    @property
    def height(self):
        return int(PLAYER_H * 0.52) if self.is_crouching else PLAYER_H

    @property
    def width(self):
        return int(PLAYER_W * 1.45) if self.is_crouching else PLAYER_W

    def _ease(self, t):
        return t * t * (3 - 2 * t)

    def set_lane(self, lane):
        if lane != self.target_lane:
            # Smooth mid-transition: use current interpolated position as prev
            cur_norm = lerp(LANE_CENTRES_NORM[self.prev_lane],
                            LANE_CENTRES_NORM[self.target_lane],
                            self._ease(self.lane_t))
            dists = [abs(cur_norm - LANE_CENTRES_NORM[i]) for i in range(LANE_COUNT)]
            self.prev_lane   = dists.index(min(dists))
            self.target_lane = lane
            self.lane_t      = 0.0

    def crouch(self, active):
        self.is_crouching = active

    def jump(self):
        if not self.is_jumping and not self.is_crouching:
            self.is_jumping = True
            self.jump_t     = 0.0

    def update(self, dt):
        if self.lane_t < 1.0:
            self.lane_t = min(1.0, self.lane_t + dt * 8.0)
        else:
            self.lane = self.target_lane

        if self.is_jumping:
            self.jump_t += dt * 1.7
            if self.jump_t >= 1.0:
                self.is_jumping = False
                self.jump_t     = 0.0

        self._anim_t += dt * 9.0

        if self.flash_t > 0:
            self.flash_t -= dt

    def get_rect(self):
        w, h = self.width, self.height
        x = self.x
        # Use road_y at z=0.95 for feet position – this is the SAME perspective
        # coordinate system that obstacles and coins use, fixing the Y-axis mismatch.
        # The old `self.y` (fixed PLAYER_Y_BASE pixel) did NOT align with objects
        # drawn via road_y(), so rects never overlapped vertically.
        feet_y = road_y(0.95)
        if self.is_jumping:
            arc = math.sin(self.jump_t * math.pi)
            feet_y -= int(arc * 100)
        margin = 6  # slight inset so collisions feel fair
        return pygame.Rect(int(x - w//2 + margin), int(feet_y - h + margin),
                           w - margin*2, h - margin*2)

    def draw(self, surf):
        x, y   = int(self.x), int(self.y)
        h      = self.height
        w      = self.width
        half_w = w // 2

        flash  = (self.flash_t > 0) and (int(self.flash_t * 20) % 2 == 0)
        body_c = C_RED if flash else C_PLAYER_BODY
        dark_c = C_RED if flash else C_PLAYER_DARK

        # Glow halo
        glow_surf = pygame.Surface((w + 24, h + 24), pygame.SRCALPHA)
        pygame.draw.ellipse(glow_surf, (*C_PLAYER_GLOW, 25), (0, 0, w+24, h+24))
        surf.blit(glow_surf, (x - half_w - 12, y - h - 12))

        if self.is_crouching:
            pygame.draw.ellipse(surf, dark_c, (x-half_w,   y-h,   w,   h))
            pygame.draw.ellipse(surf, body_c, (x-half_w+2, y-h+2, w-4, h-4))
            pygame.draw.circle(surf, C_WHITE, (x - 5, y - h//2), 5)
            pygame.draw.circle(surf, C_WHITE, (x + 7, y - h//2), 5)
            pygame.draw.circle(surf, (0,0,0), (x - 4, y - h//2), 2)
            pygame.draw.circle(surf, (0,0,0), (x + 8, y - h//2), 2)
        else:
            bob = int(math.sin(self._anim_t) * 2)

            # Shadow
            sw = int(w * 0.9)
            pygame.draw.ellipse(surf, (0,0,0,60), (x-sw//2, y-4, sw, 8))

            # Legs
            ls = int(math.sin(self._anim_t) * 11)
            lh = h // 3
            ly = y - lh
            pygame.draw.rect(surf, dark_c, (x-half_w//2+ls, ly, half_w//2, lh+2), border_radius=4)
            pygame.draw.rect(surf, dark_c, (x-ls,           ly, half_w//2, lh+2), border_radius=4)

            # Body
            bt   = y - h + bob
            pygame.draw.rect(surf, dark_c, (x-half_w, bt, w, int(h*0.72)), border_radius=9)
            pygame.draw.rect(surf, body_c, (x-half_w+2, bt+2, w-4, int(h*0.72)-4), border_radius=8)

            # Head
            hr = half_w + 3
            hy = bt - hr + 5
            pygame.draw.circle(surf, dark_c, (x, hy), hr)
            pygame.draw.circle(surf, body_c, (x, hy), hr - 2)

            # Eyes
            ey = hy - 2
            pygame.draw.circle(surf, C_WHITE, (x-6, ey), 5)
            pygame.draw.circle(surf, C_WHITE, (x+6, ey), 5)
            pygame.draw.circle(surf, (0,0,0), (x-5, ey), 2)
            pygame.draw.circle(surf, (0,0,0), (x+7, ey), 2)

            # Arms
            asm = int(math.cos(self._anim_t) * 9)
            ay  = bt + int(h * 0.25)
            pygame.draw.line(surf, dark_c, (x-half_w, ay), (x-half_w-14, ay+asm), 5)
            pygame.draw.line(surf, dark_c, (x+half_w, ay), (x+half_w+14, ay-asm), 5)

    def trigger_flash(self):
        self.flash_t = 0.5


# ── Obstacle ──────────────────────────────────────────────────────────────────
class Obstacle:
    TYPES = ["barrier", "crate", "floater"]

    def __init__(self, lane):
        self.lane  = lane
        self.z     = OBSTACLE_SPAWN_Z
        self.kind  = random.choice(self.TYPES)
        self.high  = (self.kind == "floater")
        if self.kind == "barrier":
            self.col, self.dark = C_OBS_BARRIER, C_OBS_BARRIER2
        elif self.kind == "crate":
            self.col, self.dark = C_OBS_CRATE, C_OBS_CRATE2
        else:
            self.col, self.dark = C_OBS_FLOATER, C_OBS_FLOATER2
        self.alive = True
        self._rot  = random.uniform(0, 360)

    def update(self, speed, dt):
        self.z    += speed * dt * 0.55
        self._rot += dt * 45
        if self.z > OBSTACLE_DESPAWN:
            self.alive = False

    def get_rect(self):
        bx, by, bw, bh = self._geometry()
        return pygame.Rect(int(bx - bw//2), int(by - bh), bw, bh)

    def _geometry(self):
        z      = self.z
        lx     = LANE_CENTRES_NORM[self.lane]
        sx     = road_x(lx, z)
        base_y = road_y(z)
        scale  = perspective_scale(z, 1.0)

        # Large obstacles – clearly visible and distinguishable
        if self.kind == "barrier":
            w = int(scale * 80)
            h = int(scale * 62)
        elif self.kind == "crate":
            w = int(scale * 72)
            h = int(scale * 72)
        else:  # floater
            w = int(scale * 62)
            h = int(scale * 52)

        y = base_y if not self.high else base_y - int(scale * 80)
        return sx, y, w, h

    def draw(self, surf):
        sx, sy, w, h = self._geometry()
        ix, iy = int(sx), int(sy)

        if w < 4 or h < 4:
            return   # too small to draw (far away)

        if self.kind == "barrier":
            # Shadow
            pygame.draw.rect(surf, (0,0,0), (ix-w//2+3, iy-h+3, w, h), border_radius=5)
            # Outer border
            pygame.draw.rect(surf, self.dark, (ix-w//2-2, iy-h-2, w+4, h+4), border_radius=7)
            # Body
            pygame.draw.rect(surf, self.col, (ix-w//2, iy-h, w, h), border_radius=6)
            # White diagonal warning stripes
            stripe_w = max(5, w // 4)
            for i in range(-1, 6):
                x0 = ix - w//2 + i * stripe_w * 2
                try:
                    pygame.draw.polygon(surf, (235, 235, 235), [
                        (x0,            iy-h),
                        (x0+stripe_w,   iy-h),
                        (x0+stripe_w-4, iy),
                        (x0-4,          iy),
                    ])
                except Exception:
                    pass
            # Redraw border to clip stripe overflow
            pygame.draw.rect(surf, self.dark, (ix-w//2, iy-h, w, h), 3, border_radius=6)
            # Support poles
            pw = max(4, int(w * 0.07))
            ph = h + 16
            pygame.draw.rect(surf, (155,155,155), (ix-w//2-pw//2, iy-ph, pw, ph), border_radius=3)
            pygame.draw.rect(surf, (155,155,155), (ix+w//2-pw//2, iy-ph, pw, ph), border_radius=3)
            # Blinking warning light on top
            blink = int(pygame.time.get_ticks() / 400) % 2 == 0
            lc = (255, 240, 0) if blink else (180, 150, 0)
            pygame.draw.circle(surf, lc, (ix, iy-h-10), max(4, pw))

        elif self.kind == "crate":
            # Shadow
            pygame.draw.rect(surf, (0,0,0), (ix-w//2+3, iy-h+3, w, h), border_radius=4)
            # Outer
            pygame.draw.rect(surf, self.dark, (ix-w//2-2, iy-h-2, w+4, h+4), border_radius=5)
            # Body
            pygame.draw.rect(surf, self.col, (ix-w//2, iy-h, w, h), border_radius=4)
            # Plank lines
            ph3 = max(2, h // 3)
            for pi in range(1, 3):
                pygame.draw.line(surf, self.dark,
                                 (ix-w//2, iy-h+pi*ph3), (ix+w//2, iy-h+pi*ph3), 2)
            # Cross bands
            pygame.draw.line(surf, self.dark, (ix-w//2, iy-h), (ix+w//2, iy),   2)
            pygame.draw.line(surf, self.dark, (ix-w//2, iy),   (ix+w//2, iy-h), 2)
            pygame.draw.rect(surf, self.dark, (ix-w//2, iy-h, w, h), 2, border_radius=4)

        else:  # floater – spinning diamond
            ang  = math.radians(self._rot)
            cx, cy = ix, iy - h // 2
            # Glow
            glow = pygame.Surface((w+18, h+18), pygame.SRCALPHA)
            pygame.draw.ellipse(glow, (*self.col, 50), (0, 0, w+18, h+18))
            surf.blit(glow, (cx-(w+18)//2, cy-(h+18)//2))
            # Outer diamond
            pts = [(cx+int(math.cos(ang+i*math.pi/2)*w//2),
                    cy+int(math.sin(ang+i*math.pi/2)*h//2)) for i in range(4)]
            pygame.draw.polygon(surf, self.dark, pts)
            # Inner
            pts2 = [(cx+int(math.cos(ang+i*math.pi/2)*(w//2-3)),
                     cy+int(math.sin(ang+i*math.pi/2)*(h//2-3))) for i in range(4)]
            pygame.draw.polygon(surf, self.col, pts2)
            # Inner inner (danger star)
            pts3 = [(cx+int(math.cos(ang+math.pi/4+i*math.pi/2)*w//4),
                     cy+int(math.sin(ang+math.pi/4+i*math.pi/2)*h//4)) for i in range(4)]
            pygame.draw.polygon(surf, self.dark, pts3)
            pygame.draw.circle(surf, self.dark, (cx, cy), max(3, w//8))


# ── Coin ──────────────────────────────────────────────────────────────────────
class Coin:
    def __init__(self, lane):
        self.lane       = lane
        self.z          = COIN_SPAWN_Z
        self._t         = random.uniform(0, math.pi * 2)
        self.alive      = True
        self.collected  = False
        self._collect_t = 0.0

    def update(self, speed, dt):
        self.z  += speed * dt * 0.55
        self._t += dt * 6
        if self.collected:
            self._collect_t += dt * 3.5
            if self._collect_t >= 1.0:
                self.alive = False
        elif self.z > OBSTACLE_DESPAWN:
            self.alive = False

    def get_rect(self):
        x, y, r = self._geometry()
        # Generous hitbox: +4px all sides so collection feels satisfying
        return pygame.Rect(int(x)-r-4, int(y)-r-4, (r+4)*2, (r+4)*2)

    def _geometry(self):
        z  = self.z
        lx = LANE_CENTRES_NORM[self.lane]
        sx = road_x(lx, z)
        sy = road_y(z) - int(perspective_scale(z, 38))
        r  = max(6, int(perspective_scale(z, 20)))   # larger coins
        return sx, sy, r

    def draw(self, surf):
        sx, sy, r = self._geometry()
        squish = abs(math.cos(self._t))
        ew     = max(2, int(r * squish))

        if self.collected:
            alpha  = max(0.0, 1.0 - self._collect_t)
            offset = int(self._collect_t * 35)
            r2     = max(1, int(r * (1.0 + self._collect_t * 0.5)))
            col    = (int(C_COIN[0]*alpha), int(C_COIN[1]*alpha), int(C_COIN[2]*alpha))
            pygame.draw.ellipse(surf, col, (int(sx)-ew, int(sy)-r2-offset, ew*2, r2*2))
        else:
            # Glow halo
            halo = pygame.Surface((r*4, r*4), pygame.SRCALPHA)
            pygame.draw.ellipse(halo, (*C_COIN, 40), (0, 0, r*4, r*4))
            surf.blit(halo, (int(sx)-r*2, int(sy)-r*2))
            # Coin face
            pygame.draw.ellipse(surf, C_COIN_DARK, (int(sx)-ew-1, int(sy)-r-1, ew*2+2, r*2+2))
            pygame.draw.ellipse(surf, C_COIN,       (int(sx)-ew,   int(sy)-r,   ew*2,   r*2))
            pygame.draw.ellipse(surf, C_COIN_SHINE, (int(sx)-ew+2, int(sy)-r+2, max(1,ew-3), r-2))
            # Glint star
            if squish > 0.6:
                pygame.draw.circle(surf, C_COIN_SHINE,
                                   (int(sx)-ew//3, int(sy)-r//3), max(1, r//4))


# ── HUD ───────────────────────────────────────────────────────────────────────
class HUD:
    def __init__(self):
        pygame.font.init()
        self._f_big   = pygame.font.SysFont("Consolas,monospace", 40, bold=True)
        self._f_med   = pygame.font.SysFont("Consolas,monospace", 23, bold=True)
        self._f_small = pygame.font.SysFont("Consolas,monospace", 16)
        self._f_title = pygame.font.SysFont("Consolas,monospace", 74, bold=True)
        self._f_sub   = pygame.font.SysFont("Consolas,monospace", 27, bold=True)

    def draw_game(self, surf, score, coins, speed, gesture, new_high_flash=0.0):
        # Top bar
        bar = pygame.Surface((GAME_W, 58), pygame.SRCALPHA)
        bar.fill((8, 12, 24, 215))
        surf.blit(bar, (0, 0))
        pygame.draw.line(surf, C_ACCENT, (0, 58), (GAME_W, 58), 1)

        # Score (centred)
        st = self._f_big.render(f"{score:08d}", True, C_ACCENT)
        surf.blit(st, (GAME_W//2 - st.get_width()//2, 9))

        # Coin count (left)
        ci = self._f_med.render("●", True, C_COIN)
        cn = self._f_med.render(f" {coins}", True, C_YELLOW)
        surf.blit(ci, (16, 17))
        surf.blit(cn, (16 + ci.get_width(), 17))

        # Speed bar (right)
        sl = self._f_small.render("SPEED", True, (120, 130, 155))
        surf.blit(sl, (GAME_W - 88, 10))
        bw2, bh2 = 70, 8
        bx2, by2 = GAME_W - 88, 28
        pygame.draw.rect(surf, (28, 33, 52), (bx2, by2, bw2, bh2), border_radius=4)
        fill = int(bw2 * min(1.0, (speed - 1.0) / 3.8))
        fc   = C_GREEN if speed < 3.0 else C_YELLOW if speed < 4.0 else C_RED
        if fill > 0:
            pygame.draw.rect(surf, fc, (bx2, by2, fill, bh2), border_radius=4)
        pygame.draw.rect(surf, C_ACCENT, (bx2, by2, bw2, bh2), 1, border_radius=4)
        sv = self._f_small.render(f"x{speed:.1f}", True, fc)
        surf.blit(sv, (bx2 + bw2 + 4, by2 - 4))

        # Gesture badge (bottom-left)
        gest_col_map = {
            "LEFT":   (52,  152, 219),
            "RIGHT":  (231,  76,  60),
            "CENTER": (46,  204, 113),
            "CROUCH": (241, 196,  15),
            "JUMP":   (155,  89, 182),
            None:     (100, 100, 100),
        }
        gcol = gest_col_map.get(gesture, (100,100,100))
        gs   = self._f_small.render(f"GESTURE: {gesture or '—'}", True, gcol)
        gx, gy = 12, GAME_H - 28
        bg2  = pygame.Surface((gs.get_width()+10, gs.get_height()+8), pygame.SRCALPHA)
        bg2.fill((10, 14, 28, 185))
        surf.blit(bg2, (gx-4, gy-4))
        surf.blit(gs, (gx, gy))

        # NEW HIGH SCORE flash
        if new_high_flash > 0:
            pulse = abs(math.sin(pygame.time.get_ticks() / 180))
            nh = self._f_sub.render("✦ NEW HIGH SCORE! ✦", True,
                                    (255, int(lerp(50, 215, pulse)), 0))
            nx = GAME_W//2 - nh.get_width()//2
            ny = 66
            gs2 = pygame.Surface((nh.get_width()+22, nh.get_height()+12), pygame.SRCALPHA)
            gs2.fill((255, 128, 0, 40))
            surf.blit(gs2, (nx-10, ny-5))
            surf.blit(nh, (nx, ny))

    def draw_gameover(self, surf, score, hi_score, coins, is_new_high):
        overlay = pygame.Surface((GAME_W, GAME_H), pygame.SRCALPHA)
        overlay.fill((4, 7, 16, 222))
        surf.blit(overlay, (0, 0))

        pygame.draw.rect(surf, C_RED, (0, 0, GAME_W, 6))
        pygame.draw.rect(surf, C_RED, (0, GAME_H-6, GAME_W, 6))

        title = self._f_title.render("GAME OVER", True, C_RED)
        surf.blit(title, (GAME_W//2 - title.get_width()//2, GAME_H//2 - 175))

        pygame.draw.line(surf, C_RED,
                         (GAME_W//2-200, GAME_H//2-118),
                         (GAME_W//2+200, GAME_H//2-118), 2)

        # Stats box
        box = pygame.Surface((382, 135), pygame.SRCALPHA)
        box.fill((15, 20, 40, 205))
        pygame.draw.rect(box, C_ACCENT, (0, 0, 382, 135), 1, border_radius=8)
        surf.blit(box, (GAME_W//2 - 191, GAME_H//2 - 110))

        best_col = (255, 120, 0) if is_new_high else C_YELLOW
        lines = [
            (f"SCORE   {score:08d}",    C_WHITE),
            (f"BEST    {hi_score:08d}", best_col),
            (f"COINS   {coins}",        C_COIN),
        ]
        for i, (txt, col) in enumerate(lines):
            s = self._f_med.render(txt, True, col)
            surf.blit(s, (GAME_W//2 - s.get_width()//2, GAME_H//2 - 94 + i * 38))

        if is_new_high:
            pulse = abs(math.sin(pygame.time.get_ticks() / 260))
            rc    = (255, int(lerp(100, 220, pulse)), 0)
            nh    = self._f_med.render("⭐  NEW HIGH SCORE!  ⭐", True, rc)
            surf.blit(nh, (GAME_W//2 - nh.get_width()//2, GAME_H//2 + 55))

        pulse2  = abs(math.sin(pygame.time.get_ticks() / 500))
        r_col   = tuple(int(c * (0.5 + 0.5*pulse2)) for c in C_ACCENT)
        restart = self._f_med.render("[ PRESS  R  TO  RESTART ]", True, r_col)
        surf.blit(restart, (GAME_W//2 - restart.get_width()//2, GAME_H//2 + 100))

    def draw_start(self, surf):
        overlay = pygame.Surface((GAME_W, GAME_H), pygame.SRCALPHA)
        overlay.fill((4, 8, 18, 185))
        surf.blit(overlay, (0, 0))

        title = self._f_title.render("NEON RUN", True, C_ACCENT)
        glow  = pygame.Surface((title.get_width()+22, title.get_height()+12), pygame.SRCALPHA)
        glow.fill((*C_ACCENT, 18))
        surf.blit(glow, (GAME_W//2 - glow.get_width()//2, GAME_H//2 - 150))
        surf.blit(title, (GAME_W//2 - title.get_width()//2, GAME_H//2 - 148))

        sub = self._f_small.render("GESTURE CONTROLLED ENDLESS RUNNER", True, C_WHITE)
        surf.blit(sub, (GAME_W//2 - sub.get_width()//2, GAME_H//2 - 62))

        pygame.draw.line(surf, C_ACCENT,
                         (GAME_W//2-205, GAME_H//2-30),
                         (GAME_W//2+205, GAME_H//2-30), 1)

        instructions = [
            ("LEAN LEFT / RIGHT",  "→  Switch lanes"),
            ("CROUCH DOWN",        "→  Roll under barriers"),
            ("RAISE BOTH HANDS",   "→  Jump over floaters"),
            ("COLLECT GOLD COINS", "→  +50 points each"),
        ]
        for i, (key, action) in enumerate(instructions):
            k = self._f_small.render(key,    True, C_YELLOW)
            a = self._f_small.render(action, True, C_WHITE)
            y = GAME_H//2 + i * 30
            surf.blit(k, (GAME_W//2 - 225, y))
            surf.blit(a, (GAME_W//2 + 5,   y))

        pulse = abs(math.sin(pygame.time.get_ticks() / 600))
        s_col = tuple(int(c*(0.5+0.5*pulse)) for c in C_ACCENT)
        start = self._f_med.render("[ PRESS  SPACE  TO  START ]", True, s_col)
        surf.blit(start, (GAME_W//2 - start.get_width()//2, GAME_H//2 + 155))


# ── Game ──────────────────────────────────────────────────────────────────────
class Game:
    STATE_START    = "start"
    STATE_PLAYING  = "playing"
    STATE_GAMEOVER = "gameover"

    def __init__(self):
        self.surface  = pygame.Surface((GAME_W, GAME_H))
        self.state    = self.STATE_START
        self.hi_score = load_hi_score()
        self.hud      = HUD()
        self.bg       = Background()
        self.sfx      = SoundManager()
        self._is_new_high    = False
        self._new_high_flash = 0.0
        self._reset()

    # ── Public ────────────────────────────────────────────────────────────────

    def update(self, gesture, dt):
        if self.state == self.STATE_START:
            if pygame.key.get_pressed()[pygame.K_SPACE]:
                self.state = self.STATE_PLAYING
            return

        if self.state == self.STATE_GAMEOVER:
            if pygame.key.get_pressed()[pygame.K_r]:
                self._reset()
                self.state = self.STATE_PLAYING
            self.bg.update(0, dt)
            return

        # ── Playing ───────────────────────────────────────────────────
        self.time_alive += dt

        # Smooth speed ramp: 1.0 → 4.8 over ~4 minutes
        self.speed = 1.0 + self.time_alive * 0.035
        self.speed = min(self.speed, 4.8)

        # Score (distance-based)
        self.score += int(dt * 110 * self.speed)

        if self._new_high_flash > 0:
            self._new_high_flash -= dt

        self.bg.update(self.speed, dt)
        self._apply_gesture(gesture)
        self.player.update(dt)

        # Spawn obstacles
        self._spawn_timer += dt
        spawn_interval = max(0.82, 1.95 - self.speed * 0.12)
        if self._spawn_timer >= spawn_interval:
            self._spawn_timer = 0.0
            self._spawn_objects()

        # Spawn coins
        self._coin_timer += dt
        if self._coin_timer >= 0.62:
            self._coin_timer = 0.0
            if random.random() < 0.62:
                self._spawn_coin()

        # Update everything
        for obs in self.obstacles:
            obs.update(self.speed, dt)
        self.obstacles = [o for o in self.obstacles if o.alive]

        for coin in self.coins:
            coin.update(self.speed, dt)
        self.coins = [c for c in self.coins if c.alive]

        for p in self.particles:
            p.update(dt)
        self.particles = [p for p in self.particles if p.alive]

        for pop in self.popups:
            pop.update(dt)
        self.popups = [p for p in self.popups if p.alive]

        # ── Obstacle collision ────────────────────────────────────────
        p_rect = self.player.get_rect()
        for obs in self.obstacles[:]:
            if obs.z < OBSTACLE_HIT_Z:
                continue
            # NOTE: Do NOT pre-filter by lane integer here.
            # player.lane only reflects the COMPLETED lane (updated after full transition),
            # so it lags behind the visual/animated position. The rect-based check is
            # authoritative – it uses the actual animated x position.
            if not p_rect.colliderect(obs.get_rect()):
                continue
            # Evasion checks
            if obs.high and self.player.is_jumping:
                continue   # jumped over floater
            if not obs.high and self.player.is_crouching:
                continue   # crouched under barrier/crate
            obs.alive = False
            self._hit_obstacle(obs)
            return   # stop update after death

        # ── Coin collision ────────────────────────────────────────────
        # Iterate over a copy so we can safely modify self.coins mid-loop
        for coin in self.coins[:]:
            if coin.collected:
                continue
            if coin.z < COIN_HIT_Z:
                continue
            # NOTE: Removed lane pre-filter – player.lane lags during transitions.
            # Rect collision alone is authoritative and uses actual screen positions.
            if not p_rect.colliderect(coin.get_rect()):
                continue
            # COLLECTED!
            coin.collected  = True
            self.coin_count += 1
            self.score      += 50
            self._spawn_collect_particles(coin)
            self.sfx.play_coin()
            cx, cy = coin.get_rect().centerx, coin.get_rect().centery
            self.popups.append(PopupText(cx, cy - 12, "+1 COIN", C_COIN, size=18, life=0.85))
            # Live high score check
            if self.score > self.hi_score:
                self.hi_score        = self.score
                self._is_new_high    = True
                self._new_high_flash = 2.5
                save_hi_score(self.hi_score)

    def draw(self, dest_surf, offset_x=0, offset_y=0):
        surf = self.surface
        surf.fill((5, 8, 18))

        self.bg.draw(surf)

        # Draw farthest first
        drawables = sorted(self.obstacles + self.coins, key=lambda o: o.z)
        for obj in drawables:
            obj.draw(surf)

        self.player.draw(surf)

        # ── DEBUG: Draw collision hitboxes ────────────────────────────
        # Toggle with D key. Visualises all rects so you can verify
        # collisions are firing correctly.
        if self._debug_rects and self.state == self.STATE_PLAYING:
            # Player hitbox – cyan outline
            pygame.draw.rect(surf, (0, 255, 255), self.player.get_rect(), 2)
            # Obstacle hitboxes – red outline (only in the active hit zone)
            for obs in self.obstacles:
                if obs.z >= OBSTACLE_HIT_Z:
                    pygame.draw.rect(surf, (255, 0, 0), obs.get_rect(), 2)
            # Coin hitboxes – yellow outline (only in the active hit zone)
            for coin in self.coins:
                if coin.z >= COIN_HIT_Z and not coin.collected:
                    pygame.draw.rect(surf, (255, 255, 0), coin.get_rect(), 2)

        for p in self.particles:
            p.draw(surf)
        for pop in self.popups:
            pop.draw(surf)

        if self.state == self.STATE_PLAYING:
            self.hud.draw_game(surf, self.score, self.coin_count,
                               self.speed, self._last_gesture,
                               self._new_high_flash)
        elif self.state == self.STATE_GAMEOVER:
            self.bg.draw(surf)
            self.player.draw(surf)
            self.hud.draw_gameover(surf, self.score, self.hi_score,
                                   self.coin_count, self._is_new_high)
        elif self.state == self.STATE_START:
            self.hud.draw_start(surf)

        dest_surf.blit(surf, (offset_x, offset_y))

    def handle_key(self, key):
        if key == pygame.K_LEFT:
            self._move_player(-1)
        elif key == pygame.K_RIGHT:
            self._move_player(1)
        elif key == pygame.K_UP:
            self.player.jump()
        elif key == pygame.K_d:
            self._debug_rects = not self._debug_rects   # toggle hitbox overlay
        elif key == pygame.K_r and self.state == self.STATE_GAMEOVER:
            self._reset()
            self.state = self.STATE_PLAYING
        elif key == pygame.K_SPACE and self.state == self.STATE_START:
            self.state = self.STATE_PLAYING

    # ── Private ───────────────────────────────────────────────────────────────

    def _reset(self):
        self.player        = Player()
        self.obstacles     = []
        self.coins         = []
        self.particles     = []
        self.popups        = []
        self.score         = 0
        self.coin_count    = 0
        self.speed         = 1.0
        self.time_alive    = 0.0
        self._spawn_timer  = 0.0
        self._coin_timer   = 0.0
        self._last_gesture = None
        self._is_new_high  = False
        self._new_high_flash = 0.0
        self._debug_rects  = True   # show hitboxes by default; toggle with D

    def _apply_gesture(self, gesture):
        self._last_gesture = gesture
        if gesture == "LEFT":
            self._move_player(-1)
        elif gesture == "RIGHT":
            self._move_player(1)
        elif gesture == "CENTER":
            if self.player.target_lane != 1:
                self.player.set_lane(1)
        self.player.crouch(gesture == "CROUCH")
        if gesture == "JUMP":
            self.player.jump()

    def _move_player(self, direction):
        new_lane = clamp(self.player.target_lane + direction, 0, LANE_COUNT - 1)
        self.player.set_lane(new_lane)

    def _spawn_objects(self):
        # Never block ALL 3 lanes → always one safe lane
        num_obs = random.choices([1, 2], weights=[0.65, 0.35])[0]
        lanes   = random.sample([0, 1, 2], num_obs)
        for lane in lanes:
            self.obstacles.append(Obstacle(lane))

    def _spawn_coin(self):
        # 30% chance: coin line (3 in a row) for fun collection streaks
        if random.random() < 0.30:
            lane = random.randint(0, LANE_COUNT - 1)
            for offset in [0.0, 0.04, 0.08]:
                c   = Coin(lane)
                c.z = COIN_SPAWN_Z + offset
                self.coins.append(c)
        else:
            self.coins.append(Coin(random.randint(0, LANE_COUNT - 1)))

    def _hit_obstacle(self, obs):
        self.player.trigger_flash()
        # Obstacle burst particles
        rx = obs.get_rect()
        cx, cy = rx.centerx, rx.centery
        for _ in range(24):
            self.particles.append(Particle(cx, cy, obs.col,
                vx=random.uniform(-5, 5), vy=random.uniform(-7, -1),
                life=0.9, size=random.randint(5, 11)))
        # Player burst particles
        px, py = self.player.x, self.player.y
        for _ in range(12):
            self.particles.append(Particle(px, py, C_PLAYER_BODY,
                vx=random.uniform(-4, 4), vy=random.uniform(-6, -1),
                life=0.7, size=random.randint(3, 7)))
        self.sfx.play_gameover()
        if self.score > self.hi_score:
            self.hi_score     = self.score
            self._is_new_high = True
            save_hi_score(self.hi_score)
            self.sfx.play_new_high()
        self.state = self.STATE_GAMEOVER

    def _spawn_collect_particles(self, coin):
        cx, cy = coin.get_rect().center
        for _ in range(10):
            self.particles.append(Particle(cx, cy, C_COIN,
                vx=random.uniform(-2.5, 2.5), vy=random.uniform(-5, -1),
                life=0.55, size=random.randint(3, 7)))
