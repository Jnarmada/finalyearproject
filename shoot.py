import pygame
import sys
import math
import random
import threading
import time
import traceback

pygame.init()

W, H = 1280, 720
screen = pygame.display.set_mode((W, H))
pygame.display.set_caption("Color Shooter")
clock = pygame.time.Clock()

FONT_HUGE = pygame.font.SysFont("Georgia", 100, bold=True)
FONT_BIG  = pygame.font.SysFont("Georgia", 60,  bold=True)
FONT_MED  = pygame.font.SysFont("Georgia", 36)
FONT_SM   = pygame.font.SysFont("Georgia", 26)
FONT_XS   = pygame.font.SysFont("Georgia", 20)

BG        = (10, 8, 20)
WHITE     = (255, 255, 255)
GOLD      = (255, 200, 50)
GRAY      = (120, 120, 130)
DARK_GRAY = (35, 32, 50)
ACCENT    = (100, 180, 255)
GREEN     = (60, 200, 100)
RED_COL   = (220, 60, 60)

COLORS = [
    ("Red",    (220,  50,  50)),
    ("Blue",   ( 50, 120, 220)),
    ("Green",  ( 50, 200,  80)),
    ("Yellow", (230, 210,  40)),
    ("Pink",   (230,  80, 180)),
    ("Cyan",   ( 40, 200, 210)),
    ("Orange", (230, 130,  40)),
    ("Purple", (150,  60, 210)),
]

# ── Shared gesture state ───────────────────────────────────────────────────
gesture_lock = threading.Lock()
gesture_data = {
    "aim_x":      W // 2,
    "aim_y":      H // 2,
    "fire":       False,
    "running":    True,
    "cam_active": False,
    "error":      "",
    "status":     "starting...",
    # Shared camera frame for PiP display (numpy array or None)
    "cam_frame":  None,
}

GESTURE_AVAILABLE = False
try:
    import cv2
    import numpy as np
    import mediapipe as mp
    GESTURE_AVAILABLE = True
    print("mediapipe + cv2 OK")
except ImportError as e:
    print(f"Import error: {e}")

# ── Gesture thread ─────────────────────────────────────────────────────────
def gesture_thread_fn():
    try:
        with gesture_lock:
            gesture_data["status"] = "opening camera..."

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            cap = cv2.VideoCapture(1)
        if not cap.isOpened():
            with gesture_lock:
                gesture_data["error"]  = "Webcam not found"
                gesture_data["status"] = "webcam failed"
            return

        cap.set(cv2.CAP_PROP_FRAME_WIDTH,  320)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 240)
        cap.set(cv2.CAP_PROP_FPS, 30)

        with gesture_lock:
            gesture_data["cam_active"] = True
            gesture_data["status"]     = "loading mediapipe..."

        solutions  = getattr(mp, "solutions", None)
        if solutions is None:
            raise RuntimeError("mediapipe.solutions not found")

        mp_hands   = solutions.hands
        mp_draw    = solutions.drawing_utils
        hands_obj  = mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=1,
            min_detection_confidence=0.6,
            min_tracking_confidence=0.6,
        )

        with gesture_lock:
            gesture_data["status"] = "running"
        print("Gesture tracking active!")

        last_fire_time  = 0.0
        # Track recent shoot gesture states for stable detection
        shoot_history   = [False] * 5

        while True:
            with gesture_lock:
                if not gesture_data["running"]:
                    break

            ret, frame = cap.read()
            if not ret or frame is None:
                time.sleep(0.02)
                continue

            frame = cv2.flip(frame, 1)
            small = cv2.resize(frame, (320, 240))
            rgb   = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            rgb.flags.writeable = False
            result = hands_obj.process(rgb)
            rgb.flags.writeable = True

            shoot_now = False

            if result.multi_hand_landmarks:
                lm = result.multi_hand_landmarks[0].landmark
                cam_h, cam_w = small.shape[:2]

                # ── Aim: index fingertip (landmark 8) ─────────────────────
                raw_x = lm[8].x
                raw_y = lm[8].y

                aim_x = int(raw_x * W)
                aim_y = int(raw_y * H)
                aim_x = max(0, min(W - 1, aim_x))
                aim_y = max(0, min(H - 1, aim_y))

                # ── SHOOT GESTURE: Index finger pointing UP ────────────────
                # Index finger: tip(8) is well ABOVE pip(6)
                # Other fingers (middle=12, ring=16, pinky=20) are curled DOWN
                # Thumb (4) can be relaxed — we don't check it
                # SHOOT = Peace/Victory sign: index+middle UP, ring+pinky curled
                # Much harder to trigger by accident while pointing to aim
                index_up  = lm[8].y  < lm[6].y  - 0.06  # index extended
                middle_up = lm[12].y < lm[10].y - 0.06  # middle extended
                ring_dn   = lm[16].y > lm[14].y + 0.03  # ring curled
                pinky_dn  = lm[20].y > lm[18].y + 0.03  # pinky curled
                shoot_now = index_up and middle_up and ring_dn and pinky_dn

                # ── Draw landmarks on webcam frame ─────────────────────────
                mp_draw.draw_landmarks(small, result.multi_hand_landmarks[0],
                                       mp_hands.HAND_CONNECTIONS)
                # Highlight index fingertip
                ix = int(raw_x * cam_w)
                iy = int(raw_y * cam_h)
                cv2.circle(small, (ix, iy), 10, (0, 255, 255), 2)
                cv2.circle(small, (ix, iy),  4, (0, 200, 0),  -1)

                label = "SHOOT! (peace sign)" if shoot_now else "Point to aim"
                col   = (0, 80, 255) if shoot_now else (0, 255, 100)
                cv2.putText(small, label, (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)

                with gesture_lock:
                    gesture_data["aim_x"] = aim_x
                    gesture_data["aim_y"] = aim_y
            else:
                cv2.putText(small, "No hand detected", (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (100, 100, 255), 2)

            # Rolling history (5 frames) → need 4/5 to trigger
            shoot_history.pop(0)
            shoot_history.append(shoot_now)
            stable_shoot = sum(shoot_history) >= 4

            now = time.time()
            if stable_shoot and (now - last_fire_time) > 0.5:
                last_fire_time = now
                with gesture_lock:
                    gesture_data["fire"] = True
                print("FIRE!")

            # ── Share frame for PiP (convert BGR→RGB for pygame) ──────────
            pip_frame = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            with gesture_lock:
                gesture_data["cam_frame"] = pip_frame

            # Small delay to not burn CPU
            time.sleep(0.01)

        cap.release()
        print("Gesture thread done")

    except Exception:
        err = traceback.format_exc()
        print("GESTURE ERROR:\n", err)
        with gesture_lock:
            gesture_data["error"]  = err.splitlines()[-1]
            gesture_data["status"] = "ERROR"

if GESTURE_AVAILABLE:
    threading.Thread(target=gesture_thread_fn, daemon=True).start()
    print("Gesture thread started")

# ── Helpers ────────────────────────────────────────────────────────────────
def txt_c(surf, text, font, color, y):
    s = font.render(text, True, color)
    surf.blit(s, (W//2 - s.get_width()//2, y))

def txt(surf, text, font, color, x, y):
    surf.blit(font.render(text, True, color), (x, y))

def draw_btn(surf, label, rect, hover=False):
    bg  = (55, 50, 80) if hover else (30, 27, 48)
    bdr = GOLD if hover else ACCENT
    pygame.draw.rect(surf, bg,  rect, border_radius=12)
    pygame.draw.rect(surf, bdr, rect, 2, border_radius=12)
    s = FONT_MED.render(label, True, WHITE)
    surf.blit(s, (rect[0]+rect[2]//2 - s.get_width()//2,
                  rect[1]+rect[3]//2 - s.get_height()//2))

def stars(surf, t):
    random.seed(7)
    for _ in range(160):
        x = random.randint(0, W)
        y = random.randint(0, H)
        b = int(80 + 60*math.sin(t*0.5 + x*0.04))
        pygame.draw.circle(surf, (b,b,b), (x,y), random.randint(1,2))

# PiP dimensions and position (bottom-right corner, above HUD)
PIP_W, PIP_H = 240, 180
PIP_X = W - PIP_W - 10
PIP_Y = H - PIP_H - 10

def draw_pip(surf):
    """Draw webcam picture-in-picture inside the pygame window."""
    with gesture_lock:
        frame = gesture_data["cam_frame"]
        cam_ok = gesture_data["cam_active"]
        status = gesture_data["status"]
        error  = gesture_data["error"]

    # Border / background box
    border = pygame.Rect(PIP_X - 3, PIP_Y - 3, PIP_W + 6, PIP_H + 6 + 20)
    pygame.draw.rect(surf, (20, 18, 35), border, border_radius=8)
    pygame.draw.rect(surf, ACCENT, border, 2, border_radius=8)

    if frame is not None:
        try:
            # numpy array (H,W,3) → pygame surface
            # pygame.surfarray expects (W,H,3) so we transpose
            pip_surface = pygame.surfarray.make_surface(
                frame.swapaxes(0, 1)
            )
            pip_scaled = pygame.transform.scale(pip_surface, (PIP_W, PIP_H))
            surf.blit(pip_scaled, (PIP_X, PIP_Y))
        except Exception:
            # Fallback: show placeholder
            pygame.draw.rect(surf, (30, 30, 60), (PIP_X, PIP_Y, PIP_W, PIP_H))
            s = FONT_XS.render("cam error", True, RED_COL)
            surf.blit(s, (PIP_X + 5, PIP_Y + PIP_H//2))
    else:
        pygame.draw.rect(surf, (20, 20, 45), (PIP_X, PIP_Y, PIP_W, PIP_H))
        if error:
            s = FONT_XS.render(error[:28], True, RED_COL)
        else:
            s = FONT_XS.render(f"Cam: {status}", True, GOLD)
        surf.blit(s, (PIP_X + 4, PIP_Y + PIP_H//2 - 10))

    # Label below the PiP box
    label = "CAM ACTIVE" if cam_ok else "NO CAM"
    lcol  = GREEN if cam_ok else GRAY
    ls = FONT_XS.render(label, True, lcol)
    surf.blit(ls, (PIP_X + PIP_W//2 - ls.get_width()//2,
                   PIP_Y + PIP_H + 3))

# ── Game objects ───────────────────────────────────────────────────────────
class TargetBall:
    def __init__(self, force_color=None):
        self.r          = random.randint(18, 32)
        self.x          = float(random.randint(self.r+50, W-self.r-50))
        self.y          = float(random.randint(80+self.r, H-self.r-40))
        speed           = random.uniform(1.5, 3.5)
        angle           = random.uniform(0, math.pi*2)
        self.vx         = math.cos(angle)*speed
        self.vy         = math.sin(angle)*speed
        if force_color is not None:
            self.cname  = force_color[0]
            self.color  = force_color[1]
        else:
            ci          = random.randint(0, len(COLORS)-1)
            self.cname  = COLORS[ci][0]
            self.color  = COLORS[ci][1]
        self.alive      = True
        self.wobble_t   = random.uniform(0, math.pi*2)
        self.wobble_spd = random.uniform(1.5, 3.0)

    def update(self, dt):
        self.x += self.vx;  self.y += self.vy
        self.wobble_t += self.wobble_spd*dt
        if self.x-self.r < 0:      self.x=float(self.r);      self.vx= abs(self.vx)
        if self.x+self.r > W:      self.x=float(W-self.r);    self.vx=-abs(self.vx)
        if self.y-self.r < 60:     self.y=float(self.r+60);   self.vy= abs(self.vy)
        if self.y+self.r > H-30:   self.y=float(H-self.r-30); self.vy=-abs(self.vy)

    def draw(self, surf, highlight=False):
        cx=int(self.x); cy=int(self.y)
        wr=self.r+int(3*math.sin(self.wobble_t))
        if highlight:
            for gw in range(5,0,-1):
                gcol=(min(255,self.color[0]+gw*30),
                      min(255,self.color[1]+gw*30),
                      min(255,self.color[2]+gw*30))
                pygame.draw.circle(surf,gcol,(cx,cy),wr+gw*4)
        pygame.draw.circle(surf,self.color,(cx,cy),wr)
        shine=(min(255,self.color[0]+80),min(255,self.color[1]+80),min(255,self.color[2]+80))
        pygame.draw.circle(surf,shine,(cx-wr//4,cy-wr//4),wr//4)
        if highlight:
            pygame.draw.circle(surf,WHITE,(cx,cy),wr,2)

    def hit(self,x,y):
        return math.hypot(self.x-x,self.y-y)<=self.r+8

class Particle:
    def __init__(self,x,y,color):
        self.x=float(x); self.y=float(y); self.color=color
        a=random.uniform(0,math.pi*2); s=random.uniform(2,8)
        self.vx=math.cos(a)*s; self.vy=math.sin(a)*s-2
        self.life=1.0; self.r=random.randint(3,8)
    def update(self,dt):
        self.x+=self.vx; self.y+=self.vy; self.vy+=0.15; self.life-=dt*1.8
    def draw(self,surf):
        if self.life<=0: return
        pygame.draw.circle(surf,self.color,(int(self.x),int(self.y)),max(1,self.r))

class Bullet:
    def __init__(self,tx,ty):
        self.x=float(W//2); self.y=float(H-40)
        dx=tx-self.x; dy=ty-self.y
        d=math.hypot(dx,dy)+0.001
        self.vx=dx/d*20; self.vy=dy/d*20; self.alive=True
    def update(self):
        self.x+=self.vx; self.y+=self.vy
        if self.x<0 or self.x>W or self.y<0 or self.y>H: self.alive=False
    def draw(self,surf):
        pygame.draw.circle(surf,GOLD, (int(self.x),int(self.y)),5)
        pygame.draw.circle(surf,WHITE,(int(self.x),int(self.y)),2)

class FlashMsg:
    def __init__(self,text,color,x,y):
        self.text=text; self.color=color
        self.x=float(x); self.y=float(y); self.life=1.0
    def update(self,dt): self.life-=dt*1.5; self.y-=1.2
    def draw(self,surf):
        if self.life<=0: return
        s=FONT_MED.render(self.text,True,self.color)
        surf.blit(s,(int(self.x)-s.get_width()//2,int(self.y)))

# ── Game ───────────────────────────────────────────────────────────────────
S_MENU="menu"; S_SHOW="show"; S_PLAY="play"; S_OVER="over"
ROUND_DURATION=30; BALLS_COUNT=14

class ShooterGame:
    def __init__(self): self.reset()

    def reset(self):
        self.state=S_MENU; self.t=0.0
        self.score=0; self.misses=0; self.hits=0; self.round=1
        self.balls=[TargetBall() for _ in range(BALLS_COUNT)]
        self.bullets=[]; self.particles=[]; self.flashes=[]
        self.aim_x=W//2; self.aim_y=H//2
        self.fire_cool=0.0; self.time_left=float(ROUND_DURATION); self.show_t=0.0
        self.target_ci=random.randint(0,len(COLORS)-1)
        self.target_name=COLORS[self.target_ci][0]
        self.target_col =COLORS[self.target_ci][1]
        self.btn_play =pygame.Rect(W//2-110,H//2+80, 220,65)
        self.btn_again=pygame.Rect(W//2-110,H//2+120,220,65)

    def _new_target(self):
        old=self.target_ci
        while self.target_ci==old:
            self.target_ci=random.randint(0,len(COLORS)-1)
        self.target_name=COLORS[self.target_ci][0]
        self.target_col =COLORS[self.target_ci][1]

    def _shoot(self):
        if self.fire_cool<=0:
            self.bullets.append(Bullet(self.aim_x,self.aim_y))
            self.fire_cool=0.3

    def update(self,dt):
        self.t+=dt
        self.fire_cool=max(0,self.fire_cool-dt)

        if self.state==S_SHOW:
            self.show_t+=dt
            if self.show_t>2.5: self.state=S_PLAY

        elif self.state==S_PLAY:
            self.time_left-=dt
            if self.time_left<=0: self.time_left=0; self.state=S_OVER

            with gesture_lock:
                cam_ok = gesture_data["cam_active"]
                gax    = gesture_data["aim_x"]
                gay    = gesture_data["aim_y"]
                fire   = gesture_data["fire"]
                if fire:
                    gesture_data["fire"]=False

            if cam_ok:
                self.aim_x=gax; self.aim_y=gay
                if fire: self._shoot()
            else:
                mx,my=pygame.mouse.get_pos()
                self.aim_x=mx; self.aim_y=my

            for b in self.balls: b.update(dt)
            alive=[b for b in self.balls if b.alive]
            # Count how many target-color balls are currently alive
            target_entry = (self.target_name, self.target_col)
            target_alive = sum(1 for b in alive if b.cname == self.target_name)
            MIN_TARGET = 4  # always keep at least this many target balls on screen
            while len(alive) < BALLS_COUNT:
                # If we're below the minimum target count, force spawn a target ball
                if target_alive < MIN_TARGET:
                    alive.append(TargetBall(force_color=target_entry))
                    target_alive += 1
                else:
                    # Spawn a random non-target color as a decoy
                    decoy_colors = [c for c in COLORS if c[0] != self.target_name]
                    alive.append(TargetBall(force_color=random.choice(decoy_colors)))
            self.balls=alive

            for blt in self.bullets: blt.update()
            self.bullets=[b for b in self.bullets if b.alive]

            for blt in self.bullets:
                if not blt.alive: continue
                for ball in self.balls:
                    if not ball.alive: continue
                    if ball.hit(blt.x,blt.y):
                        blt.alive=False; ball.alive=False
                        for _ in range(20):
                            self.particles.append(Particle(ball.x,ball.y,ball.color))
                        if ball.cname==self.target_name:
                            pts=10+self.round*2
                            self.score+=pts; self.hits+=1
                            self.flashes.append(FlashMsg(f"+{pts}",GREEN,ball.x,ball.y))
                            if self.hits%5==0:
                                self._new_target()
                                self.flashes.append(FlashMsg("NEW TARGET!",GOLD,W//2,H//2-60))
                                # Replace some existing balls with new target color
                                non_target = [b for b in self.balls if b.alive and b.cname != self.target_name]
                                random.shuffle(non_target)
                                for b in non_target[:4]:
                                    b.cname = self.target_name
                                    b.color = self.target_col
                        else:
                            self.score=max(0,self.score-5); self.misses+=1
                            self.flashes.append(FlashMsg("-5 Wrong!",RED_COL,ball.x,ball.y))
                        break

            for p in self.particles: p.update(dt)
            self.particles=[p for p in self.particles if p.life>0]
            for f in self.flashes:   f.update(dt)
            self.flashes=[f for f in self.flashes if f.life>0]

    def on_key(self,key):
        if self.state==S_PLAY and key==pygame.K_SPACE: self._shoot()
        if self.state==S_OVER  and key==pygame.K_r:    self.reset()

    def on_click(self,pos):
        if self.state==S_MENU and self.btn_play.collidepoint(pos):
            self.state=S_SHOW; self.show_t=0.0
        elif self.state==S_OVER and self.btn_again.collidepoint(pos):
            self.reset()
        elif self.state==S_PLAY:
            with gesture_lock:
                cam_ok=gesture_data["cam_active"]
            if not cam_ok:
                self.aim_x=pos[0]; self.aim_y=pos[1]; self._shoot()

    def draw(self,surf):
        surf.fill(BG); stars(surf,self.t)
        mx,my=pygame.mouse.get_pos()
        if   self.state==S_MENU: self._d_menu(surf,mx,my)
        elif self.state==S_SHOW: self._d_show(surf)
        elif self.state==S_PLAY: self._d_play(surf)
        elif self.state==S_OVER: self._d_over(surf,mx,my)
        # Draw PiP on all screens
        draw_pip(surf)

    def _d_menu(self,surf,mx,my):
        p=1.0+0.03*math.sin(self.t*2)
        ts=FONT_HUGE.render("Color Shooter",True,GOLD)
        sw=int(ts.get_width()*p); sh=int(ts.get_height()*p)
        ts=pygame.transform.scale(ts,(sw,sh))
        surf.blit(ts,(W//2-sw//2,90))
        txt_c(surf,"Move INDEX FINGER to AIM",FONT_SM,ACCENT,255)
        txt_c(surf,"Make a PEACE SIGN ✌ to SHOOT",FONT_SM,WHITE,292)
        txt_c(surf,"Shoot only the TARGET COLOR  |  Wrong = -5",FONT_XS,RED_COL,332)
        for i,(name,col) in enumerate(COLORS):
            cx=W//2-(len(COLORS)//2)*62+i*62+31
            pygame.draw.circle(surf,col,(cx,410),22)
            s=FONT_XS.render(name,True,col)
            surf.blit(s,(cx-s.get_width()//2,440))
        draw_btn(surf,"PLAY",self.btn_play,self.btn_play.collidepoint(mx,my))
        with gesture_lock:
            cam_ok=gesture_data["cam_active"]
            status=gesture_data["status"]
            error =gesture_data["error"]
        if cam_ok:
            st=FONT_XS.render("Webcam ACTIVE - gesture ON",True,GREEN)
        elif error:
            st=FONT_XS.render(f"Error: {error[:60]}",True,RED_COL)
        else:
            st=FONT_XS.render(f"Webcam: {status}",True,GOLD)
        surf.blit(st,(W//2-st.get_width()//2,H-40))

    def _d_show(self,surf):
        txt_c(surf,"SHOOT THIS COLOR",FONT_MED,WHITE,H//2-160)
        r=int(80+20*math.sin(self.t*4))
        pygame.draw.circle(surf,self.target_col,(W//2,H//2-20),r)
        shine=(min(255,self.target_col[0]+80),min(255,self.target_col[1]+80),min(255,self.target_col[2]+80))
        pygame.draw.circle(surf,shine,(W//2-r//4,H//2-20-r//4),r//4)
        pygame.draw.circle(surf,WHITE,(W//2,H//2-20),r,3)
        ts=FONT_BIG.render(self.target_name,True,self.target_col)
        surf.blit(ts,(W//2-ts.get_width()//2,H//2+90))
        prog=min(1.0,self.show_t/2.5)
        pygame.draw.rect(surf,DARK_GRAY,(W//2-150,H-60,300,16),border_radius=8)
        if prog>0:
            pygame.draw.rect(surf,self.target_col,(W//2-150,H-60,int(300*prog),16),border_radius=8)
        txt_c(surf,"Get ready...",FONT_XS,GRAY,H-40)

    def _d_play(self,surf):
        for ball in self.balls:
            ball.draw(surf,highlight=(ball.cname==self.target_name))
        for blt in self.bullets: blt.draw(surf)
        for p   in self.particles: p.draw(surf)
        for f   in self.flashes:   f.draw(surf)

        # Crosshair
        ax,ay=self.aim_x,self.aim_y
        pygame.draw.circle(surf,WHITE,(ax,ay),18,2)
        pygame.draw.circle(surf,GOLD, (ax,ay), 5)
        pygame.draw.line(surf,WHITE,(ax-28,ay),(ax-12,ay),2)
        pygame.draw.line(surf,WHITE,(ax+12,ay),(ax+28,ay),2)
        pygame.draw.line(surf,WHITE,(ax,ay-28),(ax,ay-12),2)
        pygame.draw.line(surf,WHITE,(ax,ay+12),(ax,ay+28),2)

        # HUD
        pygame.draw.rect(surf,DARK_GRAY,(0,0,W,58))
        pygame.draw.line(surf,ACCENT,(0,58),(W,58),1)
        txt(surf,"TARGET:",FONT_XS,GRAY,16,10)
        pygame.draw.circle(surf,self.target_col,(132,29),18)
        pygame.draw.circle(surf,WHITE,(132,29),18,2)
        ts=FONT_SM.render(self.target_name,True,self.target_col)
        surf.blit(ts,(158,16))
        sc=FONT_MED.render(f"Score: {self.score}",True,GOLD)
        surf.blit(sc,(W//2-sc.get_width()//2,12))
        secs=int(self.time_left)
        tcol=RED_COL if secs<=10 else WHITE
        if secs<=10:
            scale=1.0+0.15*math.sin(self.t*8)
            tr=FONT_MED.render(f"{secs}s",True,tcol)
            sw=int(tr.get_width()*scale); sh2=int(tr.get_height()*scale)
            tr=pygame.transform.scale(tr,(sw,sh2))
            surf.blit(tr,(W-sw-20,29-sh2//2))
        else:
            tr=FONT_SM.render(f"{secs}s",True,tcol)
            surf.blit(tr,(W-tr.get_width()-20,16))
        txt(surf,f"Round {self.round}",FONT_XS,ACCENT,W-150,4)
        txt(surf,f"Hits:{self.hits} Misses:{self.misses}",FONT_XS,GRAY,16,H-26)
        with gesture_lock:
            cam_ok=gesture_data["cam_active"]
        hint = "✌ PEACE SIGN = shoot  |  SPACE = shoot" if cam_ok else "CLICK or SPACE = shoot"
        hs=FONT_XS.render(hint,True,GRAY)
        surf.blit(hs,(W//2-hs.get_width()//2,H-26))

    def _d_over(self,surf,mx,my):
        panel=pygame.Rect(W//2-280,H//2-200,560,420)
        pygame.draw.rect(surf,DARK_GRAY,panel,border_radius=18)
        pygame.draw.rect(surf,GOLD,panel,2,border_radius=18)
        txt_c(surf,"TIME UP!",FONT_BIG,GOLD,H//2-180)
        txt_c(surf,f"Score: {self.score}",FONT_MED,WHITE,H//2-90)
        txt_c(surf,f"Hits: {self.hits}   Misses: {self.misses}",FONT_SM,ACCENT,H//2-30)
        acc=0 if (self.hits+self.misses)==0 else int(self.hits/(self.hits+self.misses)*100)
        txt_c(surf,f"Accuracy: {acc}%",FONT_SM,GREEN,H//2+20)
        if   self.score>=200: g,c="SHARPSHOOTER!",GOLD
        elif self.score>=100: g,c="GREAT AIM!",GREEN
        elif self.score>=50:  g,c="NICE TRY!",ACCENT
        else:                 g,c="KEEP PRACTICING!",GRAY
        txt_c(surf,g,FONT_MED,c,H//2+70)
        draw_btn(surf,"PLAY AGAIN",self.btn_again,self.btn_again.collidepoint(mx,my))
        txt_c(surf,"R = restart",FONT_XS,GRAY,H//2+200)

# ── Main ───────────────────────────────────────────────────────────────────
game=ShooterGame()
while True:
    dt=clock.tick(60)/1000.0
    for event in pygame.event.get():
        if event.type==pygame.QUIT:
            with gesture_lock: gesture_data["running"]=False
            pygame.quit(); sys.exit()
        elif event.type==pygame.KEYDOWN:
            if event.key==pygame.K_ESCAPE:
                with gesture_lock: gesture_data["running"]=False
                pygame.quit(); sys.exit()
            game.on_key(event.key)
        elif event.type==pygame.MOUSEBUTTONDOWN:
            if event.button==1: game.on_click(event.pos)
    game.update(dt)
    game.draw(screen)
    pygame.display.flip()
