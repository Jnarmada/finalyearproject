import pygame
import sys
import math
import random
import cv2
import mediapipe as mp
import threading
import numpy as np
import time

pygame.init()

W, H = 1280, 720
screen = pygame.display.set_mode((W, H))
pygame.display.set_caption("GesturePlay")
clock = pygame.time.Clock()

# ── Fonts ──────────────────────────────────────────────────────────────────
try:
    FONT_BIG   = pygame.font.SysFont("Georgia", 72, bold=True)
    FONT_MED   = pygame.font.SysFont("Georgia", 36)
    FONT_SM    = pygame.font.SysFont("Georgia", 24)
    FONT_XS    = pygame.font.SysFont("Georgia", 18)
    FONT_HUGE  = pygame.font.SysFont("Georgia", 120, bold=True)
except:
    FONT_BIG   = pygame.font.Font(None, 72)
    FONT_MED   = pygame.font.Font(None, 36)
    FONT_SM    = pygame.font.Font(None, 24)
    FONT_XS    = pygame.font.Font(None, 18)
    FONT_HUGE  = pygame.font.Font(None, 120)

# ── Colors ─────────────────────────────────────────────────────────────────
BG         = (15, 12, 25)
LANE_DARK  = (30, 22, 10)
LANE_LIGHT = (210, 160, 80)
LANE_LINE  = (180, 130, 50)
PIN_COL    = (240, 235, 220)
PIN_RED    = (200, 40, 40)
BALL_COL   = (30, 30, 80)
BALL_SHINE = (80, 80, 160)
WHITE      = (255, 255, 255)
GOLD       = (255, 200, 50)
ACCENT     = (100, 180, 255)
GREEN      = (60, 200, 100)
RED        = (220, 60, 60)
GRAY       = (120, 120, 130)
DARK_GRAY  = (40, 38, 50)
OVERLAY    = (0, 0, 0, 180)

# ── Gesture State (shared between threads) ─────────────────────────────────
gesture_lock   = threading.Lock()
gesture_data   = {
    "swing_detected": False,
    "power":          0.0,
    "wrist_y":        0.5,
    "prev_wrist_y":   0.5,
    "swing_triggered":False,
    "running":        True,
    "cam_active":     False,
}

# ── MediaPipe gesture thread ───────────────────────────────────────────────
def gesture_thread():
    mp_pose = mp.solutions.pose
    pose    = mp_pose.Pose(min_detection_confidence=0.6, min_tracking_confidence=0.6)
    cap     = cv2.VideoCapture(0)

    with gesture_lock:
        gesture_data["cam_active"] = cap.isOpened()

    while True:
        with gesture_lock:
            if not gesture_data["running"]:
                break

        ret, frame = cap.read()
        if not ret:
            time.sleep(0.05)
            continue

        frame = cv2.flip(frame, 1)
        rgb   = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        result = pose.process(rgb)

        if result.pose_landmarks:
            lm        = result.pose_landmarks.landmark
            wrist_y   = lm[16].y   # right wrist
            shoulder_y= lm[12].y   # right shoulder

            with gesture_lock:
                prev_y = gesture_data["wrist_y"]
                delta  = wrist_y - prev_y
                speed  = abs(delta)

                # Swing forward: wrist moves DOWN fast enough, below shoulder
                if (delta > 0.04
                        and wrist_y > shoulder_y + 0.05
                        and not gesture_data["swing_triggered"]):
                    gesture_data["swing_detected"]  = True
                    gesture_data["power"]           = min(speed * 20, 1.0)
                    gesture_data["swing_triggered"] = True

                if delta < -0.02:
                    gesture_data["swing_triggered"] = False

                gesture_data["wrist_y"]      = wrist_y
                gesture_data["prev_wrist_y"] = prev_y

        cv2.imshow("Gesture Cam (close this window to quit)", frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()

# Start gesture thread
g_thread = threading.Thread(target=gesture_thread, daemon=True)
g_thread.start()

# ── Pin class ──────────────────────────────────────────────────────────────
class Pin:
    def __init__(self, x, y):
        self.start_x = x
        self.start_y = y
        self.x       = float(x)
        self.y       = float(y)
        self.vx      = 0.0
        self.vy      = 0.0
        self.standing= True
        self.fall_angle = 0.0
        self.fall_speed = 0.0
        self.radius  = 14

    def knock(self, ball_vx, ball_vy, power):
        if not self.standing:
            return
        self.standing    = False
        spread           = random.uniform(-0.4, 0.4)
        self.vx          = ball_vx * 0.6 + spread * power * 8
        self.vy          = ball_vy * 0.5 + random.uniform(-2, 2)
        self.fall_speed  = random.uniform(3, 6) * power

    def update(self):
        if not self.standing:
            self.x          += self.vx
            self.y          += self.vy
            self.fall_angle += self.fall_speed
            self.vx         *= 0.95
            self.vy         *= 0.95

    def draw(self, surf, lane_x, lane_w, lane_top, lane_bot):
        if not self.standing:
            # Draw fallen pin (rotated oval)
            angle_r = math.radians(self.fall_angle)
            cx = int(self.x)
            cy = int(self.y)
            pts = []
            for a in range(0, 360, 20):
                ar = math.radians(a)
                px = cx + math.cos(ar) * 8 * math.cos(angle_r) - math.sin(ar) * 18 * math.sin(angle_r)
                py = cy + math.cos(ar) * 8 * math.sin(angle_r) + math.sin(ar) * 18 * math.cos(angle_r)
                pts.append((int(px), int(py)))
            if len(pts) >= 3:
                pygame.draw.polygon(surf, GRAY, pts)
            return

        cx = int(self.x)
        cy = int(self.y)
        # Pin body
        pygame.draw.ellipse(surf, PIN_COL, (cx - 8, cy - 22, 16, 32))
        # Red stripe
        pygame.draw.rect(surf, PIN_RED, (cx - 8, cy - 4, 16, 6))
        # Pin head
        pygame.draw.circle(surf, PIN_COL, (cx, cy - 22), 9)
        # Shadow
        pygame.draw.ellipse(surf, (20, 15, 5), (cx - 10, cy + 8, 20, 6))

    def reset(self):
        self.x          = float(self.start_x)
        self.y          = float(self.start_y)
        self.vx         = 0.0
        self.vy         = 0.0
        self.standing   = True
        self.fall_angle = 0.0
        self.fall_speed = 0.0


# ── Ball class ─────────────────────────────────────────────────────────────
class Ball:
    def __init__(self, x, y):
        self.start_x = x
        self.start_y = y
        self.x       = float(x)
        self.y       = float(y)
        self.vx      = 0.0
        self.vy      = 0.0
        self.rolling = False
        self.radius  = 20
        self.angle   = 0.0

    def throw(self, power):
        self.rolling = True
        self.vx      = random.uniform(-0.5, 0.5)
        self.vy      = -(18 + power * 12)

    def update(self, pins, lane_x, lane_w, lane_top, lane_bot):
        if not self.rolling:
            return False   # not done

        self.x      += self.vx
        self.y      += self.vy
        self.angle  += 5

        # Lane boundary drift correction
        left_edge  = lane_x + self.radius
        right_edge = lane_x + lane_w - self.radius
        if self.x < left_edge:
            self.x  = left_edge
            self.vx = abs(self.vx)
        if self.x > right_edge:
            self.x  = right_edge
            self.vx = -abs(self.vx)

        # Pin collision
        for pin in pins:
            if not pin.standing:
                continue
            dist = math.hypot(self.x - pin.x, self.y - pin.y)
            if dist < self.radius + pin.radius:
                pin.knock(self.vx, self.vy, 1.0)

        # Off top of lane → done
        if self.y < lane_top - 40:
            return True

        return False

    def reset(self):
        self.x       = float(self.start_x)
        self.y       = float(self.start_y)
        self.vx      = 0.0
        self.vy      = 0.0
        self.rolling = False
        self.angle   = 0.0

    def draw(self, surf):
        cx = int(self.x)
        cy = int(self.y)
        pygame.draw.circle(surf, BALL_COL, (cx, cy), self.radius)
        # Shine
        pygame.draw.circle(surf, BALL_SHINE, (cx - 6, cy - 6), 6)
        # Finger holes (rotate with ball)
        a = math.radians(self.angle)
        for ha in [0, 2.1, 4.2]:
            hx = cx + int(math.cos(a + ha) * 8)
            hy = cy + int(math.sin(a + ha) * 8)
            pygame.draw.circle(surf, (10, 10, 40), (hx, hy), 3)
        # Shadow
        pygame.draw.ellipse(surf, (10, 8, 3), (cx - 18, cy + 16, 36, 10))


# ── Draw helpers ───────────────────────────────────────────────────────────
def draw_lane(surf, lx, lw, lt, lb):
    # Lane background
    pygame.draw.rect(surf, LANE_DARK, (lx, lt, lw, lb - lt))
    # Wood planks
    for i in range(8):
        plank_x = lx + i * (lw // 8)
        pygame.draw.line(surf, LANE_LINE, (plank_x, lt), (plank_x, lb), 1)
    # Lane guides (arrows)
    mid = lx + lw // 2
    for dx in [-80, -40, 0, 40, 80]:
        ax = mid + dx
        ay = lb - 80
        pts = [(ax, ay - 14), (ax - 8, ay + 6), (ax + 8, ay + 6)]
        pygame.draw.polygon(surf, LANE_LINE, pts)
    # Foul line
    pygame.draw.line(surf, (220, 60, 60), (lx, lb - 40), (lx + lw, lb - 40), 3)
    # Gutters
    pygame.draw.rect(surf, (8, 6, 2), (lx - 30, lt, 30, lb - lt))
    pygame.draw.rect(surf, (8, 6, 2), (lx + lw, lt, 30, lb - lt))

def draw_text_center(surf, text, font, color, y):
    surf_t = font.render(text, True, color)
    surf.blit(surf_t, (W // 2 - surf_t.get_width() // 2, y))

def draw_text(surf, text, font, color, x, y):
    surf_t = font.render(text, True, color)
    surf.blit(surf_t, (x, y))

def draw_button(surf, text, rect, hover=False):
    col   = (50, 45, 70) if hover else (30, 27, 45)
    border= GOLD if hover else ACCENT
    pygame.draw.rect(surf, col, rect, border_radius=12)
    pygame.draw.rect(surf, border, rect, 2, border_radius=12)
    t = FONT_MED.render(text, True, WHITE)
    surf.blit(t, (rect[0] + rect[2] // 2 - t.get_width() // 2,
                  rect[1] + rect[3] // 2 - t.get_height() // 2))

def draw_stars(surf, t):
    random.seed(42)
    for _ in range(120):
        sx = random.randint(0, W)
        sy = random.randint(0, H)
        br = int(150 + 100 * math.sin(t * 0.5 + sx))
        pygame.draw.circle(surf, (br, br, br), (sx, sy), random.randint(1, 2))

def draw_score_panel(surf, score, trials_left, pins_knocked):
    panel = pygame.Rect(20, 20, 220, 120)
    pygame.draw.rect(surf, DARK_GRAY, panel, border_radius=12)
    pygame.draw.rect(surf, ACCENT, panel, 2, border_radius=12)
    draw_text(surf, "SCORE", FONT_SM, ACCENT, 35, 30)
    draw_text(surf, str(score), FONT_BIG, GOLD, 35, 55)
    draw_text(surf, f"Balls left: {trials_left}", FONT_XS, GRAY, 35, 120)

def draw_pin_count(surf, count):
    draw_text(surf, f"Pins down: {count}", FONT_SM, GREEN, W - 220, 30)


# ── Pin formation setup ────────────────────────────────────────────────────
def make_pins(lane_x, lane_w, lane_top):
    mid  = lane_x + lane_w // 2
    base = lane_top + 80
    sp   = 36   # spacing
    pins = []
    # Triangle: 4-3-2-1
    rows = [
        [(-sp*1.5, 0), (-sp*0.5, 0), (sp*0.5, 0), (sp*1.5, 0)],
        [(-sp,     sp*0.87), (0, sp*0.87), (sp, sp*0.87)],
        [(-sp*0.5, sp*1.74), (sp*0.5, sp*1.74)],
        [(0,       sp*2.6)],
    ]
    for row in rows:
        for dx, dy in row:
            pins.append(Pin(mid + dx, base + dy))
    return pins


# ── SCREEN STATES ──────────────────────────────────────────────────────────
STATE_MENU     = "menu"
STATE_INTRO    = "intro"
STATE_COUNTDOWN= "countdown"
STATE_PLAYING  = "playing"
STATE_RESULT   = "result"
STATE_GAMEOVER = "gameover"


# ── Main game class ────────────────────────────────────────────────────────
class BowlingGame:
    LANE_X  = W // 2 - 160
    LANE_W  = 320
    LANE_TOP= 40
    LANE_BOT= H - 20

    def __init__(self):
        self.reset_game()

    def reset_game(self):
        self.pins        = make_pins(self.LANE_X, self.LANE_W, self.LANE_TOP)
        self.ball        = Ball(self.LANE_X + self.LANE_W // 2, self.LANE_BOT - 60)
        self.score       = 0
        self.trials_left = 3
        self.state       = STATE_MENU
        self.anim_t      = 0.0
        self.countdown   = 3
        self.countdown_t = 0.0
        self.go_shown    = False
        self.go_t        = 0.0
        self.result_t    = 0.0
        self.knocked_this= 0
        self.total_knocked=0
        self.ball_done   = False
        self.reset_t     = 0.0
        self.resetting   = False

    def reset_round(self):
        for p in self.pins:
            p.reset()
        self.ball.reset()
        self.ball_done   = False
        self.knocked_this= 0
        self.resetting   = False

    def count_knocked(self):
        return sum(1 for p in self.pins if not p.standing)

    def update(self, dt):
        self.anim_t += dt

        if self.state == STATE_COUNTDOWN:
            self.countdown_t += dt
            if self.countdown_t >= 1.0:
                self.countdown_t = 0.0
                self.countdown  -= 1
                if self.countdown <= 0:
                    self.state   = STATE_PLAYING
                    self.go_shown= True
                    self.go_t    = 0.0

        elif self.state == STATE_PLAYING:
            if self.go_shown:
                self.go_t += dt
                if self.go_t > 1.2:
                    self.go_shown = False

            # Update physics
            for p in self.pins:
                p.update()

            if self.ball.rolling:
                done = self.ball.update(self.pins,
                                        self.LANE_X, self.LANE_W,
                                        self.LANE_TOP, self.LANE_BOT)
                if done:
                    self.ball_done    = True
                    self.knocked_this = self.count_knocked()
                    self.total_knocked+= self.knocked_this
                    self.score       += self.knocked_this * 10
                    self.trials_left -= 1
                    self.result_t     = 0.0
                    self.state        = STATE_RESULT

            # Check gesture
            with gesture_lock:
                if gesture_data["swing_detected"] and not self.ball.rolling:
                    power = gesture_data["power"]
                    gesture_data["swing_detected"] = False
                    self.ball.throw(power)

        elif self.state == STATE_RESULT:
            self.result_t += dt
            if self.result_t > 2.5:
                if self.trials_left <= 0:
                    self.state = STATE_GAMEOVER
                else:
                    self.reset_round()
                    self.state = STATE_PLAYING

    def handle_key(self, key):
        if self.state == STATE_INTRO and key == pygame.K_RETURN:
            self.state     = STATE_COUNTDOWN
            self.countdown = 3

        elif self.state == STATE_PLAYING:
            if key == pygame.K_s and not self.ball.rolling:
                # Manual trigger (keyboard fallback)
                self.ball.throw(0.8)

        elif self.state == STATE_GAMEOVER and key == pygame.K_r:
            self.reset_game()
            self.state = STATE_MENU

    def handle_click(self, pos):
        if self.state == STATE_MENU:
            bx = W // 2 - 100
            by_bowling = H // 2 + 20
            if pygame.Rect(bx, by_bowling, 200, 55).collidepoint(pos):
                self.state = STATE_INTRO

        elif self.state == STATE_INTRO:
            btn = pygame.Rect(W // 2 - 110, H // 2 + 60, 220, 60)
            if btn.collidepoint(pos):
                self.state     = STATE_COUNTDOWN
                self.countdown = 3
                self.countdown_t = 0.0

        elif self.state == STATE_GAMEOVER:
            btn = pygame.Rect(W // 2 - 100, H // 2 + 100, 200, 55)
            if btn.collidepoint(pos):
                self.reset_game()
                self.state = STATE_MENU

    def draw(self, surf):
        surf.fill(BG)
        draw_stars(surf, self.anim_t)

        if self.state == STATE_MENU:
            self._draw_menu(surf)
        elif self.state == STATE_INTRO:
            self._draw_intro(surf)
        elif self.state == STATE_COUNTDOWN:
            self._draw_countdown(surf)
        elif self.state == STATE_PLAYING:
            self._draw_game(surf)
        elif self.state == STATE_RESULT:
            self._draw_game(surf)
            self._draw_result_overlay(surf)
        elif self.state == STATE_GAMEOVER:
            self._draw_game(surf)
            self._draw_gameover(surf)

    def _draw_menu(self, surf):
        # Title
        pulse = 1.0 + 0.04 * math.sin(self.anim_t * 2)
        title = FONT_HUGE.render("GesturePlay", True, GOLD)
        sx    = int(title.get_width() * pulse)
        sy    = int(title.get_height() * pulse)
        title = pygame.transform.scale(title, (sx, sy))
        surf.blit(title, (W // 2 - sx // 2, 100))

        draw_text_center(surf, "Lets Play!", FONT_MED, WHITE, 260)

        # Three game buttons
        games    = ["🎳 Bowling", "🏸 Badminton", "🔫 Shooter"]
        colors   = [GOLD, ACCENT, GREEN]
        avail    = [True, False, False]
        bw, bh   = 220, 70
        gap      = 40
        total_w  = 3 * bw + 2 * gap
        start_x  = W // 2 - total_w // 2
        by       = H // 2 + 40

        mx, my   = pygame.mouse.get_pos()
        for i, (label, col, active) in enumerate(zip(games, colors, avail)):
            bx    = start_x + i * (bw + gap)
            rect  = pygame.Rect(bx, by, bw, bh)
            hover = rect.collidepoint(mx, my) and active
            bg    = (45, 40, 65) if hover else (25, 22, 40)
            bc    = col if active else GRAY
            alpha = 255 if active else 100

            pygame.draw.rect(surf, bg, rect, border_radius=14)
            pygame.draw.rect(surf, bc, rect, 2, border_radius=14)

            t_surf = FONT_MED.render(label, True, bc)
            surf.blit(t_surf, (bx + bw // 2 - t_surf.get_width() // 2,
                               by + bh // 2 - t_surf.get_height() // 2))

            if not active:
                soon = FONT_XS.render("coming soon", True, GRAY)
                surf.blit(soon, (bx + bw // 2 - soon.get_width() // 2, by + bh + 6))

        draw_text_center(surf, "Click Bowling to start", FONT_XS, GRAY, H - 50)

    def _draw_intro(self, surf):
        # Panel
        panel = pygame.Rect(W // 2 - 320, H // 2 - 200, 640, 420)
        pygame.draw.rect(surf, DARK_GRAY, panel, border_radius=20)
        pygame.draw.rect(surf, GOLD, panel, 2, border_radius=20)

        draw_text_center(surf, "🎳  BOWLING", FONT_BIG, GOLD, H // 2 - 180)

        instructions = [
            "Stand in front of your webcam",
            "Make sure your full upper body is visible",
            "Swing your RIGHT ARM forward like bowling",
            "Press  S  to throw manually (fallback)",
            "",
            "3 balls per round  ·  10 points per pin",
        ]
        for i, line in enumerate(instructions):
            col = ACCENT if i == 5 else WHITE
            draw_text_center(surf, line, FONT_SM, col, H // 2 - 80 + i * 34)

        mx, my = pygame.mouse.get_pos()
        btn    = pygame.Rect(W // 2 - 110, H // 2 + 160, 220, 60)
        hover  = btn.collidepoint(mx, my)
        draw_button(surf, "GET STARTED  ▶", btn, hover)

    def _draw_countdown(self, surf):
        draw_lane(surf, self.LANE_X, self.LANE_W, self.LANE_TOP, self.LANE_BOT)
        for p in self.pins:
            p.draw(surf, self.LANE_X, self.LANE_W, self.LANE_TOP, self.LANE_BOT)
        self.ball.draw(surf)

        num   = str(self.countdown) if self.countdown > 0 else "GO!"
        color = GREEN if self.countdown == 0 else GOLD
        scale = 1.0 + 0.5 * (1.0 - self.countdown_t)
        t     = FONT_HUGE.render(num, True, color)
        sx    = int(t.get_width() * scale)
        sy    = int(t.get_height() * scale)
        t     = pygame.transform.scale(t, (sx, sy))
        surf.blit(t, (W // 2 - sx // 2, H // 2 - sy // 2))

    def _draw_game(self, surf):
        draw_lane(surf, self.LANE_X, self.LANE_W, self.LANE_TOP, self.LANE_BOT)

        for p in self.pins:
            p.draw(surf, self.LANE_X, self.LANE_W, self.LANE_TOP, self.LANE_BOT)

        self.ball.draw(surf)

        draw_score_panel(surf, self.score, self.trials_left, self.knocked_this)
        draw_pin_count(surf, self.count_knocked())

        # GO! flash
        if self.go_shown:
            alpha = max(0, 1.0 - self.go_t / 1.2)
            col   = (int(GREEN[0] * alpha), int(GREEN[1] * alpha), int(GREEN[2] * alpha))
            t     = FONT_HUGE.render("GO!", True, col)
            surf.blit(t, (W // 2 - t.get_width() // 2, H // 2 - t.get_height() // 2))

        # Hint
        if not self.ball.rolling:
            hint = "Swing your arm to throw  |  S = manual throw"
            draw_text_center(surf, hint, FONT_XS, GRAY, H - 30)

    def _draw_result_overlay(self, surf):
        knocked = self.knocked_this
        if knocked == 10:
            msg   = "STRIKE!!! 🎳"
            color = GOLD
        elif knocked >= 7:
            msg   = f"{knocked} pins!  Nice!"
            color = GREEN
        elif knocked >= 4:
            msg   = f"{knocked} pins"
            color = ACCENT
        else:
            msg   = f"{knocked} pins"
            color = WHITE

        t = FONT_BIG.render(msg, True, color)
        surf.blit(t, (W // 2 - t.get_width() // 2, H // 2 - 40))

        remaining = FONT_SM.render(f"Balls remaining: {self.trials_left}", True, GRAY)
        surf.blit(remaining, (W // 2 - remaining.get_width() // 2, H // 2 + 40))

    def _draw_gameover(self, surf):
        panel = pygame.Rect(W // 2 - 260, H // 2 - 180, 520, 380)
        pygame.draw.rect(surf, DARK_GRAY, panel, border_radius=20)
        pygame.draw.rect(surf, GOLD, panel, 2, border_radius=20)

        draw_text_center(surf, "ROUND OVER", FONT_BIG, GOLD, H // 2 - 160)
        draw_text_center(surf, f"Total Score: {self.score}", FONT_MED, WHITE, H // 2 - 80)
        draw_text_center(surf, f"Pins knocked: {self.total_knocked} / 10", FONT_SM, ACCENT, H // 2 - 20)

        if self.score >= 80:
            grade, col = "AMAZING!", GOLD
        elif self.score >= 50:
            grade, col = "GREAT GAME!", GREEN
        elif self.score >= 20:
            grade, col = "GOOD TRY!", ACCENT
        else:
            grade, col = "KEEP PRACTICING!", GRAY

        draw_text_center(surf, grade, FONT_MED, col, H // 2 + 40)

        mx, my = pygame.mouse.get_pos()
        btn    = pygame.Rect(W // 2 - 100, H // 2 + 110, 200, 55)
        hover  = btn.collidepoint(mx, my)
        draw_button(surf, "PLAY AGAIN", btn, hover)

        draw_text_center(surf, "R = restart", FONT_XS, GRAY, H // 2 + 180)


# ── Main loop ──────────────────────────────────────────────────────────────
def main():
    game = BowlingGame()

    while True:
        dt = clock.tick(60) / 1000.0

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                with gesture_lock:
                    gesture_data["running"] = False
                pygame.quit()
                sys.exit()

            elif event.type == pygame.KEYDOWN:
                game.handle_key(event.key)
                if event.key == pygame.K_ESCAPE:
                    with gesture_lock:
                        gesture_data["running"] = False
                    pygame.quit()
                    sys.exit()

            elif event.type == pygame.MOUSEBUTTONDOWN:
                game.handle_click(event.pos)

        game.update(dt)
        game.draw(screen)
        pygame.display.flip()


if __name__ == "__main__":
    main()
