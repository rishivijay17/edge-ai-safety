"""MediaPipe pose estimator with per-person bbox cropping."""
from __future__ import annotations

import time

import mediapipe as mp
import numpy as np

from src.core.schemas import PoseKeypoints


class PoseEstimator:
    """Wraps MediaPipe Pose. Processes either full frame or a person crop."""

    def __init__(self, min_detection_confidence: float = 0.5, min_tracking_confidence: float = 0.5):
        self._mp_pose = mp.solutions.pose
        self.pose = self._mp_pose.Pose(
            static_image_mode=False,
            model_complexity=1,
            min_detection_confidence=min_detection_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )

    def estimate(self, frame_rgb: np.ndarray, track_id: int | None = None) -> PoseKeypoints | None:
        """Run pose on an RGB frame (or crop). Returns PoseKeypoints or None if no pose found."""
        results = self.pose.process(frame_rgb)
        if not results.pose_landmarks:
            return None
        h, w = frame_rgb.shape[:2]
        kps: list[tuple[float, float, float]] = []
        for lm in results.pose_landmarks.landmark:
            kps.append((lm.x * w, lm.y * h, lm.visibility))
        return PoseKeypoints(track_id=track_id, keypoints=kps, timestamp=time.time())

    def close(self):
        self.pose.close()


# MediaPipe Pose landmark indices we care about (BlazePose 33-keypoint model)
LM_NOSE = 0
LM_LEFT_SHOULDER = 11
LM_RIGHT_SHOULDER = 12
LM_LEFT_HIP = 23
LM_RIGHT_HIP = 24
LM_LEFT_KNEE = 25
LM_RIGHT_KNEE = 26
LM_LEFT_ANKLE = 27
LM_RIGHT_ANKLE = 28
