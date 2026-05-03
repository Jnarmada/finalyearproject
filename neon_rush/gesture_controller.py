"""
gesture_controller.py
---------------------
Handles real-time webcam capture, MediaPipe pose detection,
and gesture classification for the endless runner game.

Gestures detected:
  - LEFT   : torso center is in left zone
  - RIGHT  : torso center is in right zone
  - CENTER : torso center is in center zone
  - CROUCH : hips significantly lower than neutral / knees bent
  - JUMP   : both wrists above shoulders
"""

import cv2
import mediapipe as mp
import numpy as np
from collections import deque


# ── Constants ─────────────────────────────────────────────────────────────────
GESTURE_LEFT   = "LEFT"
GESTURE_RIGHT  = "RIGHT"
GESTURE_CENTER = "CENTER"
GESTURE_CROUCH = "CROUCH"
GESTURE_JUMP   = "JUMP"

# Smoothing window – higher = more stable but slightly more lag
SMOOTHING_WINDOW = 6

# Zone thresholds (fraction of frame width)
LEFT_ZONE_MAX   = 0.38   # torso x < this  → LEFT
RIGHT_ZONE_MIN  = 0.62   # torso x > this  → RIGHT

# Crouch: hip y position relative to shoulder y  (normalised coords)
# If hips are lower than shoulders by more than this fraction → crouch
CROUCH_THRESHOLD   = 0.18   # hips more than 18% of frame height below shoulders

# Jump: both wrists must be above (lower y value than) shoulders by this margin
JUMP_THRESHOLD = 0.04


class GestureController:
    """
    Wraps MediaPipe Pose, webcam capture, and gesture classification.

    Usage:
        gc = GestureController()
        while True:
            frame, gesture, fps, debug_info = gc.update()
            if frame is None:
                break
        gc.release()
    """

    def __init__(self, cam_index: int = 0, flip: bool = True):
        self.flip = flip

        # MediaPipe pose
        self._mp_pose     = mp.solutions.pose
        self._mp_drawing  = mp.solutions.drawing_utils
        self._mp_styles   = mp.solutions.drawing_styles
        self.pose = self._mp_pose.Pose(
            static_image_mode=False,
            model_complexity=1,
            smooth_landmarks=True,
            enable_segmentation=False,
            min_detection_confidence=0.55,
            min_tracking_confidence=0.55,
        )

        # Camera
        self.cap = cv2.VideoCapture(cam_index)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_FPS, 30)

        # Smoothing buffers
        self._x_buffer   = deque(maxlen=SMOOTHING_WINDOW)
        self._y_buffer   = deque(maxlen=SMOOTHING_WINDOW)

        # FPS tracking
        self._fps_buffer  = deque(maxlen=30)
        self._prev_tick   = cv2.getTickCount()

        # Neutral hip-y calibration (set during first few frames)
        self._neutral_hip_y    = None
        self._calibration_buf  = deque(maxlen=30)
        self._calibrated       = False

        # Last valid gesture (persists if pose lost)
        self.current_gesture   = GESTURE_CENTER

        # Visual overlay colours
        self._col_left   = (52,  152, 219)   # blue-ish
        self._col_right  = (231,  76,  60)   # red-ish
        self._col_center = (46,  204, 113)   # green-ish
        self._col_crouch = (241, 196,  15)   # yellow
        self._col_jump   = (155,  89, 182)   # purple


    # ── Public API ────────────────────────────────────────────────────────────

    def update(self):
        """
        Read one frame, run pose estimation, classify gesture.

        Returns:
            annotated_frame (np.ndarray | None)
            gesture         (str)
            fps             (float)
            debug_info      (dict)  – extra data for UI overlay
        """
        ret, frame = self.cap.read()
        if not ret:
            return None, self.current_gesture, 0.0, {}

        if self.flip:
            frame = cv2.flip(frame, 1)

        h, w = frame.shape[:2]
        fps  = self._compute_fps()

        # ── Pose detection ─────────────────────────────────────────────
        rgb     = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        results = self.pose.process(rgb)
        rgb.flags.writeable = True

        debug_info = {
            "torso_x": None,
            "torso_y": None,
            "pose_detected": False,
        }

        if results.pose_landmarks:
            lm = results.pose_landmarks.landmark
            debug_info["pose_detected"] = True

            # Key landmark indices
            L_SHOULDER = self._mp_pose.PoseLandmark.LEFT_SHOULDER
            R_SHOULDER = self._mp_pose.PoseLandmark.RIGHT_SHOULDER
            L_HIP      = self._mp_pose.PoseLandmark.LEFT_HIP
            R_HIP      = self._mp_pose.PoseLandmark.RIGHT_HIP
            L_WRIST    = self._mp_pose.PoseLandmark.LEFT_WRIST
            R_WRIST    = self._mp_pose.PoseLandmark.RIGHT_WRIST

            # Torso centre (average of shoulders)
            torso_x = (lm[L_SHOULDER.value].x + lm[R_SHOULDER.value].x) / 2
            torso_y = (lm[L_SHOULDER.value].y + lm[R_SHOULDER.value].y) / 2
            hip_y   = (lm[L_HIP.value].y      + lm[R_HIP.value].y)      / 2
            shoulder_y = torso_y

            # Smooth torso position
            self._x_buffer.append(torso_x)
            self._y_buffer.append(torso_y)
            smooth_x = float(np.mean(self._x_buffer))
            smooth_y = float(np.mean(self._y_buffer))

            debug_info["torso_x"] = smooth_x
            debug_info["torso_y"] = smooth_y

            # Calibrate neutral hip y
            self._calibration_buf.append(hip_y)
            if not self._calibrated and len(self._calibration_buf) == 30:
                self._neutral_hip_y = float(np.mean(self._calibration_buf))
                self._calibrated    = True

            # ── Classify gesture ───────────────────────────────────────
            wrist_l_y = lm[L_WRIST.value].y
            wrist_r_y = lm[R_WRIST.value].y

            jump = (
                wrist_l_y < shoulder_y - JUMP_THRESHOLD and
                wrist_r_y < shoulder_y - JUMP_THRESHOLD
            )

            crouch = False
            if self._calibrated and self._neutral_hip_y is not None:
                crouch = (hip_y - self._neutral_hip_y) > CROUCH_THRESHOLD

            if jump:
                gesture = GESTURE_JUMP
            elif crouch:
                gesture = GESTURE_CROUCH
            elif smooth_x < LEFT_ZONE_MAX:
                gesture = GESTURE_LEFT
            elif smooth_x > RIGHT_ZONE_MIN:
                gesture = GESTURE_RIGHT
            else:
                gesture = GESTURE_CENTER

            self.current_gesture = gesture

            # ── Draw landmarks ─────────────────────────────────────────
            self._mp_drawing.draw_landmarks(
                frame,
                results.pose_landmarks,
                self._mp_pose.POSE_CONNECTIONS,
                landmark_drawing_spec=self._mp_drawing.DrawingSpec(
                    color=(0, 255, 200), thickness=2, circle_radius=3
                ),
                connection_drawing_spec=self._mp_drawing.DrawingSpec(
                    color=(0, 180, 255), thickness=2
                ),
            )

            # Draw torso centre point
            cx = int(smooth_x * w)
            cy = int(smooth_y * h)
            cv2.circle(frame, (cx, cy), 10, (255, 255, 0), -1)
            cv2.circle(frame, (cx, cy), 12, (0, 0, 0),     2)

        # ── Draw zone overlay ──────────────────────────────────────────
        self._draw_zone_overlay(frame, w, h)
        self._draw_hud(frame, w, h, fps)

        return frame, self.current_gesture, fps, debug_info


    def release(self):
        """Release camera and MediaPipe resources."""
        self.cap.release()
        self.pose.close()


    # ── Private helpers ───────────────────────────────────────────────────────

    def _compute_fps(self) -> float:
        tick  = cv2.getTickCount()
        delta = (tick - self._prev_tick) / cv2.getTickFrequency()
        self._prev_tick = tick
        if delta > 0:
            self._fps_buffer.append(1.0 / delta)
        return float(np.mean(self._fps_buffer)) if self._fps_buffer else 0.0


    def _draw_zone_overlay(self, frame, w, h):
        """Draw semi-transparent zone dividers and labels."""
        overlay = frame.copy()

        left_x   = int(LEFT_ZONE_MAX   * w)
        right_x  = int(RIGHT_ZONE_MIN  * w)
        mid_y    = h // 2

        alpha = 0.18

        # LEFT zone
        cv2.rectangle(overlay, (0, 0), (left_x, h),  self._col_left,  -1)
        # CENTER zone
        cv2.rectangle(overlay, (left_x, 0), (right_x, h), self._col_center, -1)
        # RIGHT zone
        cv2.rectangle(overlay, (right_x, 0), (w, h), self._col_right, -1)
        # CROUCH zone (bottom half of center)
        cv2.rectangle(overlay, (left_x, mid_y), (right_x, h), self._col_crouch, -1)

        cv2.addWeighted(overlay, alpha, frame, 1 - alpha, 0, frame)

        # Divider lines
        lw = 2
        cv2.line(frame, (left_x,  0), (left_x,  h), self._col_left,   lw)
        cv2.line(frame, (right_x, 0), (right_x, h), self._col_right,  lw)
        cv2.line(frame, (left_x, mid_y), (right_x, mid_y), self._col_crouch, lw)

        # Zone labels
        font       = cv2.FONT_HERSHEY_DUPLEX
        font_scale = 0.55
        thickness  = 1

        def put(text, x, y, col):
            # Shadow
            cv2.putText(frame, text, (x+1, y+1), font, font_scale,
                        (0,0,0), thickness+1, cv2.LINE_AA)
            cv2.putText(frame, text, (x, y), font, font_scale,
                        col,   thickness, cv2.LINE_AA)

        put("LEFT",   8,          h//2,        self._col_left)
        put("CENTER", left_x + 8, h//2 - 15,  self._col_center)
        put("CROUCH", left_x + 8, mid_y + 20, self._col_crouch)
        put("RIGHT",  right_x+8, h//2,        self._col_right)


    def _draw_hud(self, frame, w, h, fps):
        """Draw gesture label + FPS counter."""
        gesture     = self.current_gesture
        col_map     = {
            GESTURE_LEFT:   self._col_left,
            GESTURE_RIGHT:  self._col_right,
            GESTURE_CENTER: self._col_center,
            GESTURE_CROUCH: self._col_crouch,
            GESTURE_JUMP:   self._col_jump,
        }
        col  = col_map.get(gesture, (255, 255, 255))
        font = cv2.FONT_HERSHEY_DUPLEX

        # Gesture badge (top centre)
        label  = f"  {gesture}  "
        scale  = 0.85
        thick  = 2
        (tw, th), _ = cv2.getTextSize(label, font, scale, thick)
        bx = (w - tw) // 2 - 6
        by = 10
        cv2.rectangle(frame, (bx, by), (bx+tw+12, by+th+10), (15,15,15), -1)
        cv2.rectangle(frame, (bx, by), (bx+tw+12, by+th+10), col, 2)
        cv2.putText(frame, label, (bx+6, by+th+4),
                    font, scale, col, thick, cv2.LINE_AA)

        # FPS (bottom-left)
        fps_text = f"FPS: {fps:.1f}"
        cv2.putText(frame, fps_text, (8, h-10),
                    font, 0.5, (200, 200, 200), 1, cv2.LINE_AA)

        # Calibration notice
        if not self._calibrated:
            frames_left = 30 - len(self._calibration_buf)
            msg = f"Calibrating... {frames_left}"
            cv2.putText(frame, msg, (8, h-30),
                        font, 0.5, (255, 200, 0), 1, cv2.LINE_AA)
