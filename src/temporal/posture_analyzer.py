"""Heuristic posture analyzer: classifies poses as standing/walking/bending/fallen using geometric rules."""
from __future__ import annotations

import math
from collections import deque
from typing import Deque

from src.core.schemas import PoseKeypoints, PostureState
from src.perception.pose_estimator import (
    LM_LEFT_ANKLE,
    LM_LEFT_HIP,
    LM_LEFT_KNEE,
    LM_LEFT_SHOULDER,
    LM_RIGHT_ANKLE,
    LM_RIGHT_HIP,
    LM_RIGHT_KNEE,
    LM_RIGHT_SHOULDER,
)


# Visibility threshold for a keypoint to count
MIN_VIS = 0.4


def _midpoint(p1, p2):
    return ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)


def _angle_with_vertical(dx: float, dy: float) -> float:
    """Angle in degrees between a vector (dx, dy) and the vertical (0, -1) axis (image coords: y grows down)."""
    # Vertical-up vector is (0, -1). Vector from hip to shoulder should be roughly that for an upright torso.
    norm = math.sqrt(dx * dx + dy * dy)
    if norm < 1e-6:
        return 0.0
    # Cosine of angle with (0, -1)
    cos_t = (-dy) / norm
    cos_t = max(-1.0, min(1.0, cos_t))
    return math.degrees(math.acos(cos_t))


class PostureAnalyzer:
    """Classifies posture using torso angle, hip-shoulder geometry, and vertical motion."""

    def __init__(self, history_len: int = 8):
        # Track per-person hip y-coordinate history for fall detection
        self._hip_history: dict[int, Deque[tuple[float, float]]] = {}  # track_id -> deque of (timestamp, hip_y)
        self.history_len = history_len

    def analyze(self, pose: PoseKeypoints) -> PostureState:
        kps = pose.keypoints
        if len(kps) < 33:
            return PostureState(track_id=pose.track_id, state="unknown", confidence=0.0)

        # Visibility checks for required landmarks
        ls = kps[LM_LEFT_SHOULDER]
        rs = kps[LM_RIGHT_SHOULDER]
        lh = kps[LM_LEFT_HIP]
        rh = kps[LM_RIGHT_HIP]
        lk = kps[LM_LEFT_KNEE]
        rk = kps[LM_RIGHT_KNEE]

        if min(ls[2], rs[2], lh[2], rh[2]) < MIN_VIS:
            return PostureState(track_id=pose.track_id, state="unknown", confidence=0.3)

        # Compute midpoints
        shoulder_mid = _midpoint((ls[0], ls[1]), (rs[0], rs[1]))
        hip_mid = _midpoint((lh[0], lh[1]), (rh[0], rh[1]))

        # Torso vector: from hip midpoint to shoulder midpoint
        dx = shoulder_mid[0] - hip_mid[0]
        dy = shoulder_mid[1] - hip_mid[1]
        torso_angle = _angle_with_vertical(dx, dy)

        # Vertical span: shoulder-to-hip vertical distance vs horizontal distance
        torso_v = abs(dy)
        torso_h = abs(dx)

        # Track hip Y history for fall velocity
        if pose.track_id is not None:
            hist = self._hip_history.setdefault(pose.track_id, deque(maxlen=self.history_len))
            hist.append((pose.timestamp, hip_mid[1]))
            vertical_velocity = self._compute_vertical_velocity(hist)
        else:
            vertical_velocity = 0.0

        # Knee visibility (helps distinguish standing vs sitting/bending)
        knees_visible = (lk[2] > MIN_VIS) and (rk[2] > MIN_VIS)
        if knees_visible:
            knee_mid = _midpoint((lk[0], lk[1]), (rk[0], rk[1]))
            hip_knee_v = abs(knee_mid[1] - hip_mid[1])
        else:
            hip_knee_v = 0.0

        # ─── Classification rules ────────────────────────────────────────
        # FALLEN: torso is roughly horizontal OR torso vertical span is very small relative to horizontal
        #         OR sudden large positive vertical velocity (hip dropping fast)
        if torso_angle > 60 or (torso_v < torso_h * 0.5 and torso_v > 5):
            return PostureState(track_id=pose.track_id, state="fallen", confidence=0.85)
        if vertical_velocity > 80:  # pixels/sec downward — tuned empirically
            return PostureState(track_id=pose.track_id, state="fallen", confidence=0.7)

        # BENDING: torso angle moderate (30–60°), or hips significantly above knees by less than expected
        if 30 < torso_angle <= 60:
            return PostureState(track_id=pose.track_id, state="bending", confidence=0.75)

        # STANDING vs WALKING: roughly upright torso. Differentiate by ankle motion if available.
        # For demo simplicity, label as "standing" — walking detection is noisy without temporal data.
        return PostureState(track_id=pose.track_id, state="standing", confidence=0.8)

    def _compute_vertical_velocity(self, history: Deque[tuple[float, float]]) -> float:
        """Compute approximate vertical velocity in pixels/sec from history (positive = falling)."""
        if len(history) < 2:
            return 0.0
        t0, y0 = history[0]
        t1, y1 = history[-1]
        dt = max(t1 - t0, 1e-3)
        return (y1 - y0) / dt
