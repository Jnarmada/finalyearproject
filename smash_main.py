"""
main.py
-------
Entry point for NEON SMASH – Gesture-Controlled Badminton.

Window layout (1280 × 640):
┌──────────────────────────────────────────────────────────────────────────┐
│   WEBCAM FEED (640 × 640)          │  GAME SCREEN (640 × 640)           │
│   • Pose skeleton + landmarks      │  • Neon badminton court             │
│   • 4-region dividers              │  • Human vs AI                      │
│   • Wrist velocity indicators      │  • Shuttle physics                  │
│   • Active gesture badge           │  • Score HUD                        │
└──────────────────────────────────────────────────────────────────────────┘

Run:
    python main.py

Keyboard fallbacks (no camera needed):
    ← →   Move player left / right
    SPACE Serve / hit shuttle
    R     Restart after game over
    ESC   Quit
"""

import sys
import time
import threading

import cv2
import numpy as np
import pygame

from smash_gesture_controller import GestureController, GESTURE_CENTER
from smash_game import Game, GAME_W, GAME_H

# ── Window ────────────────────────────────────────────────────────────────────
WIN_W      = GAME_W * 2   # 1280
WIN_H      = GAME_H       # 640
CAM_W      = GAME_W       # 640
CAM_H      = GAME_H       # 640
TARGET_FPS = 60


# ── Camera thread ─────────────────────────────────────────────────────────────
class CameraThread(threading.Thread):
    """
    Background thread: captures webcam frames, runs MediaPipe pose,
    produces gesture + velocity data without blocking the Pygame loop.
    """
    def __init__(self):
        super().__init__(daemon=True)
        self.gesture_ctrl   = None
        self.latest_frame   = None        # annotated BGR frame
        self.latest_gesture = GESTURE_CENTER
        self.latest_fps     = 0.0
        self.latest_state   = {}
        self._lock          = threading.Lock()
        self._running       = True
        self.cam_ok         = False

    def run(self):
        try:
            self.gesture_ctrl = GestureController(cam_index=0, flip=True,
                                                   cam_w=640, cam_h=480)
            self.cam_ok = True
        except Exception as e:
            print(f"[WARN] Camera init failed: {e}")
            print("       Keyboard-only mode active.")
            self.cam_ok = False
            return

        while self._running:
            frame, gesture, fps, state = self.gesture_ctrl.update()
            if frame is None:
                time.sleep(0.01)
                continue
            # Resize to full panel height
            if frame.shape[1] != CAM_W or frame.shape[0] != CAM_H:
                frame = cv2.resize(frame, (CAM_W, CAM_H))
            with self._lock:
                self.latest_frame   = frame
                self.latest_gesture = gesture
                self.latest_fps     = fps
                self.latest_state   = state

    def get_state(self):
        with self._lock:
            return (
                self.latest_frame.copy() if self.latest_frame is not None else None,
                self.latest_gesture,
                self.latest_fps,
                dict(self.latest_state),
            )

    def stop(self):
        self._running = False
        if self.gesture_ctrl:
            self.gesture_ctrl.release()


# ── Webcam panel ──────────────────────────────────────────────────────────────
class WebcamPanel:
    """Renders the left-side webcam feed with HUD overlay."""

    def __init__(self):
        pygame.font.init()
        self._font_sm  = pygame.font.SysFont("Consolas,monospace", 13)
        self._font_md  = pygame.font.SysFont("Consolas,monospace", 18, bold=True)
        self._font_lg  = pygame.font.SysFont("Consolas,monospace", 28, bold=True)
        self._placeholder = self._make_placeholder()

    def _make_placeholder(self) -> pygame.Surface:
        surf = pygame.Surface((CAM_W, CAM_H))
        surf.fill((8, 12, 24))
        font = pygame.font.SysFont("Consolas,monospace", 20, bold=True)
        msgs = [
            ("NO CAMERA DETECTED", (0, 200, 255)),
            ("", None),
            ("Keyboard controls:", (160, 170, 190)),
            ("← → Move player",   (160, 170, 190)),
            ("SPACE  Hit / Serve", (160, 170, 190)),
            ("R      Restart",     (160, 170, 190)),
            ("ESC    Quit",        (160, 170, 190)),
        ]
        for i, (msg, col) in enumerate(msgs):
            if not msg:
                continue
            s = font.render(msg, True, col)
            surf.blit(s, (CAM_W//2 - s.get_width()//2, 180 + i * 32))

        # Draw zone dividers on placeholder too
        div = (0, 80, 120)
        pygame.draw.line(surf, div, (CAM_W//3, 0),     (CAM_W//3, CAM_H),     1)
        pygame.draw.line(surf, div, (2*CAM_W//3, 0),   (2*CAM_W//3, CAM_H),   1)
        pygame.draw.line(surf, div, (0, CAM_H//2),     (CAM_W, CAM_H//2),     1)
        return surf

    def draw(self, dest: pygame.Surface, frame_bgr,
             gesture: str, fps: float, state: dict,
             offset_x: int = 0):

        # Convert BGR → pygame surface
        if frame_bgr is not None:
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            pg_surf   = pygame.surfarray.make_surface(
                np.transpose(frame_rgb, (1, 0, 2)))
        else:
            pg_surf = self._placeholder

        dest.blit(pg_surf, (offset_x, 0))

        # ── Top bar ───────────────────────────────────────────────────
        bar = pygame.Surface((CAM_W, 44), pygame.SRCALPHA)
        bar.fill((5, 8, 22, 215))
        dest.blit(bar, (offset_x, 0))
        pygame.draw.line(dest, (0, 180, 255),
                         (offset_x, 44), (offset_x + CAM_W, 44), 1)

        title = self._font_md.render("POSE CAM", True, (0, 200, 255))
        dest.blit(title, (offset_x + 12, 13))

        fps_s = self._font_sm.render(f"FPS {fps:.0f}", True, (100, 130, 160))
        dest.blit(fps_s, (offset_x + CAM_W - fps_s.get_width() - 10, 15))

        # ── Active gesture badge ───────────────────────────────────────
        g_colors = {
            "LEFT":   (52,  152, 219),
            "RIGHT":  (231,  76,  60),
            "CENTER": (46,  204, 113),
            "CROUCH": (241, 196,  15),
        }
        gcol   = g_colors.get(gesture, (120, 130, 150))
        g_surf = self._font_md.render(gesture, True, gcol)
        gx     = offset_x + CAM_W//2 - g_surf.get_width()//2
        gy     = CAM_H - 34
        bg_r   = pygame.Rect(gx-8, gy-4, g_surf.get_width()+16, g_surf.get_height()+8)
        pygame.draw.rect(dest, (8, 12, 28), bg_r, border_radius=4)
        pygame.draw.rect(dest, gcol, bg_r, 1, border_radius=4)
        dest.blit(g_surf, (gx, gy))

        # ── Velocity bars ──────────────────────────────────────────────
        from smash_gesture_controller import HIT_VEL_THRESHOLD
        lv = min(state.get("lw_vel", 0) / HIT_VEL_THRESHOLD, 1.0)
        rv = min(state.get("rw_vel", 0) / HIT_VEL_THRESHOLD, 1.0)

        bar_h   = 60
        bar_bx  = offset_x + 6
        bar_rbx = offset_x + CAM_W - 18

        for bx, vel, hit_key in [(bar_bx, lv, "hit_left"),
                                  (bar_rbx, rv, "hit_right")]:
            col = (0, 255, 140) if state.get(hit_key) else (0, 160, 220)
            filled = int(bar_h * vel)
            pygame.draw.rect(dest, (20, 28, 50),
                             (bx, CAM_H - 80, 10, bar_h))
            if filled:
                pygame.draw.rect(dest, col,
                                 (bx, CAM_H - 80 + (bar_h - filled), 10, filled))
            pygame.draw.rect(dest, (0, 160, 200),
                             (bx, CAM_H - 80, 10, bar_h), 1)

        # ── Panel divider ─────────────────────────────────────────────
        pygame.draw.line(dest, (0, 180, 255),
                         (offset_x + CAM_W - 1, 0),
                         (offset_x + CAM_W - 1, CAM_H), 2)


# ── Keyboard gesture emulator ─────────────────────────────────────────────────
def keyboard_gesture(keys) -> str:
    """Produce a gesture string from held keyboard keys (no camera mode)."""
    if keys[pygame.K_LEFT]:
        return "LEFT"
    if keys[pygame.K_RIGHT]:
        return "RIGHT"
    if keys[pygame.K_DOWN]:
        return "CROUCH"
    return "CENTER"


def keyboard_state(keys) -> dict:
    """Emulate gesture state dict from keyboard (no camera mode)."""
    hit = keys[pygame.K_SPACE]
    return {
        "hit_left":  bool(hit),
        "hit_right": False,
        "lw_vel":    0.06 if hit else 0.0,
        "rw_vel":    0.0,
    }


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    pygame.init()
    pygame.display.set_caption("NEON SMASH – Gesture Badminton")

    # Window icon (neon square)
    icon = pygame.Surface((32, 32))
    icon.fill((0, 180, 255))
    pygame.draw.rect(icon, (0, 0, 0), (5, 5, 22, 22))
    pygame.draw.line(icon, (0, 180, 255), (16, 5), (16, 27), 2)
    pygame.display.set_icon(icon)

    screen = pygame.display.set_mode((WIN_W, WIN_H))
    clock  = pygame.time.Clock()

    # Start camera thread
    cam = CameraThread()
    cam.start()

    game         = Game()
    webcam_panel = WebcamPanel()

    prev_time = time.perf_counter()

    print("=" * 60)
    print("  NEON SMASH – Gesture-Controlled Badminton")
    print("=" * 60)
    print("  Gesture controls (webcam):")
    print("    Lean LEFT / RIGHT  → move player")
    print("    Swing wrist fast   → hit shuttle")
    print("    Crouch DOWN        → defensive stance")
    print("  Keyboard fallbacks:")
    print("    ← →  move | SPACE hit/serve | R restart | ESC quit")
    print("=" * 60)

    running = True
    while running:
        now  = time.perf_counter()
        dt   = min(now - prev_time, 0.05)
        prev_time = now

        # ── Events ────────────────────────────────────────────────────
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                game.handle_key(event.key)

        # ── Input ─────────────────────────────────────────────────────
        keys = pygame.key.get_pressed()

        if cam.cam_ok:
            frame_bgr, gesture, cam_fps, state = cam.get_state()
            # Merge keyboard SPACE hit into state when camera is active
            if keys[pygame.K_SPACE]:
                state["hit_left"] = True
        else:
            frame_bgr = None
            cam_fps   = 0.0
            gesture   = keyboard_gesture(keys)
            state     = keyboard_state(keys)

        # ── Update ────────────────────────────────────────────────────
        game.update(gesture, state, dt)

        # ── Render ────────────────────────────────────────────────────
        screen.fill((4, 6, 18))

        # Left panel – webcam
        webcam_panel.draw(screen, frame_bgr if cam.cam_ok else None,
                          gesture, cam_fps, state, offset_x=0)

        # Right panel – game
        game.draw(screen, offset_x=GAME_W, offset_y=0)

        pygame.display.flip()
        clock.tick(TARGET_FPS)

    # ── Cleanup ───────────────────────────────────────────────────────
    print("\nShutting down…")
    cam.stop()
    cam.join(timeout=2.0)
    pygame.quit()
    sys.exit(0)


if __name__ == "__main__":
    main()
