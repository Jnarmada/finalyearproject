"""
game.py
-------
Neon-Badminton game engine – FRONT COURT VIEW.

Court layout:
  Top    -> AI opponent
  Middle -> Net (horizontal)
  Bottom -> Human player (YOU)

Shuttle travels top<->bottom; depth illusion via size scaling.
"""

import pygame
import math
import random
import os
from typing import Optional, List, Tuple
from collections import deque

# Palette
C_BG             = (4,    6,   18)
C_COURT_LINE     = (0,  190,  255)
C_COURT_LINE_DIM = (0,   70,  120)
C_NET_POST       = (0,  230,  255)
C_NET_STRAND     = (0,  160,  200)
C_SHADOW         = (0,    8,   22)

C_P1_BODY        = (0,  230,  255)
C_P1_DARK        = (0,  130,  200)
C_P1_RACKET      = (0,  255,  160)
C_P1_GLOW        = (0,  255,  200, 40)

C_P2_BODY        = (255,  70,  140)
C_P2_DARK        = (180,  30,  100)
C_P2_RACKET      = (255, 160,   60)
C_P2_GLOW        = (255,  80,  160, 40)

C_SHUTTLE        = (240, 245, 255)
C_SHUTTLE_GLOW   = (180, 220, 255)
C_TRAIL          = (80,  160, 255)
C_HIT_FLASH      = (0,   255, 200)

C_WHITE          = (230, 240, 255)
C_YELLOW         = (255, 215,   0)
C_CYAN           = (0,   230, 255)
C_MAGENTA        = (255,  70,  180)
C_GREEN          = (60,  220, 100)
C_RED            = (255,  60,   70)

# Layout
GAME_W, GAME_H = 640, 640

COURT_LEFT   = 48
COURT_RIGHT  = GAME_W - 48
COURT_TOP    = 90           # AI baseline
COURT_BOTTOM = GAME_H - 72  # Player baseline
COURT_MID_Y  = (COURT_TOP + COURT_BOTTOM) // 2
COURT_MID_X  = GAME_W // 2

NET_Y        = COURT_MID_Y
NET_HEIGHT   = 14

P_SPEED      = 420
AI_SPEED     = 310

SHUTTLE_DRAG    = 0.994
MIN_SHUTTLE_SPD = 80

WINNING_SCORE = 11
USE_SOUND     = True

HIGHSCORE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scores.txt")


def lerp(a, b, t): return a + (b - a) * t
def clamp(v, lo, hi): return max(lo, min(hi, v))


def load_scores():
    try:
        with open(HIGHSCORE_FILE) as f:
            parts = f.read().strip().split(",")
            return int(parts[0]), int(parts[1])
    except Exception:
        return 0, 0


def save_scores(p1, p2):
    try:
        with open(HIGHSCORE_FILE, "w") as f:
            f.write(f"{p1},{p2}")
    except Exception:
        pass


def _synth_tone(freq=880, dur_ms=55, vol=0.28, wave="sine", fade=0.25):
    try:
        sr  = 44100
        n   = int(sr * dur_ms / 1000)
        buf = bytearray(n * 2)
        for i in range(n):
            t   = i / sr
            env = min(1.0, (n - i) / max(1, n * fade))
            if wave == "sine":
                v = math.sin(2 * math.pi * freq * t)
            elif wave == "tri":
                v = 2 * abs((t * freq % 1.0) - 0.5) - 1
            else:
                v = 1.0 if math.sin(2 * math.pi * freq * t) > 0 else -1.0
            s = int(v * env * vol * 32767)
            s = clamp(s, -32768, 32767)
            buf[i*2]   = s & 0xFF
            buf[i*2+1] = (s >> 8) & 0xFF
        return pygame.mixer.Sound(buffer=bytes(buf))
    except Exception:
        return None


class SoundFX:
    def __init__(self):
        self._hit = self._net = self._miss = self._svo = None
        if not USE_SOUND:
            return
        try:
            pygame.mixer.init(44100, -16, 1, 512)
            self._hit  = _synth_tone(1100, 45,  0.30, "tri")
            self._net  = _synth_tone(220,  180, 0.28, "sine")
            self._miss = _synth_tone(180,  280, 0.32, "square")
            self._svo  = _synth_tone(1400, 35,  0.20, "sine")
        except Exception:
            pass

    def play(self, name):
        snd = getattr(self, f"_{name}", None)
        if snd:
            try: snd.play()
            except Exception: pass


class Particle:
    __slots__ = ("x","y","vx","vy","life","max_life","col","size")

    def __init__(self, x, y, vx, vy, col, life=0.55, size=5):
        self.x, self.y   = float(x), float(y)
        self.vx = vx + random.uniform(-1, 1)
        self.vy = vy + random.uniform(-1, 1)
        self.col, self.life, self.max_life, self.size = col, life, life, size

    def update(self, dt):
        self.x += self.vx * dt * 60
        self.y += self.vy * dt * 60
        self.life -= dt

    @property
    def alive(self): return self.life > 0

    def draw(self, surf):
        a = clamp(self.life / self.max_life, 0, 1)
        r, g, b = self.col
        pygame.draw.circle(surf, (int(r*a), int(g*a), int(b*a)),
                           (int(self.x), int(self.y)), max(1, int(self.size * a)))


class Shuttle:
    TRAIL_LEN = 28

    def __init__(self):
        self.x = float(COURT_MID_X)
        self.y = float(COURT_MID_Y)
        self.vx = self.vy = 0.0
        self.alive = True
        self.in_play = False
        self._trail: deque = deque(maxlen=self.TRAIL_LEN)
        self._glow_t = 0.0

    def _depth_scale(self, y=None) -> float:
        y = self.y if y is None else y
        t = (y - COURT_TOP) / max(1, COURT_BOTTOM - COURT_TOP)
        return lerp(0.5, 1.0, clamp(t, 0, 1))

    def serve(self, from_player: bool):
        if from_player:
            self.y  = COURT_BOTTOM - 60
            self.vy = -random.uniform(340, 440)
        else:
            self.y  = COURT_TOP + 60
            self.vy = random.uniform(340, 440)
        self.x  = COURT_MID_X + random.randint(-90, 90)
        self.vx = random.uniform(-60, 60)
        self.alive = True
        self.in_play = True
        self._trail.clear()
        self._glow_t = 0.0

    def hit(self, target_x: float, target_y: float, power: float = 1.0):
        dx   = target_x - self.x
        dy   = target_y - self.y
        dist = max(1.0, math.hypot(dx, dy))
        spd  = clamp(500 * power, 220, 720)
        self.vx = (dx / dist) * spd
        self.vy = (dy / dist) * spd
        self._glow_t = 0.55

    def update(self, dt: float) -> Optional[str]:
        if not self.in_play:
            return None
        self._trail.append((self.x, self.y))
        self._glow_t = max(0.0, self._glow_t - dt * 1.8)

        factor = SHUTTLE_DRAG ** (dt * 60)
        self.vx *= factor
        self.vy *= factor

        if abs(self.vy) < MIN_SHUTTLE_SPD:
            self.vy = math.copysign(MIN_SHUTTLE_SPD, self.vy)

        self.x += self.vx * dt
        self.y += self.vy * dt

        # Net collision
        if abs(self.y - NET_Y) < NET_HEIGHT // 2 + 5:
            return "net"

        if self.y < COURT_TOP - 35:
            return "out_top"
        if self.y > COURT_BOTTOM + 35:
            return "out_bottom"
        if self.x < COURT_LEFT - 35:
            return "out_left"
        if self.x > COURT_RIGHT + 35:
            return "out_right"
        return None

    def draw(self, surf: pygame.Surface):
        if not self.in_play:
            return
        sc = self._depth_scale()
        n  = len(self._trail)
        for i, (tx, ty) in enumerate(self._trail):
            alpha = (i / max(n, 1)) ** 1.6
            ts    = self._depth_scale(ty)
            r, g, b = C_TRAIL
            size  = max(1, int(7 * alpha * ts))
            pygame.draw.circle(surf,
                               (int(r*alpha*0.7), int(g*alpha*0.7), int(b*alpha*0.7)),
                               (int(tx), int(ty)), size)

        ix, iy = int(self.x), int(self.y)
        radius = max(4, int(11 * sc))

        if self._glow_t > 0:
            gs   = int(34 * self._glow_t * sc)
            glow = pygame.Surface((gs*2, gs*2), pygame.SRCALPHA)
            pygame.draw.circle(glow, (*C_HIT_FLASH, int(90 * self._glow_t)), (gs, gs), gs)
            surf.blit(glow, (ix - gs, iy - gs))

        vlen = math.hypot(self.vx, self.vy)
        if vlen > 0:
            tx_dir = -self.vx / vlen
            ty_dir = -self.vy / vlen
            for k in range(5):
                fa    = math.radians(-35 + k * 17.5)
                fx    = tx_dir * math.cos(fa) - ty_dir * math.sin(fa)
                fy    = tx_dir * math.sin(fa) + ty_dir * math.cos(fa)
                fl    = int((8 + k * 2) * sc)
                alp   = 200 - k * 25
                pygame.draw.line(surf, (*C_SHUTTLE, alp),
                                 (ix, iy), (ix + int(fx*fl), iy + int(fy*fl)),
                                 max(1, int(2 * sc)))

        pygame.draw.circle(surf, C_SHUTTLE_GLOW, (ix, iy), radius)
        pygame.draw.circle(surf, C_WHITE,         (ix, iy), max(2, radius - 2))


class PlayerBase:
    def __init__(self, baseline_y: float, is_player: bool,
                 body_col, dark_col, racket_col, glow_col, label: str):
        self.x           = float(COURT_MID_X)
        self.baseline_y  = baseline_y
        self.is_player   = is_player
        self.body_col    = body_col
        self.dark_col    = dark_col
        self.racket_col  = racket_col
        self.glow_col    = glow_col
        self.label       = label
        self.swing_t     = 0.0
        self.swing_dir   = 1
        self._anim_t     = 0.0
        self._flash_t    = 0.0

    @property
    def y(self): return self.baseline_y

    def trigger_swing(self, direction: int = 1):
        self.swing_t  = 1.0
        self.swing_dir = direction
        self._flash_t = 0.28

    def update(self, dt: float):
        self._anim_t += dt * 7
        if self.swing_t > 0:
            self.swing_t = max(0.0, self.swing_t - dt * 4.5)
        if self._flash_t > 0:
            self._flash_t = max(0.0, self._flash_t - dt)

    def _racket_pos(self) -> Tuple[float, float]:
        swing_offset_x = math.sin(self.swing_t * math.pi) * 44 * self.swing_dir
        ry = self.baseline_y - 32 if self.is_player else self.baseline_y + 32
        return self.x + swing_offset_x, ry

    def can_hit(self, shuttle: Shuttle) -> bool:
        if not shuttle.in_play:
            return False
        rx, ry = self._racket_pos()
        return math.hypot(shuttle.x - rx, shuttle.y - ry) < 65

    def draw(self, surf: pygame.Surface):
        x = int(self.x)
        y = int(self.baseline_y)
        flash = self._flash_t > 0 and int(self._flash_t * 20) % 2 == 0
        bc = C_WHITE if flash else self.body_col
        dc = C_WHITE if flash else self.dark_col

        # Glow halo
        gs   = 40
        glow = pygame.Surface((gs*4, gs*2), pygame.SRCALPHA)
        pygame.draw.ellipse(glow, self.glow_col, (0, 0, gs*4, gs*2))
        surf.blit(glow, (x - gs*2, y - gs))

        bob = int(math.sin(self._anim_t) * 2)
        bw, bh = 50, 40
        pygame.draw.ellipse(surf, dc, (x - bw//2 - 2, y - bh//2 + bob - 2, bw+4, bh+4))
        pygame.draw.ellipse(surf, bc, (x - bw//2,     y - bh//2 + bob,     bw,   bh))

        # Head
        hoy = -26 if self.is_player else 26
        pygame.draw.circle(surf, dc, (x, y + hoy + bob), 15)
        pygame.draw.circle(surf, bc, (x, y + hoy + bob), 13)

        # Eyes
        eoy = -3 if self.is_player else 3
        for ex_off in (-5, 5):
            pygame.draw.circle(surf, C_WHITE, (x + ex_off, y + hoy + eoy + bob), 4)
            pygame.draw.circle(surf, (0, 0, 0), (x + ex_off, y + hoy + eoy + bob), 2)

        # Racket arm
        rx, ry = self._racket_pos()
        arm_sy = y + (-16 if self.is_player else 16)
        pygame.draw.line(surf, dc, (x, int(arm_sy)), (int(rx), int(ry)), 4)

        # Racket head
        rw, rh = 16, 22
        swing_a = math.degrees(math.atan2(ry - arm_sy, rx - x))
        rs = pygame.Surface((rw*2+8, rh*2+8), pygame.SRCALPHA)
        pygame.draw.ellipse(rs, (*self.racket_col, 210), (0, 0, rw*2+6, rh*2+6))
        pygame.draw.ellipse(rs, (*self.racket_col, 80),  (4, 4, rw*2-2, rh*2-2))
        for xi in range(1, 4):
            xp = 4 + xi * (rw*2 // 4)
            pygame.draw.line(rs, (*self.racket_col, 120), (xp, 5), (xp, rh*2+2), 1)
        for yi in range(1, 5):
            yp = 4 + yi * (rh*2 // 5)
            pygame.draw.line(rs, (*self.racket_col, 120), (5, yp), (rw*2+2, yp), 1)
        pygame.draw.ellipse(rs, (*self.racket_col, 255), (0, 0, rw*2+6, rh*2+6), 2)
        rotated = pygame.transform.rotate(rs, -swing_a - 90)
        rr = rotated.get_rect(center=(int(rx), int(ry)))
        surf.blit(rotated, rr)

        # Label
        font = pygame.font.SysFont("Consolas,monospace", 15, bold=True)
        label_y = y - 55 if self.is_player else y + 42
        ls  = font.render(self.label, True, self.body_col)
        lbg = pygame.Surface((ls.get_width()+14, ls.get_height()+8), pygame.SRCALPHA)
        lbg.fill((0, 0, 0, 150))
        surf.blit(lbg, (x - ls.get_width()//2 - 7, label_y - 4))
        surf.blit(ls,  (x - ls.get_width()//2,     label_y))


class HumanPlayer(PlayerBase):
    def __init__(self):
        super().__init__(
            baseline_y=COURT_BOTTOM, is_player=True,
            body_col=C_P1_BODY, dark_col=C_P1_DARK,
            racket_col=C_P1_RACKET, glow_col=C_P1_GLOW, label="YOU",
        )
        self._target_x = float(COURT_MID_X)

    def apply_gesture(self, gesture: str, dt: float):
        margin = 32
        cl, cr = COURT_LEFT + margin, COURT_RIGHT - margin
        if gesture == "LEFT":
            self._target_x = cl + 40
        elif gesture == "RIGHT":
            self._target_x = cr - 40
        elif gesture == "CENTER":
            self._target_x = (cl + cr) // 2
        dx  = self._target_x - self.x
        spd = P_SPEED * dt
        self.x = self.x + math.copysign(min(abs(dx), spd), dx) if abs(dx) >= spd else self._target_x
        self.x = clamp(self.x, cl, cr)


class AIPlayer(PlayerBase):
    def __init__(self):
        super().__init__(
            baseline_y=COURT_TOP, is_player=False,
            body_col=C_P2_BODY, dark_col=C_P2_DARK,
            racket_col=C_P2_RACKET, glow_col=C_P2_GLOW, label="AI",
        )
        self._difficulty   = 0.80
        self._react_lag    = 0.16
        self._lag_timer    = 0.0
        self._target_x     = float(COURT_MID_X)
        self._ready_to_hit = False

    def scale_difficulty(self, rally_len: int):
        self._difficulty = clamp(0.65 + rally_len * 0.018, 0.65, 0.97)

    def update_ai(self, shuttle: Shuttle, dt: float):
        margin = 32
        cl, cr = COURT_LEFT + margin, COURT_RIGHT - margin

        if shuttle.in_play and shuttle.y < COURT_MID_Y:
            pred_x = shuttle.x + shuttle.vx * 0.15
            self._lag_timer += dt
            if self._lag_timer >= self._react_lag:
                self._target_x = lerp(self._target_x,
                                      clamp(pred_x, cl, cr),
                                      clamp(dt * 4.5, 0, 1))
        else:
            self._target_x = lerp(self._target_x, float(COURT_MID_X), dt * 2.0)

        dx  = self._target_x - self.x
        spd = AI_SPEED * dt * self._difficulty
        self.x = self.x + math.copysign(min(abs(dx), spd), dx) if abs(dx) >= spd else self._target_x
        self.x = clamp(self.x, cl, cr)

        if shuttle.in_play and shuttle.y < COURT_MID_Y:
            rx, ry = self._racket_pos()
            if math.hypot(shuttle.x - rx, shuttle.y - ry) < 68:
                self._ready_to_hit = True

        self.update(dt)

    def compute_hit_target(self) -> Tuple[float, float]:
        jitter_x = random.uniform(-130, 80) * (1.0 - self._difficulty)
        tgt_x = clamp(COURT_MID_X + random.uniform(-160, 160) + jitter_x,
                       COURT_LEFT + 20, COURT_RIGHT - 20)
        return tgt_x, COURT_BOTTOM - 60


class Court:
    def __init__(self):
        self._cache: Optional[pygame.Surface] = None

    def _build(self) -> pygame.Surface:
        surf = pygame.Surface((GAME_W, GAME_H))
        surf.fill(C_BG)

        # Background gradient
        for y in range(GAME_H):
            t = y / GAME_H
            pygame.draw.line(surf,
                             (int(lerp(4, 10, t)), int(lerp(8, 18, t)), int(lerp(22, 40, t))),
                             (0, y), (GAME_W, y))

        # Court surface
        for y in range(COURT_TOP, COURT_BOTTOM + 1):
            t = (y - COURT_TOP) / (COURT_BOTTOM - COURT_TOP)
            pygame.draw.line(surf,
                             (int(lerp(5, 12, t)), int(lerp(18, 38, t)), int(lerp(15, 28, t))),
                             (COURT_LEFT, y), (COURT_RIGHT, y))

        # Outer boundary
        pygame.draw.rect(surf, C_COURT_LINE,
                         (COURT_LEFT, COURT_TOP,
                          COURT_RIGHT - COURT_LEFT, COURT_BOTTOM - COURT_TOP), 2)

        # Center vertical line
        pygame.draw.line(surf, C_COURT_LINE_DIM,
                         (COURT_MID_X, COURT_TOP), (COURT_MID_X, COURT_BOTTOM), 1)

        cspan = COURT_BOTTOM - COURT_TOP

        # Short service lines
        for frac in [0.22, 0.78]:
            sy = COURT_TOP + int(cspan * frac)
            pygame.draw.line(surf, C_COURT_LINE_DIM,
                             (COURT_LEFT, sy), (COURT_RIGHT, sy), 1)

        # Long service lines (near baselines)
        for frac in [0.05, 0.95]:
            sy = COURT_TOP + int(cspan * frac)
            pygame.draw.line(surf, C_COURT_LINE_DIM,
                             (COURT_LEFT, sy), (COURT_RIGHT, sy), 1)

        # Subtle vertical grid
        for xi in range(1, 8):
            fx = int(COURT_LEFT + xi / 8 * (COURT_RIGHT - COURT_LEFT))
            # draw with manual alpha via dim color
            pygame.draw.line(surf, (0, 50, 90), (fx, COURT_TOP), (fx, COURT_BOTTOM), 1)

        # Net band
        net_l, net_r = COURT_LEFT, COURT_RIGHT
        net_top  = NET_Y - NET_HEIGHT // 2
        net_bot  = NET_Y + NET_HEIGHT // 2

        # Net shadow
        net_bg = pygame.Surface((net_r - net_l, NET_HEIGHT + 8), pygame.SRCALPHA)
        net_bg.fill((0, 0, 0, 100))
        surf.blit(net_bg, (net_l, net_top - 4))

        # Net horizontal strands
        for i in range(5):
            ny = net_top + i * (NET_HEIGHT // 4)
            col = (0, int(lerp(100, 180, i/4)), int(lerp(150, 220, i/4)))
            pygame.draw.line(surf, col, (net_l, ny), (net_r, ny), 1)

        # Net vertical strands
        for xi in range(net_l, net_r + 1, 18):
            pygame.draw.line(surf, (0, 100, 140), (xi, net_top), (xi, net_bot), 1)

        # Net top tape
        pygame.draw.line(surf, C_NET_POST, (net_l, net_top), (net_r, net_top), 3)

        # Posts
        for px in [net_l - 4, net_r - 2]:
            pygame.draw.rect(surf, C_NET_POST, (px, net_top - 4, 6, NET_HEIGHT + 8))

        # Court area labels
        fn = pygame.font.SysFont("Consolas,monospace", 11)
        ai_lbl  = fn.render("AI COURT", True, (0, 80, 110))
        ply_lbl = fn.render("YOUR COURT", True, (0, 100, 80))
        surf.blit(ai_lbl,  (COURT_LEFT + 6, COURT_TOP + 6))
        surf.blit(ply_lbl, (COURT_LEFT + 6, COURT_BOTTOM - 18))

        return surf

    def draw(self, surf: pygame.Surface):
        if self._cache is None:
            self._cache = self._build()
        surf.blit(self._cache, (0, 0))


class HUD:
    def __init__(self):
        pygame.font.init()
        self._f_score = pygame.font.SysFont("Consolas,monospace", 46, bold=True)
        self._f_label = pygame.font.SysFont("Consolas,monospace", 14)
        self._f_med   = pygame.font.SysFont("Consolas,monospace", 20, bold=True)
        self._f_big   = pygame.font.SysFont("Consolas,monospace", 62, bold=True)
        self._f_sub   = pygame.font.SysFont("Consolas,monospace", 22, bold=True)
        self._f_hint  = pygame.font.SysFont("Consolas,monospace", 13)
        self._f_rally = pygame.font.SysFont("Consolas,monospace", 13)
        self._f_event = pygame.font.SysFont("Consolas,monospace", 24, bold=True)
        self._event_text = ""
        self._event_col  = C_WHITE
        self._event_t    = 0.0

    def trigger_event(self, text: str, col):
        self._event_text = text
        self._event_col  = col
        self._event_t    = 1.8

    def update(self, dt: float):
        self._event_t = max(0.0, self._event_t - dt)

    def draw_game(self, surf: pygame.Surface,
                  p1_score: int, p2_score: int, rally: int, shake: float):
        bar = pygame.Surface((GAME_W, 55), pygame.SRCALPHA)
        bar.fill((4, 7, 20, 230))
        surf.blit(bar, (0, 0))
        pygame.draw.line(surf, C_COURT_LINE, (0, 55), (GAME_W, 55), 1)

        # YOU label + score
        you_lbl = self._f_label.render("YOU", True, C_CYAN)
        surf.blit(you_lbl, (GAME_W//2 - 95 - you_lbl.get_width(), 8))
        p1s = self._f_score.render(str(p1_score), True, C_CYAN)
        surf.blit(p1s, (GAME_W//2 - 80 - p1s.get_width(), 8))

        div = self._f_score.render(":", True, (50, 70, 110))
        surf.blit(div, (GAME_W//2 - div.get_width()//2, 8))

        # AI label + score
        ai_lbl = self._f_label.render("AI", True, C_MAGENTA)
        surf.blit(ai_lbl, (GAME_W//2 + 82, 8))
        p2s = self._f_score.render(str(p2_score), True, C_MAGENTA)
        surf.blit(p2s, (GAME_W//2 + 82, 8))

        if rally > 2:
            col = C_YELLOW if rally >= 6 else (160, 210, 255)
            rc  = self._f_rally.render(f"RALLY x{rally}", True, col)
            surf.blit(rc, (GAME_W//2 - rc.get_width()//2, 40))

        ws = self._f_label.render(f"First to {WINNING_SCORE}", True, (50, 70, 110))
        surf.blit(ws, (GAME_W - ws.get_width() - 8, 4))

        # Event text
        if self._event_t > 0:
            alpha = clamp(self._event_t / 0.5, 0, 1)
            es    = self._f_event.render(self._event_text, True, self._event_col)
            ex    = GAME_W//2 - es.get_width()//2
            ey    = GAME_H//2 - 22
            bg    = pygame.Surface((es.get_width()+24, es.get_height()+12), pygame.SRCALPHA)
            bg.fill((0, 0, 0, int(150 * alpha)))
            surf.blit(bg, (ex - 12, ey - 6))
            a_surf = es.copy()
            a_surf.set_alpha(int(255 * min(alpha, 1)))
            surf.blit(a_surf, (ex, ey))

    def draw_start(self, surf: pygame.Surface):
        overlay = pygame.Surface((GAME_W, GAME_H), pygame.SRCALPHA)
        overlay.fill((3, 5, 16, 220))
        surf.blit(overlay, (0, 0))

        title  = self._f_big.render("NEON",  True, C_CYAN)
        title2 = self._f_big.render("SMASH", True, C_MAGENTA)
        surf.blit(title,  (GAME_W//2 - title.get_width()//2,  GAME_H//2 - 210))
        surf.blit(title2, (GAME_W//2 - title2.get_width()//2, GAME_H//2 - 148))

        sub = self._f_sub.render("GESTURE BADMINTON", True, C_WHITE)
        surf.blit(sub, (GAME_W//2 - sub.get_width()//2, GAME_H//2 - 65))

        pygame.draw.line(surf, C_COURT_LINE,
                         (GAME_W//2 - 210, GAME_H//2 - 28),
                         (GAME_W//2 + 210, GAME_H//2 - 28), 1)

        tips = [
            ("LEAN LEFT / RIGHT", "-> Move player left/right"),
            ("SWING WRIST FAST",  "-> Hit shuttle"),
            ("  <- -> keys",      "-> Keyboard move"),
            ("  SPACE",           "-> Serve / hit shuttle"),
        ]
        for i, (k, v) in enumerate(tips):
            ks = self._f_hint.render(k, True, C_YELLOW)
            vs = self._f_hint.render(v, True, C_WHITE)
            y  = GAME_H//2 + i * 28
            surf.blit(ks, (GAME_W//2 - 200, y))
            surf.blit(vs, (GAME_W//2 + 10,  y))

        pulse = abs(math.sin(pygame.time.get_ticks() / 600))
        sc    = tuple(int(c*(0.5+0.5*pulse)) for c in C_CYAN)
        start = self._f_sub.render("[ PRESS SPACE TO START ]", True, sc)
        surf.blit(start, (GAME_W//2 - start.get_width()//2, GAME_H//2 + 168))

    def draw_gameover(self, surf: pygame.Surface,
                      p1_score: int, p2_score: int, p1_wins: int, p2_wins: int):
        overlay = pygame.Surface((GAME_W, GAME_H), pygame.SRCALPHA)
        overlay.fill((3, 5, 16, 240))
        surf.blit(overlay, (0, 0))

        winner = "YOU WIN!" if p1_score >= WINNING_SCORE else "AI WINS!"
        w_col  = C_GREEN   if p1_score >= WINNING_SCORE else C_RED

        pygame.draw.rect(surf, w_col, (0, 0, GAME_W, 5))
        pygame.draw.rect(surf, w_col, (0, GAME_H-5, GAME_W, 5))

        wt = self._f_big.render(winner, True, w_col)
        surf.blit(wt, (GAME_W//2 - wt.get_width()//2, GAME_H//2 - 195))

        box = pygame.Surface((340, 120), pygame.SRCALPHA)
        box.fill((10, 15, 40, 215))
        pygame.draw.rect(box, C_COURT_LINE, (0, 0, 340, 120), 1, border_radius=8)
        surf.blit(box, (GAME_W//2 - 170, GAME_H//2 - 108))

        sc1 = self._f_score.render(str(p1_score), True, C_CYAN)
        sc2 = self._f_score.render(str(p2_score), True, C_MAGENTA)
        mid = self._f_score.render("-", True, (80, 100, 140))
        y_sc = GAME_H//2 - 85
        surf.blit(sc1, (GAME_W//2 - 110, y_sc))
        surf.blit(mid, (GAME_W//2 - mid.get_width()//2, y_sc))
        surf.blit(sc2, (GAME_W//2 + 60,  y_sc))

        wl = self._f_med.render(f"You {p1_wins}-{p2_wins} AI", True, C_WHITE)
        surf.blit(wl, (GAME_W//2 - wl.get_width()//2, GAME_H//2 + 30))

        pulse = abs(math.sin(pygame.time.get_ticks() / 500))
        rc    = tuple(int(c*(0.5+0.5*pulse)) for c in C_CYAN)
        rt    = self._f_sub.render("[ R ] REMATCH    [ ESC ] QUIT", True, rc)
        surf.blit(rt, (GAME_W//2 - rt.get_width()//2, GAME_H//2 + 116))

    def draw_serve_prompt(self, surf: pygame.Surface, is_player1: bool):
        who = "YOUR" if is_player1 else "AI's"
        txt = self._f_med.render(f"{who} SERVE  Press SPACE", True, C_YELLOW)
        bg  = pygame.Surface((txt.get_width()+24, txt.get_height()+12), pygame.SRCALPHA)
        bg.fill((8, 12, 30, 200))
        x = GAME_W//2 - txt.get_width()//2 - 12
        y = GAME_H//2 - 32
        surf.blit(bg, (x, y))
        surf.blit(txt, (x+12, y+6))


class ScreenEffect:
    def __init__(self):
        self.shake_t   = 0.0
        self.flash_col = None
        self.flash_t   = 0.0

    def trigger_hit(self, strong: bool = False):
        self.shake_t   = 0.22 if strong else 0.12
        self.flash_col = C_HIT_FLASH
        self.flash_t   = 0.12

    def trigger_score(self, player_scored: bool):
        self.flash_col = C_GREEN if player_scored else C_RED
        self.flash_t   = 0.38
        self.shake_t   = 0.30

    def update(self, dt: float):
        self.shake_t = max(0.0, self.shake_t - dt)
        self.flash_t = max(0.0, self.flash_t - dt)

    def get_offset(self) -> Tuple[int, int]:
        if self.shake_t <= 0:
            return 0, 0
        mag = int(self.shake_t * 10)
        return random.randint(-mag, mag), random.randint(-mag, mag)

    def draw_flash(self, surf: pygame.Surface):
        if self.flash_t > 0 and self.flash_col:
            alpha   = int(clamp(self.flash_t / 0.38, 0, 1) * 55)
            overlay = pygame.Surface((GAME_W, GAME_H), pygame.SRCALPHA)
            overlay.fill((*self.flash_col, alpha))
            surf.blit(overlay, (0, 0))


class Game:
    STATE_START    = "start"
    STATE_PLAYING  = "playing"
    STATE_SERVE    = "serve"
    STATE_GAMEOVER = "gameover"

    def __init__(self):
        self.surface  = pygame.Surface((GAME_W, GAME_H))
        self.state    = self.STATE_START
        self.court    = Court()
        self.hud      = HUD()
        self.sfx      = SoundFX()
        self.effects  = ScreenEffect()
        self.p1_wins  = 0
        self.p2_wins  = 0
        self._reset_match()

    def update(self, gesture: str, state: dict, dt: float):
        self.effects.update(dt)
        self.hud.update(dt)
        dt = min(dt, 0.05)

        if self.state == self.STATE_START:
            if pygame.key.get_pressed()[pygame.K_SPACE] or \
               state.get("hit_left") or state.get("hit_right"):
                self.state = self.STATE_SERVE
                self._serving_player = 1
            return

        if self.state == self.STATE_GAMEOVER:
            if pygame.key.get_pressed()[pygame.K_r]:
                self._reset_match()
                self.state = self.STATE_SERVE
                self._serving_player = 1
            return

        if self.state == self.STATE_SERVE:
            self._serve_timer += dt
            if self._serving_player == 1:
                if pygame.key.get_pressed()[pygame.K_SPACE] or \
                   state.get("hit_left") or state.get("hit_right"):
                    self._do_serve(player1=True)
            else:
                if self._serve_timer >= 1.2:
                    self._do_serve(player1=False)
            self.player1.apply_gesture(gesture, dt)
            self.player1.update(dt)
            self.player2.update_ai(self.shuttle, dt)
            return

        # PLAYING
        self._rally_time += dt
        self.player1.apply_gesture(gesture, dt)
        self.player1.update(dt)
        self.player2.scale_difficulty(self._rally_len)
        self.player2.update_ai(self.shuttle, dt)

        result = self.shuttle.update(dt)
        if result:
            self._handle_shuttle_result(result)
            return

        # Human hit – only when shuttle is in LOWER HALF (player's side)
        hit_triggered = state.get("hit_left") or state.get("hit_right")
        shuttle_low   = self.shuttle.y > COURT_MID_Y

        if hit_triggered and shuttle_low and self.player1.can_hit(self.shuttle):
            power = clamp((state.get("lw_vel", 0) + state.get("rw_vel", 0)) / 0.06, 0.8, 1.5)
            tgt_x = clamp(COURT_MID_X + random.uniform(-190, 190),
                          COURT_LEFT + 20, COURT_RIGHT - 20)
            tgt_y = COURT_TOP + random.uniform(20, 100)
            self.shuttle.hit(tgt_x, tgt_y, power=power)
            self.player1.trigger_swing(direction=1)
            self.effects.trigger_hit(strong=(power > 1.2))
            self.sfx.play("hit")
            self._rally_len  += 1
            self._last_hit_by = 1

        elif pygame.key.get_pressed()[pygame.K_SPACE]:
            if shuttle_low and self.player1.can_hit(self.shuttle) and self._kb_hit_cool <= 0:
                tgt_x = clamp(COURT_MID_X + random.uniform(-170, 170),
                              COURT_LEFT + 20, COURT_RIGHT - 20)
                tgt_y = COURT_TOP + random.uniform(20, 100)
                self.shuttle.hit(tgt_x, tgt_y, power=1.0)
                self.player1.trigger_swing()
                self.effects.trigger_hit()
                self.sfx.play("hit")
                self._rally_len  += 1
                self._last_hit_by = 1
                self._kb_hit_cool = 0.38

        self._kb_hit_cool = max(0.0, self._kb_hit_cool - dt)

        # AI hit – only when shuttle is in UPPER HALF (AI's side)
        shuttle_high = self.shuttle.y < COURT_MID_Y
        if self.player2._ready_to_hit and self._last_hit_by != 2 and shuttle_high:
            rx, ry = self.player2._racket_pos()
            if math.hypot(self.shuttle.x - rx, self.shuttle.y - ry) < 70:
                tgt_x, tgt_y = self.player2.compute_hit_target()
                power        = random.uniform(0.85, 1.25)
                self.shuttle.hit(tgt_x, tgt_y, power=power)
                self.player2.trigger_swing(direction=-1)
                self.effects.trigger_hit()
                self.sfx.play("hit")
                self._rally_len  += 1
                self._last_hit_by = 2
        self.player2._ready_to_hit = False

        for p in self.particles:
            p.update(dt)
        self.particles = [p for p in self.particles if p.alive]

    def draw(self, dest_surf: pygame.Surface, offset_x: int = 0, offset_y: int = 0):
        ox, oy = self.effects.get_offset()
        surf   = self.surface
        surf.fill(C_BG)

        self.court.draw(surf)

        # Shadows
        for pl, by in [(self.player1, COURT_BOTTOM), (self.player2, COURT_TOP)]:
            sx = int(pl.x)
            sy = by + (8 if pl.is_player else -8)
            pygame.draw.ellipse(surf, (0, 6, 18), (sx - 26, sy - 5, 52, 10))

        self.player2.draw(surf)
        self.player1.draw(surf)
        self.shuttle.draw(surf)

        for p in self.particles:
            p.draw(surf)

        self.effects.draw_flash(surf)

        if self.state in (self.STATE_PLAYING, self.STATE_SERVE):
            self.hud.draw_game(surf, self.p1_score, self.p2_score,
                               self._rally_len, self.effects.shake_t)
            if self.state == self.STATE_SERVE:
                self.hud.draw_serve_prompt(surf, self._serving_player == 1)

        elif self.state == self.STATE_START:
            self.court.draw(surf)
            self.hud.draw_start(surf)

        elif self.state == self.STATE_GAMEOVER:
            self.hud.draw_gameover(surf, self.p1_score, self.p2_score,
                                   self.p1_wins, self.p2_wins)

        dest_surf.blit(surf, (offset_x + ox, offset_y + oy))

    def handle_key(self, key: int):
        if key == pygame.K_r and self.state == self.STATE_GAMEOVER:
            self._reset_match()
            self.state = self.STATE_SERVE
            self._serving_player = 1

    def _reset_match(self):
        self.player1  = HumanPlayer()
        self.player2  = AIPlayer()
        self.shuttle  = Shuttle()
        self.particles: List[Particle] = []
        self.p1_score = 0
        self.p2_score = 0
        self._rally_len      = 0
        self._rally_time     = 0.0
        self._last_hit_by    = 0
        self._serve_timer    = 0.0
        self._serving_player = 1
        self._kb_hit_cool    = 0.0

    def _do_serve(self, player1: bool):
        self.shuttle.serve(from_player=player1)
        self._last_hit_by  = 1 if player1 else 2
        self._rally_len    = 0
        self._serve_timer  = 0.0
        self.state         = self.STATE_PLAYING

    def _handle_shuttle_result(self, result: str):
        self.shuttle.in_play = False

        if result == "net":
            self.sfx.play("net")
            if self._last_hit_by == 1:
                self._award_point(player2=True, reason="NET! Point to AI")
            else:
                self._award_point(player2=False, reason="NET! Point to YOU")

        elif result == "out_top":
            # Passed AI's baseline -> player scores
            self._award_point(player2=False, reason="POINT WON!")

        elif result == "out_bottom":
            # Passed player's baseline -> AI scores
            self._award_point(player2=True, reason="POINT LOST")

        elif result in ("out_left", "out_right"):
            if self._last_hit_by == 1:
                self._award_point(player2=True, reason="OUT! Point to AI")
            else:
                self._award_point(player2=False, reason="POINT WON!")

        for _ in range(20):
            self.particles.append(Particle(
                self.shuttle.x, self.shuttle.y,
                vx=random.uniform(-5, 5), vy=random.uniform(-5, 5),
                col=C_SHUTTLE_GLOW, life=0.7, size=5,
            ))

        self._check_game_over()

    def _award_point(self, player2: bool, reason: str = ""):
        if player2:
            self.p2_score += 1
            self.effects.trigger_score(player_scored=False)
            self.sfx.play("miss")
            self._serving_player = 2
            self.hud.trigger_event(reason or "POINT LOST", C_RED)
        else:
            self.p1_score += 1
            self.effects.trigger_score(player_scored=True)
            self.sfx.play("svo")
            self._serving_player = 1
            self.hud.trigger_event(reason or "POINT WON!", C_GREEN)

    def _check_game_over(self):
        if self.p1_score >= WINNING_SCORE or self.p2_score >= WINNING_SCORE:
            if self.p1_score >= WINNING_SCORE:
                self.p1_wins += 1
            else:
                self.p2_wins += 1
            save_scores(self.p1_wins, self.p2_wins)
            self.state = self.STATE_GAMEOVER
        else:
            self.state        = self.STATE_SERVE
            self._serve_timer = 0.0
            self._rally_len   = 0
