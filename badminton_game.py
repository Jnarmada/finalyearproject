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
pygame.display.set_caption("GesturePlay - Badminton")
clock = pygame.time.Clock()

def mf(sz, bold=False):
    for n in ["Segoe UI","Verdana","Arial"]:
        try:
            f = pygame.font.SysFont(n, sz, bold=bold)
            if f: return f
        except: pass
    return pygame.font.Font(None, sz)

F_HUGE = mf(72,True); F_BIG = mf(52,True); F_MED = mf(34,True)
F_SM = mf(24); F_XS = mf(18)

BG1=(8,14,38); BG2=(14,28,65)
COURT_C=(34,85,48); COURT2=(28,70,40); CLINE=(210,235,210)
WHITE=(255,255,255); GOLD=(255,210,50); SILVER=(185,195,215)
CYAN=(55,225,225); RED=(225,50,50); GREEN=(55,220,105)
ORANGE=(255,148,38); DARK=(8,10,22)
PANEL=(12,16,42); PANELL=(22,28,65)
CPU_C=(255,90,90); PLR_C=(65,195,255)
WINNING = 11

CL=110; CR=W-110; CT=70; CB=H-55
NET_Y=(CT+CB)//2; NET_H=58; CW=CR-CL

# ── Gesture state (same structure as shooter that worked) ──────────────────
gesture_lock = threading.Lock()
gesture_data = {
    "px":       float(W//2),   # player X from wrist position
    "hit":      False,          # swing detected
    "power":    0.6,
    "dir":      0.0,
    "active":   False,
    "running":  True,
    "status":   "starting...",
    "error":    "",
    "frame":    None,           # latest webcam frame as pygame Surface
}

GESTURE_AVAILABLE = False
try:
    import cv2
    import mediapipe as mp
    GESTURE_AVAILABLE = True
    print("mediapipe + cv2 OK")
except ImportError as e:
    print(f"Import error: {e}")

# ── Gesture thread — EXACT same pattern as shooter.py that worked ──────────
def gesture_thread_fn():
    try:
        with gesture_lock:
            gesture_data["status"] = "opening camera..."

        # Open camera first — same as shooter
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(1, cv2.CAP_DSHOW)
        if not cap.isOpened():
            with gesture_lock:
                gesture_data["error"]  = "Webcam not found"
                gesture_data["status"] = "failed"
            print("ERROR: no webcam")
            return

        cap.set(cv2.CAP_PROP_FRAME_WIDTH,  320)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 240)
        cap.set(cv2.CAP_PROP_FPS, 30)

        # Use mp.solutions safely — same as shooter
        solutions = getattr(mp, "solutions", None)
        if solutions is None:
            raise RuntimeError("mediapipe.solutions not found — pip install mediapipe==0.10.9")

        # Use HANDS (same as shooter, which worked) not Pose
        # Left hand = player movement (wrist X maps to player X)
        # Right hand wrist moving UP fast = HIT
        mp_hands = solutions.hands
        mp_draw  = solutions.drawing_utils
        hands_obj = mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=2,
            min_detection_confidence=0.6,
            min_tracking_confidence=0.6,
        )

        with gesture_lock:
            gesture_data["active"] = True
            gesture_data["status"] = "running"
        print("Gesture tracking active!")

        prev_wy   = {}          # per hand: previous wrist Y
        hit_history = [False]*5
        last_fire_time = 0.0
        px_smooth = 0.5         # smoothed player X (0..1)

        while True:
            with gesture_lock:
                if not gesture_data["running"]:
                    break

            ret, frame = cap.read()
            if not ret or frame is None:
                time.sleep(0.03)
                continue

            frame = cv2.flip(frame, 1)
            small = cv2.resize(frame, (320, 240))
            rgb   = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            rgb.flags.writeable = False
            result = hands_obj.process(rgb)
            rgb.flags.writeable = True

            hit_now = False
            cam_h, cam_w = small.shape[:2]

            if result.multi_hand_landmarks and result.multi_handedness:
                for hand_lm, handedness in zip(
                        result.multi_hand_landmarks,
                        result.multi_handedness):

                    lm    = hand_lm.landmark
                    label = handedness.classification[0].label  # "Left" or "Right"
                    wrist = lm[0]

                    # ── ANY hand wrist X → player horizontal position ──────
                    px_smooth += 0.25 * (wrist.x - px_smooth)

                    # ── Wrist moving UP fast → HIT ─────────────────────────
                    key = label
                    if key in prev_wy:
                        delta = prev_wy[key] - wrist.y   # positive = moving up
                        if delta > 0.032:                 # fast upward = swing
                            hit_now = True
                            power   = min(1.0, delta * 16)
                            direction = (wrist.x - 0.5) * 2.0

                    prev_wy[key] = wrist.y

                    # Draw landmarks
                    mp_draw.draw_landmarks(
                        small, hand_lm, mp_hands.HAND_CONNECTIONS)

                    # Wrist dot
                    wx2 = int(wrist.x * cam_w)
                    wy2 = int(wrist.y * cam_h)
                    cv2.circle(small, (wx2, wy2), 10, (0, 255, 255), 2)
                    cv2.circle(small, (wx2, wy2),  4, (0, 200, 0),  -1)

                    # Label
                    lbl = "HIT!" if hit_now else f"{label} x:{int(wrist.x*100)}%"
                    col = (0,80,255) if hit_now else (0,220,100)
                    cv2.putText(small, lbl, (8, 22),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)

                # Update player X
                player_x = int(CL + px_smooth * (CR - CL))
                with gesture_lock:
                    gesture_data["px"] = float(player_x)

            # Rolling hit history (5 frames, need 3) — same as shooter
            hit_history.pop(0)
            hit_history.append(hit_now)
            now = time.time()
            if sum(hit_history) >= 3 and (now - last_fire_time) > 0.35:
                last_fire_time = now
                with gesture_lock:
                    gesture_data["hit"]   = True
                    gesture_data["power"] = power if hit_now else 0.6
                    gesture_data["dir"]   = direction if hit_now else 0.0
                print(f"HIT! power={gesture_data['power']:.2f}")

            # Show instructions overlay
            cv2.putText(small, "Move wrist L/R = Move player",
                        (4, cam_h-28), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (200,200,200), 1)
            cv2.putText(small, "Swing wrist UP = HIT shuttle",
                        (4, cam_h-10), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (200,200,200), 1)

            # Convert frame to pygame surface and store in gesture_data
            try:
                rgb_for_pygame = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                pg_surf = pygame.surfarray.make_surface(
                    rgb_for_pygame.swapaxes(0, 1))
                with gesture_lock:
                    gesture_data["frame"] = pg_surf
            except Exception:
                pass

        cap.release()
        cv2.destroyAllWindows()
        print("Gesture thread done")

    except Exception:
        err = traceback.format_exc()
        print("GESTURE THREAD ERROR:\n", err)
        with gesture_lock:
            gesture_data["error"]  = err.splitlines()[-1]
            gesture_data["status"] = f"ERROR"

if GESTURE_AVAILABLE:
    threading.Thread(target=gesture_thread_fn, daemon=True).start()
    print("Gesture thread started")

# ── Helpers ────────────────────────────────────────────────────────────────
def tc(surf, text, font, col, y):
    s = font.render(text, True, (0,0,0))
    surf.blit(s, (W//2-s.get_width()//2+2, y+2))
    s = font.render(text, True, col)
    surf.blit(s, (W//2-s.get_width()//2, y))

def tr(surf, text, font, col, x, y):
    surf.blit(font.render(text, True, col), (x, y))

def draw_btn(surf, label, rect, hover=False, col=CYAN):
    c = (28,38,88) if hover else (16,20,50)
    pygame.draw.rect(surf, c, rect, border_radius=14)
    pygame.draw.rect(surf, col, rect, 2, border_radius=14)
    s = F_MED.render(label, True, WHITE)
    surf.blit(s,(rect.x+rect.w//2-s.get_width()//2,
                 rect.y+rect.h//2-s.get_height()//2))

def draw_bg(surf, t):
    for y in range(0, H, 3):
        p=y/H
        r=int(BG1[0]+(BG2[0]-BG1[0])*p)
        g=int(BG1[1]+(BG2[1]-BG1[1])*p)
        b=int(BG1[2]+(BG2[2]-BG1[2])*p)
        pygame.draw.line(surf,(r,g,b),(0,y),(W,y))
    random.seed(77)
    for _ in range(90):
        x=random.randint(0,W); y2=random.randint(0,H//3)
        br=int(90+55*math.sin(t*0.7+x*0.06))
        pygame.draw.circle(surf,(br,br,br),(x,y2),random.choice([1,1,2]))

def draw_court(surf):
    pygame.draw.rect(surf,COURT_C,(CL,CT,CW,CB-CT))
    pw=CW//10
    for i in range(10):
        if i%2==0:
            pygame.draw.rect(surf,COURT2,(CL+i*pw,CT,pw,CB-CT))
    pygame.draw.rect(surf,CLINE,(CL,CT,CW,CB-CT),3)
    pygame.draw.line(surf,CLINE,(CL,NET_Y),(CR,NET_Y),2)
    mid=CL+CW//2
    pygame.draw.line(surf,CLINE,(CL,NET_Y-65),(CR,NET_Y-65),1)
    pygame.draw.line(surf,CLINE,(CL,NET_Y+65),(CR,NET_Y+65),1)
    pygame.draw.line(surf,CLINE,(mid,CT),(mid,NET_Y-65),1)
    pygame.draw.line(surf,CLINE,(mid,NET_Y+65),(mid,CB),1)
    pygame.draw.line(surf,CLINE,(CL+40,CT),(CL+40,CB),1)
    pygame.draw.line(surf,CLINE,(CR-40,CT),(CR-40,CB),1)

def draw_net(surf, t):
    ny=NET_Y-NET_H//2
    for px2 in [CL-5,CR-5]:
        pygame.draw.rect(surf,(150,130,90),(px2,ny-12,10,NET_H+24),border_radius=3)
    for i in range(25):
        xx=CL+i*(CW//24)
        pygame.draw.line(surf,(160,150,125),(xx,ny),(xx,ny+NET_H),1)
    for i in range(8):
        yy=ny+i*(NET_H//7)
        pygame.draw.line(surf,(160,150,125),(CL,yy),(CR,yy),1)
    shim=int(30*math.sin(t*3))
    pygame.draw.rect(surf,(220+shim,215+shim,195+shim),(CL,ny,CW,7))

# ── Shuttle ────────────────────────────────────────────────────────────────
class Shuttle:
    G=0.10
    def __init__(self): self.reset(); self.trail=[]

    def reset(self):
        self.x=float(W//2); self.y=float(NET_Y-100)
        self.vx=0.0; self.vy=0.0; self.alive=False; self.spin=0.0

    def serve(self, from_cpu=True):
        self.alive=True; self.trail.clear()
        # Pick one of 6 spawn points spread across ALL edges and center areas
        spawn_options = [
            (CL+30,  CL+120, CT+30,   CT+100,  CR-200, CR-30,  CB-150, CB-30),
            (CR-120, CR-30,  CT+30,   CT+100,  CL+30,  CL+200, CB-150, CB-30),
            (CL+30,  CL+120, CB-100,  CB-30,   CR-200, CR-30,  CT+30,  CT+150),
            (CR-120, CR-30,  CB-100,  CB-30,   CL+30,  CL+200, CT+30,  CT+150),
            (CL+30,  CL+120, NET_Y-60,NET_Y+60,CR-200, CR-30,  NET_Y-80,NET_Y+80),
            (CR-120, CR-30,  NET_Y-60,NET_Y+60,CL+30,  CL+200, NET_Y-80,NET_Y+80),
        ]
        sx1,sx2, sy1,sy2, tx1,tx2, ty1,ty2 = random.choice(spawn_options)
        self.x = float(random.randint(sx1, sx2))
        self.y = float(random.randint(sy1, sy2))
        target_x = random.randint(tx1, tx2)
        target_y = random.randint(ty1, ty2)
        spd = random.uniform(3.2, 4.2)
        dx = target_x - self.x; dy = target_y - self.y
        mag = math.hypot(dx, dy) or 1
        self.vx = dx/mag*spd; self.vy = dy/mag*spd
        self.spin = random.uniform(-3, 3)

    def update(self):
        if not self.alive: return
        self.vy+=self.G; self.vx*=0.991; self.vy*=0.994
        self.x+=self.vx; self.y+=self.vy; self.spin*=0.96
        self.trail.append((int(self.x),int(self.y)))
        if len(self.trail)>22: self.trail.pop(0)
        if self.x<CL+8:  self.x=float(CL+8);  self.vx=abs(self.vx)*0.65
        if self.x>CR-8:  self.x=float(CR-8);  self.vx=-abs(self.vx)*0.65

    def draw(self, surf):
        if not self.alive: return
        for i,(tx,ty) in enumerate(self.trail):
            a=i/max(1,len(self.trail)); r2=max(1,int(6*a))
            c=(int(80+160*a),int(180+60*a),int(220+35*a))
            pygame.draw.circle(surf,c,(tx,ty),r2)
        cx=int(self.x); cy=int(self.y)
        spd=math.hypot(self.vx,self.vy)+0.001
        dx=self.vx/spd; dy=self.vy/spd
        bx=cx-dx*8; by=cy-dy*8
        for i in range(8):
            angle=i*(2*math.pi/8)+self.spin*0.08
            fx=bx+math.cos(angle)*9; fy=by+math.sin(angle)*9
            tx2=bx-dx*18+math.cos(angle)*14; ty2=by-dy*18+math.sin(angle)*14
            pygame.draw.line(surf,(220,215,200),(int(fx),int(fy)),(int(tx2),int(ty2)),2)
            pygame.draw.circle(surf,(240,235,220),(int(tx2),int(ty2)),3)
        pygame.draw.circle(surf,(180,170,150),(int(bx),int(by)),9,2)
        tip_x=int(cx+dx*5); tip_y=int(cy+dy*5)
        pygame.draw.circle(surf,(80,60,45),(tip_x,tip_y),8)
        pygame.draw.circle(surf,(140,100,70),(tip_x,tip_y),6)
        pygame.draw.circle(surf,(180,140,100),(tip_x-2,tip_y-2),3)

    def hit_check(self,px,py,r=62):
        return math.hypot(self.x-px,self.y-py)<r

# ── Sprite ─────────────────────────────────────────────────────────────────
def draw_sprite(surf, x, y, col, sw, is_cpu=False, facing=1):
    pygame.draw.ellipse(surf,(0,0,0),(x-30,y+55,60,12))
    la=math.sin(sw*math.pi)*0.35
    for side,sign in [(-1,1),(1,-1)]:
        lx1=x+side*8; ly1=y+20
        lx2=int(x+side*8+math.sin(la*sign)*16); ly2=y+50
        lx3=int(x+side*8+math.sin(la*sign)*16); ly3=y+68
        pygame.draw.line(surf,col,(lx1,ly1),(lx2,ly2),9)
        pygame.draw.line(surf,col,(lx2,ly2),(lx3,ly3),8)
        pygame.draw.ellipse(surf,DARK,(lx3-10,ly3-3,20,10))
    pygame.draw.polygon(surf,col,[(x-16,y+20),(x+16,y+20),(x+14,y-12),(x-14,y-12)])
    stripe=(min(255,col[0]+60),min(255,col[1]+60),min(255,col[2]+60))
    pygame.draw.line(surf,stripe,(x-16,y+4),(x+16,y+4),4)
    pygame.draw.circle(surf,(220,185,148),(x,y-24),15)
    hc=DARK if not is_cpu else (60,20,20)
    pygame.draw.arc(surf,hc,pygame.Rect(x-15,y-39,30,22),0,math.pi,5)
    ex2=x+5*facing
    for ox in [-3,4]:
        pygame.draw.circle(surf,DARK,(ex2+ox,y-26),3)
        pygame.draw.circle(surf,WHITE,(ex2+ox-1,y-27),1)
    pygame.draw.arc(surf,stripe,pygame.Rect(x-15,y-34,30,16),0,math.pi,3)
    if is_cpu: base=math.pi*0.55; sa=-sw*math.pi*0.7
    else:      base=math.pi*0.35; sa=-sw*math.pi*0.85
    aa=base+sa
    ex3=int(x+facing*math.cos(aa)*22); ey3=int(y-10+math.sin(aa)*22)
    pygame.draw.line(surf,col,(x,y-8),(ex3,ey3),9)
    fa=aa-math.pi*0.35*facing
    hx=int(ex3+facing*math.cos(fa)*20); hy=int(ey3+math.sin(fa)*20)
    pygame.draw.line(surf,col,(ex3,ey3),(hx,hy),8)
    gx=int(hx+facing*math.cos(fa)*20); gy=int(hy+math.sin(fa)*20)
    pygame.draw.line(surf,(160,120,60),(hx,hy),(gx,gy),5)
    tx3=int(gx+facing*math.cos(fa)*8); ty3=int(gy+math.sin(fa)*8)
    pygame.draw.line(surf,(200,180,100),(gx,gy),(tx3,ty3),4)
    hcx=int(tx3+facing*math.cos(fa)*16); hcy=int(ty3+math.sin(fa)*16)
    rs=pygame.Surface((52,38),pygame.SRCALPHA)
    pygame.draw.ellipse(rs,GOLD,(1,1,50,36),3)
    for si in range(4): pygame.draw.line(rs,(220,200,120),(6+si*10,1),(6+si*10,37),1)
    for si in range(3): pygame.draw.line(rs,(220,200,120),(1,6+si*12),(51,6+si*12),1)
    rot=pygame.transform.rotate(rs,-math.degrees(fa)*facing-90)
    surf.blit(rot,(hcx-rot.get_width()//2,hcy-rot.get_height()//2))
    od=-facing; oa=math.pi*0.6+sw*0.3
    oex=int(x+od*math.cos(oa)*18); oey=int(y-8+math.sin(oa)*18)
    ohx=int(oex+od*math.cos(oa+0.4)*16); ohy=int(oey+math.sin(oa+0.4)*16)
    pygame.draw.line(surf,col,(x,y-8),(oex,oey),8)
    pygame.draw.line(surf,col,(oex,oey),(ohx,ohy),7)

class Particle:
    def __init__(self,x,y,c):
        self.x=float(x);self.y=float(y);self.c=c
        a=random.uniform(0,math.pi*2);s=random.uniform(3,10)
        self.vx=math.cos(a)*s;self.vy=math.sin(a)*s-3
        self.life=1.0;self.r=random.randint(3,8)
    def update(self,dt):
        self.x+=self.vx;self.y+=self.vy;self.vy+=0.14;self.life-=dt*2.2
    def draw(self,surf):
        if self.life<=0:return
        pygame.draw.circle(surf,self.c,(int(self.x),int(self.y)),max(1,int(self.r*self.life)))

class Flash:
    def __init__(self,text,c,x,y,big=False):
        self.text=text;self.c=c
        self.x=float(x);self.y=float(y);self.life=1.0
        self.f=F_BIG if big else F_MED
    def update(self,dt): self.life-=dt*1.6;self.y-=1.8
    def draw(self,surf):
        if self.life<=0:return
        s=self.f.render(self.text,True,self.c)
        surf.blit(s,(int(self.x)-s.get_width()//2,int(self.y)))

class CPU:
    def __init__(self):
        self.x=float(W//2); self.y=float(CT+85)
        self.score=0; self.swing_t=0.0; self.level=1

    def update(self,shuttle,dt):
        spd=3.0+self.level*0.2
        if shuttle.alive and shuttle.y<NET_Y:
            dx=shuttle.x-self.x
            if abs(dx)>6: self.x+=math.copysign(min(abs(dx),spd),dx)
        else:
            dx=W//2-self.x
            if abs(dx)>8: self.x+=dx*0.04
        self.x=max(float(CL+35),min(float(CR-35),self.x))
        self.swing_t=max(0.0,self.swing_t-dt*2.5)

    def try_hit(self,shuttle):
        if not shuttle.alive or shuttle.y>NET_Y: return False
        if shuttle.hit_check(int(self.x),int(self.y),65):
            self.swing_t=1.0; return True
        return False

    def draw(self,surf):
        draw_sprite(surf,int(self.x),int(self.y),CPU_C,self.swing_t,is_cpu=True,facing=-1)
        t=F_XS.render("CPU",True,CPU_C)
        surf.blit(t,(int(self.x)-t.get_width()//2,int(self.y)-58))

class Player:
    def __init__(self):
        self.x=float(W//2); self.y=float(CB-95)
        self.score=0; self.swing_t=0.0; self.combo=0; self.vel=0.0

    def update(self,dt,keys,cam_ok,cam_x):
        if cam_ok:
            dx=cam_x-self.x; self.vel=dx; self.x+=dx*0.28
        else:
            spd=16; moved=False
            if keys[pygame.K_LEFT]:  self.x-=spd; self.vel=-spd; moved=True
            if keys[pygame.K_RIGHT]: self.x+=spd; self.vel=spd;  moved=True
            if not moved: self.vel*=0.5
        self.x=max(float(CL+35),min(float(CR-35),self.x))
        self.swing_t=max(0.0,self.swing_t-dt*2.5)

    def hit(self): self.swing_t=1.0

    def draw(self,surf):
        draw_sprite(surf,int(self.x),int(self.y),PLR_C,self.swing_t,facing=1)
        t=F_XS.render("YOU",True,PLR_C)
        surf.blit(t,(int(self.x)-t.get_width()//2,int(self.y)-58))

def draw_hud(surf,player,cpu,rally,level,t,serving):
    panel=pygame.Rect(W//2-180,4,360,64)
    pygame.draw.rect(surf,PANEL,panel,border_radius=16)
    pygame.draw.rect(surf,CYAN,panel,2,border_radius=16)
    cs=F_BIG.render(str(cpu.score),True,CPU_C)
    ps=F_BIG.render(str(player.score),True,PLR_C)
    sep=F_BIG.render(":",True,SILVER)
    surf.blit(cs,(W//2-90-cs.get_width()//2,8))
    surf.blit(sep,(W//2-sep.get_width()//2,8))
    surf.blit(ps,(W//2+90-ps.get_width()//2,8))
    surf.blit(F_XS.render("CPU",True,CPU_C),(W//2-90-16,52))
    surf.blit(F_XS.render("YOU",True,PLR_C),(W//2+90-14,52))
    if serving=="cpu":
        s=F_XS.render("< SERVING",True,CPU_C); surf.blit(s,(W//2-186-s.get_width(),22))
    else:
        s=F_XS.render("SERVING >",True,PLR_C); surf.blit(s,(W//2+188,22))
    # Left sidebar
    pygame.draw.rect(surf,PANEL,(0,CT,CL-2,CB-CT))
    pygame.draw.line(surf,PANELL,(CL-2,CT),(CL-2,CB),1)
    tr(surf,"RALLY",F_XS,SILVER,10,CT+8)
    rs=F_BIG.render(str(rally),True,GOLD); surf.blit(rs,(CL//2-rs.get_width()//2,CT+26))
    tr(surf,"LEVEL",F_XS,SILVER,10,CT+84)
    ls=F_MED.render(str(level),True,CYAN); surf.blit(ls,(CL//2-ls.get_width()//2,CT+102))
    if player.combo>1:
        p=1.0+0.08*math.sin(t*7)
        cs2=F_MED.render(f"x{player.combo}",True,GOLD)
        sw2=int(cs2.get_width()*p); sh2=int(cs2.get_height()*p)
        cs2=pygame.transform.scale(cs2,(sw2,sh2))
        surf.blit(cs2,(CL//2-sw2//2,CT+158))
        surf.blit(F_XS.render("COMBO",True,GOLD),(CL//2-22,CT+196))
    tr(surf,f"WIN:{WINNING}",F_XS,SILVER,6,CT+230)
    # Right sidebar
    pygame.draw.rect(surf,PANEL,(CR+2,CT,W-CR-2,CB-CT))
    pygame.draw.line(surf,PANELL,(CR+2,CT),(CR+2,CB),1)
    tr(surf,"SPD",F_XS,SILVER,CR+14,CT+8)
    spd=min(1.0,abs(player.vel)/16)
    pygame.draw.rect(surf,(18,18,45),(CR+20,CT+28,24,100),border_radius=5)
    if spd>0:
        fh=int(100*spd); sc=(int(55+200*spd),int(220-140*spd),110)
        pygame.draw.rect(surf,sc,(CR+20,CT+28+(100-fh),24,fh),border_radius=5)
    with gesture_lock:
        cam_ok=gesture_data["active"]; st=gesture_data["status"]; err=gesture_data["error"]
        cam_frame=gesture_data.get("frame",None)
    dc=GREEN if cam_ok else (RED if err else ORANGE)
    pygame.draw.circle(surf,dc,(CR+28,CT+168),6)
    tr(surf,"CAM",F_XS,dc,CR+38,CT+161)
    tr(surf,"ON" if cam_ok else st[:8],F_XS,SILVER,CR+10,CT+182)
    # Draw webcam feed in right sidebar below status
    cam_panel_x = CR+4
    cam_panel_y = CT+200
    cam_panel_w = W - CR - 6
    cam_panel_h = int(cam_panel_w * 240 / 320)
    if cam_frame is not None:
        try:
            scaled_cam = pygame.transform.scale(cam_frame, (cam_panel_w, cam_panel_h))
            surf.blit(scaled_cam, (cam_panel_x, cam_panel_y))
            pygame.draw.rect(surf, dc, (cam_panel_x, cam_panel_y, cam_panel_w, cam_panel_h), 2, border_radius=4)
        except Exception:
            pass
    else:
        pygame.draw.rect(surf,(20,20,50),(cam_panel_x,cam_panel_y,cam_panel_w,cam_panel_h),border_radius=4)
        no_cam=F_XS.render("no feed",True,SILVER)
        surf.blit(no_cam,(cam_panel_x+cam_panel_w//2-no_cam.get_width()//2,
                          cam_panel_y+cam_panel_h//2-no_cam.get_height()//2))
    # Bottom bar
    pygame.draw.rect(surf,PANEL,(CL,CB+4,CW,H-CB-4))
    for i in range(CW):
        p=i/CW; r=int(55+200*p); g2=int(220-140*p)
        pygame.draw.line(surf,(r,g2,110),(CL+i,CB+6),(CL+i,CB+12))
    pygame.draw.rect(surf,CYAN,(CL,CB+6,CW,6),1,border_radius=3)
    if not cam_ok:
        ht=F_XS.render("ARROWS = move   |   SPACE = hit",True,SILVER)
        surf.blit(ht,(W//2-ht.get_width()//2,CB+16))
    else:
        ht=F_XS.render("Move wrist L/R = move   |   Swing wrist UP = hit",True,CYAN)
        surf.blit(ht,(W//2-ht.get_width()//2,CB+16))

class Game:
    def __init__(self): self.reset()

    def reset(self):
        self.state="menu"; self.t=0.0
        self.shuttle=Shuttle(); self.player=Player(); self.cpu=CPU()
        self.parts=[]; self.flashes=[]
        self.rally=0; self.level=1; self.serving="cpu"
        self.ready_t=0.0; self.point_t=0.0; self.winner=""
        self.serve_wait=0.0
        self.btn_play =pygame.Rect(W//2-140,H//2+80, 280,68)
        self.btn_again=pygame.Rect(W//2-140,H//2+150,280,68)

    def _burst(self,x,y,c,n=22):
        for _ in range(n): self.parts.append(Particle(x,y,c))

    def _serve(self):
        self.shuttle.serve(self.serving=="cpu"); self.serve_wait=0; self.rally=0

    def _point(self,who):
        if who=="player":
            self.player.score+=1; self.player.combo+=1
            self._burst(int(self.shuttle.x),int(self.shuttle.y),PLR_C,28)
            self.flashes.append(Flash(random.choice(["POINT!","NICE!","WINNER!","SMASH!"]),
                                      GREEN,self.shuttle.x,self.shuttle.y-50,True))
            if self.player.combo>1:
                self.flashes.append(Flash(f"COMBO x{self.player.combo}!",GOLD,W//2,H//2-80,True))
            self.serving="player"
        else:
            self.cpu.score+=1; self.player.combo=0
            self._burst(int(self.shuttle.x),int(self.shuttle.y),CPU_C,20)
            self.flashes.append(Flash("CPU POINT",CPU_C,self.shuttle.x,self.shuttle.y-50,True))
            self.serving="cpu"
        self.shuttle.alive=False; self.state="point"; self.point_t=0.0
        if self.player.score>=WINNING: self.winner="player"
        elif self.cpu.score>=WINNING:  self.winner="cpu"

    def update(self,dt):
        self.t+=dt
        if self.state=="menu": return
        if self.state=="ready":
            self.ready_t+=dt
            if self.ready_t>3.2: self.state="play"; self._serve()
            return
        if self.state=="point":
            self.point_t+=dt
            for p in self.parts: p.update(dt)
            self.parts=[p for p in self.parts if p.life>0]
            for f in self.flashes: f.update(dt)
            self.flashes=[f for f in self.flashes if f.life>0]
            if self.point_t>2.4:
                if self.winner: self.state="over"
                else:
                    self.level=1+(self.player.score+self.cpu.score)//4
                    self.cpu.level=self.level; self._serve(); self.state="play"
            return
        if self.state!="play": return

        keys=pygame.key.get_pressed()
        with gesture_lock:
            cam_ok=gesture_data["active"]
            hit=gesture_data["hit"]; gesture_data["hit"]=False
            hp=gesture_data["power"]; hd=gesture_data["dir"]
            gx=gesture_data["px"]

        if not cam_ok and keys[pygame.K_SPACE]: hit=True; hp=0.75; hd=0.0
        # Always show SWING! indicator when gesture detected so player knows it worked
        if hit:
            self.flashes.append(Flash("SWING!",CYAN,self.player.x,self.player.y-80))

        self.player.update(dt,keys,cam_ok,gx)
        self.cpu.update(self.shuttle,dt)
        self.shuttle.update()

        if self.cpu.try_hit(self.shuttle):
            self.shuttle.vy=abs(self.shuttle.vy)*0.75+3.5
            self.shuttle.vx=(self.shuttle.x-self.cpu.x)*0.08+random.uniform(-1.5,1.5)
            self._burst(int(self.shuttle.x),int(self.shuttle.y),CPU_C,10)
            self.flashes.append(Flash("CPU",CPU_C,self.shuttle.x,self.shuttle.y-28))
            self.rally+=1

        # Show visual feedback whenever swing gesture fires (hit=True), even if miss
        if hit and self.shuttle.alive:
            dist = math.hypot(self.shuttle.x - self.player.x, self.shuttle.y - self.player.y)
            if dist > 90:
                self.flashes.append(Flash("MISS",ORANGE,self.player.x,self.player.y-60))
        # Larger radius (90px), player can hit anywhere on court (no NET_Y restriction)
        p_hit = hit and self.shuttle.alive and self.shuttle.hit_check(int(self.player.x),int(self.player.y),90)
        if p_hit:
            self.player.hit()
            pw=0.55+hp*0.45
            self.shuttle.vy=-(7+pw*6)
            self.shuttle.vx=hd*9+(self.shuttle.x-self.player.x)*0.06
            self._burst(int(self.shuttle.x),int(self.shuttle.y),PLR_C,14)
            self.flashes.append(Flash("HIT!",GREEN,self.shuttle.x,self.shuttle.y-28))
            self.rally+=1

        if self.shuttle.alive:
            if self.shuttle.y>CB-14: self._point("cpu"); return
            if self.shuttle.y<CT+14: self._point("player"); return
        else:
            self.serve_wait+=dt
            if self.serve_wait>1.8: self._serve()

        for p in self.parts: p.update(dt)
        self.parts=[p for p in self.parts if p.life>0]
        for f in self.flashes: f.update(dt)
        self.flashes=[f for f in self.flashes if f.life>0]

    def on_key(self,key):
        if self.state=="over" and key==pygame.K_r: self.reset()

    def on_click(self,pos):
        if self.state=="menu" and self.btn_play.collidepoint(pos):
            self.state="ready"; self.ready_t=0.0
        elif self.state=="over" and self.btn_again.collidepoint(pos):
            self.reset()

    def draw(self,surf):
        draw_bg(surf,self.t); mx,my=pygame.mouse.get_pos()
        if self.state=="menu": self._d_menu(surf,mx,my); return
        draw_court(surf); draw_net(surf,self.t)
        if self.state in ("play","point","over"):
            self.shuttle.draw(surf); self.cpu.draw(surf); self.player.draw(surf)
            for p in self.parts: p.draw(surf)
            for f in self.flashes: f.draw(surf)
            draw_hud(surf,self.player,self.cpu,self.rally,self.level,self.t,self.serving)
        if self.state=="ready": self._d_ready(surf)
        if self.state=="over":  self._d_over(surf,mx,my)

    def _d_menu(self,surf,mx,my):
        p=1.0+0.02*math.sin(self.t*1.8)
        ts=F_HUGE.render("BADMINTON",True,GOLD)
        sw=int(ts.get_width()*p); sh=int(ts.get_height()*p)
        ts=pygame.transform.scale(ts,(sw,sh)); surf.blit(ts,(W//2-sw//2,60))
        tc(surf,"Gesture Controlled  vs  CPU",F_MED,CYAN,178)
        ccx=W//2; ccy=330; cw2=280; ch2=155
        pygame.draw.rect(surf,COURT_C,(ccx-cw2//2,ccy-ch2//2,cw2,ch2),border_radius=6)
        pygame.draw.rect(surf,CLINE,(ccx-cw2//2,ccy-ch2//2,cw2,ch2),2,border_radius=6)
        pygame.draw.line(surf,CLINE,(ccx-cw2//2,ccy),(ccx+cw2//2,ccy),2)
        pygame.draw.line(surf,(200,190,160),(ccx-cw2//2,ccy-2),(ccx+cw2//2,ccy-2),4)
        draw_sprite(surf,ccx-20,ccy+40,PLR_C,0.0,facing=1)
        draw_sprite(surf,ccx+20,ccy-40,CPU_C,0.0,is_cpu=True,facing=-1)
        pr=int(7+4*math.sin(self.t*5)); pygame.draw.circle(surf,GOLD,(ccx+40,ccy-16),pr)
        items=[("WRIST MOVE","Move wrist L/R = player moves",PLR_C),
               ("SWING UP","Swing wrist upward = HIT",GOLD),
               ("FIRST TO 11","Wins the match",CPU_C)]
        cw3=210; ch3=86; gap=22; tot=len(items)*(cw3+gap)-gap; sx=W//2-tot//2
        for i,(t2,d,c) in enumerate(items):
            cx=sx+i*(cw3+gap); cy=448; cr=pygame.Rect(cx,cy,cw3,ch3)
            pygame.draw.rect(surf,PANEL,cr,border_radius=12)
            pygame.draw.rect(surf,c,cr,2,border_radius=12)
            ts2=F_SM.render(t2,True,c); surf.blit(ts2,(cx+cw3//2-ts2.get_width()//2,cy+8))
            dl=F_XS.render(d,True,SILVER); surf.blit(dl,(cx+cw3//2-dl.get_width()//2,cy+40))
        draw_btn(surf,"PLAY NOW",self.btn_play,self.btn_play.collidepoint(mx,my),GOLD)
        with gesture_lock:
            cam_ok=gesture_data["active"]; st=gesture_data["status"]; err=gesture_data["error"]
        if cam_ok:
            ws=F_XS.render("Webcam ACTIVE — gesture control ON",True,GREEN)
        elif err:
            ws=F_XS.render(f"Webcam error: {err[:55]}",True,RED)
        else:
            ws=F_XS.render(f"Webcam: {st}   |   Keyboard: ARROWS + SPACE",True,ORANGE)
        surf.blit(ws,(W//2-ws.get_width()//2,H-34))

    def _d_ready(self,surf):
        cd=max(0,3-int(self.ready_t)); label="GO!" if cd==0 else str(cd)
        col=GREEN if cd==0 else GOLD
        scale=1.0+0.35*(1.0-min(self.ready_t%1,1))
        ts=F_HUGE.render(label,True,col)
        sw=int(ts.get_width()*scale); sh=int(ts.get_height()*scale)
        ts=pygame.transform.scale(ts,(sw,sh)); surf.blit(ts,(W//2-sw//2,H//2-sh//2))
        sub=F_SM.render("Get into position!",True,SILVER)
        surf.blit(sub,(W//2-sub.get_width()//2,H//2+80))

    def _d_over(self,surf,mx,my):
        ow=pygame.Rect(W//2-300,H//2-220,600,460)
        pygame.draw.rect(surf,PANEL,ow,border_radius=22)
        c=GOLD if self.winner=="player" else CPU_C
        pygame.draw.rect(surf,c,ow,3,border_radius=22)
        if self.winner=="player": tc(surf,"YOU WIN!",F_HUGE,GOLD,H//2-200)
        else: tc(surf,"CPU WINS",F_HUGE,CPU_C,H//2-200)
        tc(surf,f"{self.player.score}  —  {self.cpu.score}",F_BIG,WHITE,H//2-110)
        tc(surf,f"Best rally: {self.rally}",F_SM,SILVER,H//2-50)
        g,gc=(("DOMINANT!" if self.player.score-self.cpu.score>=5 else "WELL PLAYED!"),GREEN) \
              if self.winner=="player" else ("BETTER LUCK NEXT TIME",CYAN)
        tc(surf,g,F_MED,gc,H//2+10)
        draw_btn(surf,"PLAY AGAIN",self.btn_again,self.btn_again.collidepoint(mx,my),GOLD)
        tc(surf,"R = restart",F_XS,SILVER,H//2+230)

game=Game()
while True:
    dt=min(clock.tick(60)/1000.0,0.05)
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
