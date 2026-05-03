"""
gesture_controller.py
---------------------
Handles webcam capture, MediaPipe pose detection, and gesture recognition
for the gesture-controlled badminton game.

Regions (based on torso X position, normalised 0-1):
  LEFT   : torso_x < 0.33
  CENTER : 0.33 ≤ torso_x ≤ 0.66
  RIGHT  : torso_x > 0.66

Crouch / DOWN: torso Y significantly lower than neutral (shoulders below mid-frame)

Hit detection: wrist velocity spike (fast swing) near shuttle zone
"""

import cv2
import mediapipe as mp
import numpy as np
import time
from collections import deque

# ── Landmark indices ───────────────────────────────────────────────────────────
LM = mp.solutions.pose.PoseLandmark
LEFT_SHOULDER  = LM.LEFT_SHOULDER.value
RIGHT_SHOULDER = LM.RIGHT_SHOULDER.value
LEFT_HIP       = LM.LEFT_HIP.value
RIGHT_HIP      = LM.RIGHT_HIP.value
LEFT_WRIST     = LM.LEFT_WRIST.value
RIGHT_WRIST    = LM.RIGHT_WRIST.value
LEFT_ELBOW     = LM.LEFT_ELBOW.value
RIGHT_ELBOW    = LM.RIGHT_ELBOW.value
LEFT_KNEE      = LM.LEFT_KNEE.value
RIGHT_KNEE     = LM.RIGHT_KNEE.value

# ── Constants ──────────────────────────────────────────────────────────────────
GESTURE_LEFT   = "LEFT"
GESTURE_RIGHT  = "RIGHT"
GESTURE_CENTER = "CENTER"
GESTURE_CROUCH = "CROUCH"

HIT_VEL_THRESHOLD = 0.025   # normalised velocity to trigger a swing
HISTORY_LEN       = 6       # frames to track for velocity


class GestureController:
    """
    Wraps MediaPipe Pose, captures webcam frames, computes gesture and
    hit events. Call update() each frame; it returns a rich state dict.
    """

    def __init__(self, cam_index: int = 0, flip: bool = True,
                 cam_w: int = 640, cam_h: int = 480):
        self.flip = flip

        # Webcam
        self.cap = cv2.VideoCapture(cam_index)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,  cam_w)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cam_h)
        self.cap.set(cv2.CAP_PROP_FPS, 30)

        if not self.cap.isOpened():
            raise RuntimeError(f"Cannot open camera index {cam_index}")

        # MediaPipe
        self._mp_pose = mp.solutions.pose
        self._pose    = self._mp_pose.Pose(
            model_complexity=0,
            smooth_landmarks=True,
            enable_segmentation=False,
            min_detection_confidence=0.55,
            min_tracking_confidence=0.55,
        )
        self._drawing = mp.solutions.drawing_utils
        self._drawing_styles = mp.solutions.drawing_styles

        # State
        self.gesture      = GESTURE_CENTER
        self.hit_left     = False   # left wrist swing detected this frame
        self.hit_right    = False   # right wrist swing detected this frame
        self.landmarks    = None
        self._neutral_y   = None    # calibrated torso neutral Y
        self._frame_count = 0

        # Wrist velocity history (deque of (x, y) normalised coords)
        self._lw_hist: deque = deque(maxlen=HISTORY_LEN)
        self._rw_hist: deque = deque(maxlen=HISTORY_LEN)
        self._lw_vel  = 0.0
        self._rw_vel  = 0.0

        # Cooldown to avoid multiple hits per swing
        self._hit_cooldown_l = 0.0
        self._hit_cooldown_r = 0.0
        self._last_time      = time.perf_counter()

        # FPS tracking
        self._fps_times: deque = deque(maxlen=30)

    # ──────────────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────────────

    def update(self):
        """
        Capture one frame, run pose, compute gesture + hit events.

        Returns
        -------
        frame_bgr   : annotated BGR frame (or None if capture failed)
        gesture     : str  – one of GESTURE_* constants
        fps         : float
        state       : dict with detailed landmark info
        """
        now = time.perf_counter()
        dt  = now - self._last_time
        self._last_time = now

        # FPS
        self._fps_times.append(now)
        fps = len(self._fps_times) / max(1e-6, self._fps_times[-1] - self._fps_times[0]) \
              if len(self._fps_times) > 1 else 0.0

        # Tick cooldowns
        self._hit_cooldown_l = max(0.0, self._hit_cooldown_l - dt)
        self._hit_cooldown_r = max(0.0, self._hit_cooldown_r - dt)

        # Reset per-frame hit flags
        self.hit_left  = False
        self.hit_right = False

        ret, raw = self.cap.read()
        if not ret or raw is None:
            return None, self.gesture, fps, {}

        if self.flip:
            raw = cv2.flip(raw, 1)

        self._frame_count += 1

        # Pose inference
        rgb    = cv2.cvtColor(raw, cv2.COLOR_BGR2RGB)
        result = self._pose.process(rgb)

        state = {}
        if result.pose_landmarks:
            lm = result.pose_landmarks.landmark
            self.landmarks = lm

            # ── Torso centre ───────────────────────────────────────────
            ls = lm[LEFT_SHOULDER]
            rs = lm[RIGHT_SHOULDER]
            lh = lm[LEFT_HIP]
            rh = lm[RIGHT_HIP]

            torso_x = (ls.x + rs.x + lh.x + rh.x) / 4.0
            torso_y = (ls.y + rs.y + lh.y + rh.y) / 4.0

            # Calibrate neutral Y from early frames
            if self._frame_count <= 30:
                if self._neutral_y is None:
                    self._neutral_y = torso_y
                else:
                    self._neutral_y = self._neutral_y * 0.85 + torso_y * 0.15

            neutral_y = self._neutral_y or 0.5

            # ── Gesture: movement region ───────────────────────────────
            crouch_delta = torso_y - neutral_y   # positive = dropped lower
            if crouch_delta > 0.09:
                gesture = GESTURE_CROUCH
            elif torso_x < 0.33:
                gesture = GESTURE_LEFT
            elif torso_x > 0.67:
                gesture = GESTURE_RIGHT
            else:
                gesture = GESTURE_CENTER
            self.gesture = gesture

            # ── Wrist positions ────────────────────────────────────────
            lw = lm[LEFT_WRIST]
            rw = lm[RIGHT_WRIST]

            self._lw_hist.append((lw.x, lw.y))
            self._rw_hist.append((rw.x, rw.y))

            self._lw_vel = self._compute_velocity(self._lw_hist)
            self._rw_vel = self._compute_velocity(self._rw_hist)

            # Hit detection
            if self._lw_vel > HIT_VEL_THRESHOLD and self._hit_cooldown_l <= 0:
                self.hit_left          = True
                self._hit_cooldown_l   = 0.35
            if self._rw_vel > HIT_VEL_THRESHOLD and self._hit_cooldown_r <= 0:
                self.hit_right         = True
                self._hit_cooldown_r   = 0.35

            state = {
                "torso_x":    torso_x,
                "torso_y":    torso_y,
                "lw_x":       lw.x,   "lw_y": lw.y,
                "rw_x":       rw.x,   "rw_y": rw.y,
                "lw_vel":     self._lw_vel,
                "rw_vel":     self._rw_vel,
                "hit_left":   self.hit_left,
                "hit_right":  self.hit_right,
                "neutral_y":  neutral_y,
            }

        # ── Draw pose + overlay onto frame ────────────────────────────
        annotated = self._draw_frame(raw, result, state)

        return annotated, self.gesture, fps, state

    def release(self):
        self.cap.release()
        self._pose.close()

    # ──────────────────────────────────────────────────────────────────────────
    # Private helpers
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _compute_velocity(hist: deque) -> float:
        """Return approximate speed from recent history (normalised coords)."""
        if len(hist) < 3:
            return 0.0
        # Use displacement over last 3 frames
        dx = hist[-1][0] - hist[-3][0]
        dy = hist[-1][1] - hist[-3][1]
        return math.sqrt(dx*dx + dy*dy) if False else (dx*dx + dy*dy) ** 0.5

    def _draw_frame(self, frame: np.ndarray, result, state: dict) -> np.ndarray:
        """Draw pose skeleton + region dividers + HUD onto the webcam frame."""
        h, w = frame.shape[:2]

        # ── Pose skeleton ──────────────────────────────────────────────
        if result.pose_landmarks:
            self._drawing.draw_landmarks(
                frame,
                result.pose_landmarks,
                self._mp_pose.POSE_CONNECTIONS,
                landmark_drawing_spec=self._drawing.DrawingSpec(
                    color=(0, 230, 255), thickness=2, circle_radius=3),
                connection_drawing_spec=self._drawing.DrawingSpec(
                    color=(0, 160, 200), thickness=2),
            )

        # ── Region dividers ────────────────────────────────────────────
        div_col = (0, 200, 255)
        cv2.line(frame, (w//3, 0),       (w//3, h),       div_col, 1)
        cv2.line(frame, (2*w//3, 0),     (2*w//3, h),     div_col, 1)
        cv2.line(frame, (0, h//2),       (w, h//2),       div_col, 1)

        region_labels = [("LEFT", (8, 24)), ("CENTER", (w//3+8, 24)),
                         ("RIGHT", (2*w//3+8, 24))]
        for txt, pos in region_labels:
            cv2.putText(frame, txt, pos, cv2.FONT_HERSHEY_SIMPLEX,
                        0.5, (0, 220, 255), 1, cv2.LINE_AA)
        cv2.putText(frame, "DOWN", (8, h//2+18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 255), 1, cv2.LINE_AA)

        # ── Wrist velocity indicators ──────────────────────────────────
        if state:
            lw_col = (0, 255, 100) if state.get("hit_left")  else (100, 100, 255)
            rw_col = (0, 255, 100) if state.get("hit_right") else (100, 100, 255)

            lx = int(state["lw_x"] * w)
            ly = int(state["lw_y"] * h)
            rx = int(state["rw_x"] * w)
            ry = int(state["rw_y"] * h)

            cv2.circle(frame, (lx, ly), 14, lw_col, -1)
            cv2.circle(frame, (lx, ly), 14, (255,255,255), 1)
            cv2.circle(frame, (rx, ry), 14, rw_col, -1)
            cv2.circle(frame, (rx, ry), 14, (255,255,255), 1)

            # Velocity bar (left side)
            bar_h = int(min(state["lw_vel"] / HIT_VEL_THRESHOLD, 1.0) * 60)
            cv2.rectangle(frame, (4, h-70), (14, h-10), (40,40,40), -1)
            cv2.rectangle(frame, (4, h-10-bar_h), (14, h-10), lw_col, -1)

            bar_h2 = int(min(state["rw_vel"] / HIT_VEL_THRESHOLD, 1.0) * 60)
            cv2.rectangle(frame, (w-15, h-70), (w-5, h-10), (40,40,40), -1)
            cv2.rectangle(frame, (w-15, h-10-bar_h2), (w-5, h-10), rw_col, -1)

        # ── Gesture badge ──────────────────────────────────────────────
        gesture_txt = self.gesture
        gx, gy = w//2, h - 22
        badge_w = 120
        cv2.rectangle(frame, (gx-badge_w//2, gy-16), (gx+badge_w//2, gy+8),
                      (10, 15, 30), -1)
        cv2.rectangle(frame, (gx-badge_w//2, gy-16), (gx+badge_w//2, gy+8),
                      (0, 200, 255), 1)
        cv2.putText(frame, gesture_txt, (gx - len(gesture_txt)*6, gy),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 230, 255), 1, cv2.LINE_AA)

        # HIT flash overlay
        if self.hit_left or self.hit_right:
            overlay = frame.copy()
            cv2.rectangle(overlay, (0, 0), (w, h), (0, 255, 180), -1)
            cv2.addWeighted(overlay, 0.12, frame, 0.88, 0, frame)
            cv2.putText(frame, "HIT!", (w//2-28, h//2),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 200), 3, cv2.LINE_AA)

        return frame


# Make math import work (used inside the class before import at top)
import math
