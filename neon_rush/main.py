"""
main.py
-------
Entry point for Gesture-Controlled Endless Runner "NEON RUN".

Window layout (1280 × 640):
  ┌──────────────────────────────────────────────────────────────────────┐
  │   WEBCAM FEED  (640 × 640)  │  GAME SCREEN  (640 × 640)             │
  │   • Pose landmarks          │  • 3-lane runner                       │
  │   • Zone dividers           │  • Obstacles & coins                   │
  │   • Gesture badge           │  • HUD                                 │
  │   • FPS counter             │                                        │
  └──────────────────────────────────────────────────────────────────────┘

Run:
    python main.py

Keyboard fallbacks (if no webcam / for testing):
    ← →   – switch lanes
    ↓     – crouch (hold)
    ↑     – jump
    R     – restart after game-over
    SPACE – start game
    ESC   – quit
"""

import sys
import time
import threading

import cv2
import numpy as np
import pygame

from neon_rush.gesture_controller import GestureController, GESTURE_CENTER
from neon_rush.game import Game, GAME_W, GAME_H

# ── Window config ─────────────────────────────────────────────────────────────
WIN_W = GAME_W * 2    # 1280
WIN_H = GAME_H        # 640
CAM_W = GAME_W        # 640
CAM_H = GAME_H        # 640
TARGET_FPS = 60


# ── Camera thread ─────────────────────────────────────────────────────────────
class CameraThread(threading.Thread):
    """
    Runs GestureController in a background thread so heavy OpenCV/MediaPipe
    work doesn't block the Pygame render loop.
    """
    def __init__(self):
        super().__init__(daemon=True)
        self.gesture_ctrl  = None
        self.latest_frame  = None    # BGR numpy array (640×480 → resized)
        self.latest_gesture = GESTURE_CENTER
        self.latest_fps    = 0.0
        self._lock         = threading.Lock()
        self._running      = True
        self._cam_ok       = False

    def run(self):
        try:
            self.gesture_ctrl = GestureController(cam_index=0, flip=True)
            self._cam_ok = True
        except Exception as e:
            print(f"[WARN] Camera init failed: {e}")
            self._cam_ok = False
            return

        while self._running:
            frame, gesture, fps, _ = self.gesture_ctrl.update()
            if frame is None:
                time.sleep(0.01)
                continue
            # Resize to CAM_W × CAM_H for the split-screen panel
            if frame.shape[1] != CAM_W or frame.shape[0] != CAM_H:
                frame = cv2.resize(frame, (CAM_W, CAM_H))
            with self._lock:
                self.latest_frame   = frame
                self.latest_gesture = gesture
                self.latest_fps     = fps

    def get_state(self):
        with self._lock:
            return (
                self.latest_frame.copy() if self.latest_frame is not None else None,
                self.latest_gesture,
                self.latest_fps,
            )

    def stop(self):
        self._running = False
        if self.gesture_ctrl:
            self.gesture_ctrl.release()


# ── Webcam panel renderer ─────────────────────────────────────────────────────
class WebcamPanel:
    """
    Converts a BGR OpenCV frame into a Pygame surface and draws a
    polished overlay (title bar, offline placeholder).
    """
    def __init__(self):
        pygame.font.init()
        self._font_sm = pygame.font.SysFont("Consolas,monospace", 14)
        self._font_md = pygame.font.SysFont("Consolas,monospace", 20, bold=True)
        self._font_lg = pygame.font.SysFont("Consolas,monospace", 32, bold=True)
        self._placeholder = self._make_placeholder()

    def _make_placeholder(self) -> pygame.Surface:
        surf = pygame.Surface((CAM_W, CAM_H))
        surf.fill((12, 16, 30))
        font = pygame.font.SysFont("Consolas,monospace", 22, bold=True)
        msgs = [
            "NO CAMERA DETECTED",
            "",
            "Keyboard controls active:",
            "← →  switch lanes",
            "↓    crouch",
            "↑    jump",
            "SPACE start   R restart",
        ]
        for i, msg in enumerate(msgs):
            col  = (0, 200, 255) if i == 0 else (160, 170, 190)
            s    = font.render(msg, True, col)
            surf.blit(s, (CAM_W//2 - s.get_width()//2, 200 + i * 34))
        return surf

    def draw(self, dest: pygame.Surface, frame_bgr, gesture: str, fps: float,
             offset_x: int = 0):
        # Convert BGR → RGB → Pygame surface
        if frame_bgr is not None:
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            # numpy is (H, W, 3); pygame wants (W, H, 3) transposed
            pg_surf   = pygame.surfarray.make_surface(
                np.transpose(frame_rgb, (1, 0, 2))
            )
        else:
            pg_surf = self._placeholder

        dest.blit(pg_surf, (offset_x, 0))

        # ── Top title bar ─────────────────────────────────────────────
        bar = pygame.Surface((CAM_W, 38), pygame.SRCALPHA)
        bar.fill((8, 12, 26, 210))
        dest.blit(bar, (offset_x, 0))
        pygame.draw.line(dest, (0, 200, 255),
                         (offset_x, 38), (offset_x + CAM_W, 38), 1)

        title = self._font_md.render("POSE CAM", True, (0, 200, 255))
        dest.blit(title, (offset_x + 12, 9))

        fps_txt = self._font_sm.render(f"FPS {fps:.1f}", True, (140, 160, 180))
        dest.blit(fps_txt, (offset_x + CAM_W - fps_txt.get_width() - 12, 12))

        # ── Divider line between panels ───────────────────────────────
        pygame.draw.line(dest, (0, 200, 255, 180),
                         (offset_x + CAM_W - 1, 0),
                         (offset_x + CAM_W - 1, CAM_H), 2)


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    pygame.init()
    pygame.display.set_caption("NEON RUN – Gesture Controlled Endless Runner")

    # Try to set a nice icon (neon square)
    icon = pygame.Surface((32, 32))
    icon.fill((0, 200, 255))
    pygame.draw.rect(icon, (0, 0, 0), (4, 4, 24, 24))
    pygame.draw.rect(icon, (0, 200, 255), (8, 8, 16, 16))
    pygame.display.set_icon(icon)

    screen = pygame.display.set_mode((WIN_W, WIN_H))
    clock  = pygame.time.Clock()

    # Launch camera thread
    cam_thread = CameraThread()
    cam_thread.start()

    # Game + webcam panel
    game         = Game()
    webcam_panel = WebcamPanel()

    prev_time = time.perf_counter()

    print("=" * 58)
    print("  NEON RUN – Gesture Controlled Endless Runner")
    print("=" * 58)
    print("  Controls:")
    print("   Lean LEFT / RIGHT  → switch lanes")
    print("   CROUCH DOWN        → roll under obstacles")
    print("   RAISE BOTH HANDS   → jump over floaters")
    print("   SPACE              → start game")
    print("   R                  → restart after game over")
    print("   ESC                → quit")
    print("=" * 58)

    running = True
    while running:
        now = time.perf_counter()
        dt  = min(now - prev_time, 0.05)   # cap at 50 ms to avoid spiral
        prev_time = now

        # ── Events ────────────────────────────────────────────────────
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                else:
                    game.handle_key(event.key)

        # Key held for crouch
        keys = pygame.key.get_pressed()
        if keys[pygame.K_DOWN]:
            game.player.crouch(True)
        elif not cam_thread._cam_ok:
            # Only release via keyboard if no camera
            game.player.crouch(False)

        # ── Camera + gesture ──────────────────────────────────────────
        frame_bgr, gesture, cam_fps = cam_thread.get_state()

        # ── Update game ───────────────────────────────────────────────
        game.update(gesture if cam_thread._cam_ok else None, dt)

        # ── Render ────────────────────────────────────────────────────
        screen.fill((5, 8, 18))

        # Left panel – webcam
        webcam_panel.draw(screen, frame_bgr, gesture, cam_fps, offset_x=0)

        # Right panel – game
        game.draw(screen, offset_x=GAME_W, offset_y=0)

        pygame.display.flip()
        clock.tick(TARGET_FPS)

    # ── Cleanup ───────────────────────────────────────────────────────
    print("\nShutting down…")
    cam_thread.stop()
    cam_thread.join(timeout=2.0)
    pygame.quit()
    sys.exit(0)


if __name__ == "__main__":
    main()
