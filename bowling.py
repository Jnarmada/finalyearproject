"""
Gesture-Controlled Virtual Bowling Game
Controls:
  SPACE     - throw ball
  A / D     - aim left / right
  UP / DOWN - power
  R         - next roll (after ball stops)
  Q         - quit
Gesture: swing RIGHT arm downward then forward in webcam window
"""

import sys, math, random, threading, time
import pygame

# ── MediaPipe (optional) ─────────────────────────────────────────────────────
CV_AVAILABLE      = False
mp_pose_module    = None
mp_drawing_module = None
mp_PoseLandmark   = None
try:
    import cv2
    import mediapipe as _mp
    mp_pose_module    = _mp.solutions.pose
    mp_drawing_module = _mp.solutions.drawing_utils
    mp_PoseLandmark   = _mp.solutions.pose.PoseLandmark
    CV_AVAILABLE = True
    print("[INFO] MediaPipe OK - gesture mode enabled")
except Exception as e:
    print(f"[INFO] Keyboard mode only ({e})")

# ═══════════════════════════════════════════════════════════════════════════
#  CONSTANTS
# ═══════════════════════════════════════════════════════════════════════════
W, H        = 900, 700
FPS         = 60
LANE_L      = 180
LANE_R      = 720
LANE_T      = 80
LANE_B      = 630
LANE_CX     = (LANE_L + LANE_R) // 2

BALL_R      = 20
PIN_R       = 11
BALL_SX     = LANE_CX
BALL_SY     = LANE_B - 30

def make_pins():
    rows = [
        [LANE_CX],
        [LANE_CX - 22, LANE_CX + 22],
        [LANE_CX - 44, LANE_CX,      LANE_CX + 44],
        [LANE_CX - 66, LANE_CX - 22, LANE_CX + 22, LANE_CX + 66],
    ]
    pins = []
    base_y = 160
    for ri, row in enumerate(rows):
        for px in row:
            pins.append({"x": float(px), "y": float(base_y + ri*40),
                         "knocked": False, "angle": 0.0})
    return pins

# Colours
BG      = (10,  8, 25)
WOOD    = [(205,170,120),(210,178,128),(200,162,112)]
GUTTER_C= (80, 55, 35)
ARROW_C = (220,180,  0)
WHITE   = (245,242,238)
RED_S   = (210, 30, 30)
BALL_C  = ( 18, 18, 18)
SCORE_C = (255,220, 80)
GREEN   = ( 40,200, 80)
CYAN    = ( 40,220,220)
RED     = (220, 40, 40)
CROWD_C = [(40,20,60),(50,25,70),(45,22,65),(55,28,75)]

# ═══════════════════════════════════════════════════════════════════════════
#  GESTURE DETECTOR
# ═══════════════════════════════════════════════════════════════════════════
class GestureDetector:
    def __init__(self):
        self.throw_event    = threading.Event()
        self.throw_velocity = 700.0
        self.throw_angle    = 0.0
        self._stop          = False
        self.active         = False
        self._history       = []

    def start(self):
        if not CV_AVAILABLE:
            return False
        t = threading.Thread(target=self._run, daemon=True)
        t.start()
        return True

    def stop(self):
        self._stop = True

    def _run(self):
        pose = mp_pose_module.Pose(
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5)
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("[WARN] No webcam found")
            return
        self.active = True
        print("[INFO] Webcam started - show upper body, swing to bowl!")

        while not self._stop:
            ret, frame = cap.read()
            if not ret:
                break
            frame = cv2.flip(frame, 1)
            rgb   = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res   = pose.process(rgb)

            if res.pose_landmarks:
                mp_drawing_module.draw_landmarks(
                    frame, res.pose_landmarks,
                    mp_pose_module.POSE_CONNECTIONS,
                    mp_drawing_module.DrawingSpec((0,255,0), 2, 3),
                    mp_drawing_module.DrawingSpec((255,255,0), 2))
                lm = res.pose_landmarks.landmark
                w  = lm[mp_PoseLandmark.RIGHT_WRIST]
                self._history.append((w.x, w.y, time.time()))
                if len(self._history) > 20:
                    self._history.pop(0)
                self._check_throw()
                cv2.putText(frame, "Skeleton ON - Swing to bowl!",
                            (10,30), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (0,255,0), 2)
            else:
                cv2.putText(frame, "Show upper body to camera",
                            (10,30), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (0,0,255), 2)

            cv2.imshow("Gesture Cam", frame)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

        cap.release()
        cv2.destroyAllWindows()

    def _check_throw(self):
        h = self._history
        if len(h) < 10 or self.throw_event.is_set():
            return
        ys_e = [p[1] for p in h[-10:-5]]
        ys_l = [p[1] for p in h[-5:]]
        xs_e = [p[0] for p in h[-10:-5]]
        xs_l = [p[0] for p in h[-5:]]
        down    = sum(ys_l)/5 > sum(ys_e)/5 + 0.04
        forward = sum(xs_l)/5 < sum(xs_e)/5 - 0.03
        if down and forward:
            dx    = xs_e[0] - xs_l[-1]
            dy    = ys_l[-1] - ys_e[0]
            speed = math.hypot(dx, dy)
            self.throw_velocity = min(speed * 2200, 900)
            self.throw_angle    = math.atan2(dx, 1) * 0.5
            self.throw_event.set()
            self._history.clear()
            print(f"[GESTURE] Throw! vel={self.throw_velocity:.0f}")

# ═══════════════════════════════════════════════════════════════════════════
#  PARTICLE
# ═══════════════════════════════════════════════════════════════════════════
class Particle:
    def __init__(self, x, y, color):
        a = random.uniform(0, 2*math.pi)
        s = random.uniform(3, 9)
        self.x, self.y   = float(x), float(y)
        self.vx, self.vy = math.cos(a)*s, math.sin(a)*s
        self.life = self.max_life = random.randint(25, 50)
        self.color = color
        self.r = random.randint(3, 6)

    def update(self):
        self.x += self.vx
        self.y += self.vy
        self.vy += 0.2
        self.life -= 1

    def draw(self, surf):
        alpha = int(255 * self.life / self.max_life)
        s = pygame.Surface((self.r*2, self.r*2), pygame.SRCALPHA)
        pygame.draw.circle(s, (*self.color, alpha), (self.r, self.r), self.r)
        surf.blit(s, (int(self.x)-self.r, int(self.y)-self.r))

# ═══════════════════════════════════════════════════════════════════════════
#  DRAW HELPERS
# ═══════════════════════════════════════════════════════════════════════════
def draw_bg(surf):
    surf.fill(BG)
    for i, c in enumerate(CROWD_C):
        y = 490 + i*28
        pygame.draw.rect(surf, c, (0, y, W, 28))
        for hx in range(15, W, 20):
            pygame.draw.circle(surf,
                tuple(min(255,v+random.randint(-15,15)) for v in c),
                (hx, y+8), 7)
    for lx in range(220, 730, 110):
        for r in range(40, 0, -6):
            s = pygame.Surface((r*2,r*2), pygame.SRCALPHA)
            pygame.draw.circle(s, (255,250,180, max(0,60-r)), (r,r), r)
            surf.blit(s, (lx-r, 8-r))
        pygame.draw.circle(surf, (255,250,200), (lx,8), 7)
        pygame.draw.rect(surf, (80,80,80), (lx-2, 0, 4, 8))
    pygame.draw.rect(surf, GUTTER_C, (LANE_L-18, LANE_T, 18, LANE_B-LANE_T+40))
    pygame.draw.rect(surf, GUTTER_C, (LANE_R,    LANE_T, 18, LANE_B-LANE_T+40))

def draw_lane(surf):
    pw = 14
    for i, px in enumerate(range(LANE_L, LANE_R, pw)):
        pygame.draw.rect(surf, WOOD[i%3], (px, LANE_T, pw, LANE_B-LANE_T+40))
    pygame.draw.line(surf, RED, (LANE_L, LANE_B-5), (LANE_R, LANE_B-5), 3)
    ay = LANE_B - 110
    for dx in [-120,-80,-40,0,40,80,120]:
        ax = LANE_CX + dx
        pygame.draw.polygon(surf, ARROW_C,
                            [(ax,ay-10),(ax-6,ay+8),(ax+6,ay+8)])
    for dx in [-90,-50,-10,0,10,50,90]:
        pygame.draw.circle(surf, (150,110,70), (LANE_CX+dx, LANE_B-150), 4)

def draw_ball(surf, x, y):
    ix, iy = int(x), int(y)
    s = pygame.Surface((BALL_R*4, BALL_R), pygame.SRCALPHA)
    pygame.draw.ellipse(s, (0,0,0,50), (0,0,BALL_R*4,BALL_R))
    surf.blit(s, (ix-BALL_R*2, iy+BALL_R-4))
    pygame.draw.circle(surf, BALL_C, (ix,iy), BALL_R)
    pygame.draw.circle(surf, (90,90,90),   (ix-BALL_R//3, iy-BALL_R//3), BALL_R//2+1)
    pygame.draw.circle(surf, (210,210,210),(ix-BALL_R//2+1, iy-BALL_R//2+1), BALL_R//5)
    for hx,hy in [(6,-3),(-1,-10),(2,7)]:
        pygame.draw.circle(surf, (0,0,0), (ix+hx, iy+hy), 4)

def draw_pin(surf, pin):
    x, y = int(pin["x"]), int(pin["y"])
    if pin["knocked"]:
        a = pin["angle"]
        pts = [(int(x+math.cos(t*math.pi*2/10)*13+math.cos(a)*10),
                int(y+math.sin(t*math.pi*2/10)*5 +math.sin(a)*10))
               for t in range(10)]
        if len(pts) >= 3:
            pygame.draw.polygon(surf, WHITE, pts)
        return
    pygame.draw.ellipse(surf, WHITE, (x-8, y+14, 16, 9))
    pygame.draw.rect(surf,   WHITE, (x-6, y+4,  12, 12))
    pygame.draw.rect(surf,   WHITE, (x-3, y-3,   7,  9))
    pygame.draw.circle(surf, WHITE, (x, y-4), 6)
    pygame.draw.rect(surf,   RED_S, (x-6, y+6,  12, 4))

def draw_aim(surf, x, y, angle):
    for i in range(1, 20):
        t  = i/20
        px = int(x + math.sin(angle)*i*25)
        py = int(y - i*20)
        if LANE_L < px < LANE_R and py > LANE_T:
            alpha = int(180*(1-t))
            r     = max(2, int(5*(1-t)))
            s = pygame.Surface((r*2,r*2), pygame.SRCALPHA)
            pygame.draw.circle(s, (255,255,255,alpha), (r,r), r)
            surf.blit(s, (px-r, py-r))

def draw_hud(surf, frame_no, roll_no, scores, total,
             msg, gest_active, font_b, font_s):
    panel = pygame.Surface((W, 60), pygame.SRCALPHA)
    panel.fill((15,12,40,215))
    surf.blit(panel, (0,0))
    surf.blit(font_s.render(f"Frame {frame_no}/10   Roll {roll_no}/2",
                             True, SCORE_C), (10,8))
    for i, sc in enumerate(scores):
        bx = 200+i*55
        pygame.draw.rect(surf, (30,28,60), (bx,4,50,50), border_radius=4)
        pygame.draw.rect(surf, SCORE_C,    (bx,4,50,50), 1, border_radius=4)
        t = font_s.render(str(sc) if sc>=0 else "-", True, (255,255,255))
        surf.blit(t, (bx+25-t.get_width()//2, 20))
    surf.blit(font_b.render(f"TOTAL: {total}", True, GREEN), (760,10))
    status = "CAM ON" if gest_active else "KEYBOARD"
    color  = CYAN if gest_active else (140,140,140)
    surf.blit(font_s.render(status, True, color), (10,36))
    if msg:
        c  = GREEN if msg=="STRIKE!" else CYAN if msg=="SPARE!" else RED
        mt = font_b.render(msg, True, c)
        surf.blit(mt, (W//2-mt.get_width()//2, 8))

# ═══════════════════════════════════════════════════════════════════════════
#  MAIN GAME CLASS
# ═══════════════════════════════════════════════════════════════════════════
class BowlingGame:
    def __init__(self):
        pygame.init()
        self.screen  = pygame.display.set_mode((W, H))
        pygame.display.set_caption("Gesture Bowling")
        self.clock   = pygame.time.Clock()
        self.font_b  = pygame.font.SysFont("impact",   30)
        self.font_s  = pygame.font.SysFont("consolas", 17)
        self.gesture = GestureDetector()
        self.gest_on = self.gesture.start()
        self._new_game()

    def _new_game(self):
        self.pins         = make_pins()
        self.ball_x       = float(BALL_SX)
        self.ball_y       = float(BALL_SY)
        self.ball_vx      = 0.0
        self.ball_vy      = 0.0
        self.ball_moving  = False
        self.ball_hidden  = False
        self.aim          = 0.0
        self.power        = 650
        self.frame_no     = 1
        self.roll_no      = 1
        self.scores       = [-1]*10
        self.total        = 0
        self.first_knocked= 0
        self.msg          = ""
        self.msg_t        = 0
        self.particles    = []
        self.game_over    = False
        self.scored       = False
        self.gesture.throw_event.clear()

    def _throw(self, vel=None, angle=None):
        if self.ball_moving or self.ball_hidden:
            return
        v = vel   if vel   is not None else self.power
        a = angle if angle is not None else self.aim
        self.ball_vx   = math.sin(a) * v * 0.25
        self.ball_vy   = -v * 0.55
        self.ball_moving = True
        self.scored    = False

    def _count_knocked(self):
        return sum(1 for p in self.pins if p["knocked"])

    def _do_score(self):
        if self.scored:
            return
        self.scored  = True
        knocked      = self._count_knocked()
        if self.roll_no == 1:
            self.first_knocked = knocked
            if knocked == 10:
                self.msg   = "STRIKE!"
                self.msg_t = 130
                self._add(10)
                self._next_frame()
            else:
                self.msg   = "GUTTER!" if knocked == 0 else ""
                self.msg_t = 80
                self.roll_no = 2
        else:
            second = knocked - self.first_knocked
            if knocked == 10:
                self.msg   = "SPARE!"
                self.msg_t = 130
            self._add(second)
            self._next_frame()

    def _add(self, n):
        if self.frame_no <= 10:
            idx = self.frame_no - 1
            self.scores[idx] = max(self.scores[idx], 0) + n
            self.total = sum(s for s in self.scores if s >= 0)

    def _next_frame(self):
        self.frame_no += 1
        self.roll_no   = 1
        if self.frame_no > 10:
            self.game_over = True

    def _reset_ball(self):
        if self.roll_no == 1:
            self.pins = make_pins()   # new frame = fresh pins
        self.ball_x      = float(BALL_SX)
        self.ball_y      = float(BALL_SY)
        self.ball_vx     = 0.0
        self.ball_vy     = 0.0
        self.ball_moving = False
        self.ball_hidden = False
        self.scored      = False
        self.gesture.throw_event.clear()

    def _power_bar(self):
        bx, by, bw, bh = W-130, 70, 18, 190
        ratio = (self.power - 200) / 700
        fill  = int(ratio * bh)
        col   = (int(255*ratio), int(255*(1-ratio)), 40)
        pygame.draw.rect(self.screen, (25,25,50),    (bx,by,bw,bh), border_radius=4)
        pygame.draw.rect(self.screen, col, (bx,by+bh-fill,bw,fill), border_radius=4)
        pygame.draw.rect(self.screen, (255,255,255), (bx,by,bw,bh), 1, border_radius=4)
        lb = self.font_s.render("PWR", True, (255,255,255))
        self.screen.blit(lb, (bx-1, by-20))

    def _game_over_screen(self):
        ov = pygame.Surface((W,H), pygame.SRCALPHA)
        ov.fill((5,5,20,210))
        self.screen.blit(ov, (0,0))
        grade = ("PERFECT!" if self.total==300 else
                 "PRO!"     if self.total>=200 else
                 "GREAT!"   if self.total>=150 else
                 "GOOD!"    if self.total>=100 else "KEEP TRYING!")
        for i, (txt, col) in enumerate([
            ("GAME OVER",           SCORE_C),
            (f"Score: {self.total}",GREEN),
            (grade,                 CYAN),
            ("Press R to play again",(255,255,255)),
        ]):
            t = self.font_b.render(txt, True, col)
            self.screen.blit(t, (W//2-t.get_width()//2, 210+i*65))

    # ── MAIN LOOP ────────────────────────────────────────────────────────────
    def run(self):
        running = True
        while running:
            self.clock.tick(FPS)

            # Events
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False
                elif ev.type == pygame.KEYDOWN:
                    if ev.key == pygame.K_q:
                        running = False
                    elif ev.key == pygame.K_r:
                        if self.game_over:
                            self._new_game()
                        elif self.ball_hidden:
                            self._reset_ball()
                        # R does nothing while ball is still rolling
                    elif ev.key == pygame.K_SPACE:
                        if not self.ball_moving and not self.ball_hidden:
                            self._throw()

            # Aim & Power
            if not self.ball_moving and not self.ball_hidden and not self.game_over:
                keys = pygame.key.get_pressed()
                if keys[pygame.K_a]:    self.aim   -= 0.018
                if keys[pygame.K_d]:    self.aim   += 0.018
                if keys[pygame.K_UP]:   self.power  = min(900, self.power+8)
                if keys[pygame.K_DOWN]: self.power  = max(200, self.power-8)
                self.aim = max(-0.5, min(0.5, self.aim))

            # Gesture throw
            if (self.gesture.throw_event.is_set()
                    and not self.ball_moving and not self.ball_hidden):
                self._throw(self.gesture.throw_velocity,
                            self.gesture.throw_angle)
                self.gesture.throw_event.clear()

            # Ball movement
            if self.ball_moving:
                self.ball_x += self.ball_vx
                self.ball_y += self.ball_vy
                self.ball_vx *= 0.998
                self.ball_vy *= 0.998

                # Pin collision
                for pin in self.pins:
                    if not pin["knocked"]:
                        dist = math.hypot(self.ball_x-pin["x"],
                                          self.ball_y-pin["y"])
                        if dist < BALL_R + PIN_R:
                            pin["knocked"] = True
                            pin["angle"]   = random.uniform(0, 2*math.pi)
                            # chain reaction
                            for p2 in self.pins:
                                if not p2["knocked"]:
                                    d2 = math.hypot(pin["x"]-p2["x"],
                                                    pin["y"]-p2["y"])
                                    if d2 < PIN_R*3.5 and random.random()<0.55:
                                        p2["knocked"] = True
                                        p2["angle"]   = random.uniform(0,2*math.pi)
                            for _ in range(14):
                                self.particles.append(
                                    Particle(pin["x"], pin["y"],
                                             random.choice([WHITE,RED_S,ARROW_C])))

                # Wall bouncing in gutter
                if self.ball_x < LANE_L + BALL_R:
                    self.ball_x  = LANE_L + BALL_R
                    self.ball_vx = abs(self.ball_vx) * 0.3
                if self.ball_x > LANE_R - BALL_R:
                    self.ball_x  = LANE_R - BALL_R
                    self.ball_vx = -abs(self.ball_vx) * 0.3

                # Ball reached top — done
                if self.ball_y < LANE_T:
                    self._do_score()
                    self.ball_moving = False
                    self.ball_hidden = True

            # Message timer
            if self.msg_t > 0:
                self.msg_t -= 1
            else:
                self.msg = ""

            # Particles
            self.particles = [p for p in self.particles if p.life > 0]
            for p in self.particles:
                p.update()

            # ── DRAW ────────────────────────────────────────────────────────
            draw_bg(self.screen)
            draw_lane(self.screen)

            if not self.ball_moving and not self.ball_hidden:
                draw_aim(self.screen, self.ball_x, self.ball_y, self.aim)

            for pin in self.pins:
                draw_pin(self.screen, pin)

            if not self.ball_hidden:
                draw_ball(self.screen, self.ball_x, self.ball_y)

            for p in self.particles:
                p.draw(self.screen)

            draw_hud(self.screen,
                     self.frame_no, self.roll_no,
                     self.scores, self.total, self.msg,
                     self.gest_on and self.gesture.active,
                     self.font_b, self.font_s)

            if not self.ball_moving and not self.ball_hidden:
                self._power_bar()

            # Bottom hint
            if self.ball_hidden:
                ht = self.font_b.render("Ball done!  Press  R  for next roll",
                                        True, (255,220,0))
            elif self.ball_moving:
                ht = self.font_s.render("Rolling...", True, (160,160,160))
            else:
                ht = self.font_s.render(
                    "SPACE = throw   A/D = aim   UP/DOWN = power   R = reset   Q = quit",
                    True, (110,110,110))
            self.screen.blit(ht, (W//2 - ht.get_width()//2, H-34))

            if self.game_over:
                self._game_over_screen()

            pygame.display.flip()

        self.gesture.stop()
        pygame.quit()
        sys.exit()

# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("="*50)
    print("  Gesture Bowling")
    print("  SPACE=throw | A/D=aim | UP/DN=power")
    print("  R=next roll  | Q=quit")
    print("  Gesture: swing right arm down then forward")
    print("="*50)
    BowlingGame().run()
