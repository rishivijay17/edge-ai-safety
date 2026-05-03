"""Main perception pipeline orchestrator. Frame in → annotated frame + violations out."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from shapely.geometry import box as shapely_box

from src.core.schemas import Detection, RiskAssessment, ZoneViolation
from src.fusion.decision_engine import DecisionEngine
from src.perception.detector import PPEDetector, get_persons
from src.perception.pose_estimator import (
    LM_LEFT_ANKLE,
    LM_RIGHT_ANKLE,
    PoseEstimator,
)
from src.temporal.posture_analyzer import PostureAnalyzer
from src.zones.zone_manager import ZoneManager


@dataclass
class FrameResult:
    annotated_frame: np.ndarray
    detections: list[Detection]
    assessments: list[RiskAssessment]
    fps: float


# Color map (BGR for OpenCV)
COLOR_GREEN = (0, 200, 0)
COLOR_RED = (0, 0, 255)
COLOR_YELLOW = (0, 215, 255)
COLOR_BLUE = (255, 120, 0)
COLOR_WHITE = (255, 255, 255)
COLOR_BLACK = (0, 0, 0)
COLOR_PURPLE = (200, 50, 200)


class SafetyPipeline:
    def __init__(
        self,
        model_path: str = "models/ppe_yolov8.pt",
        settings_path: str = "configs/settings.yaml",
        zones_path: str = "configs/zones.json",
        device: str = "cpu",
    ):
        self.detector = PPEDetector(model_path, device=device)
        self.pose_estimator = PoseEstimator()
        self.posture_analyzer = PostureAnalyzer()
        self.zone_manager = ZoneManager(zones_path)
        self.decision_engine = DecisionEngine(settings_path)
        self._last_time = time.time()
        self._fps_smoothed = 0.0

    def process_frame(self, frame_bgr: np.ndarray) -> FrameResult:
        # ── 1. Detection + tracking ───────────────────────────
        detections = self.detector.detect_and_track(frame_bgr)
        persons = get_persons(detections)

        # Build helmet/no-helmet maps by spatial proximity to persons
        helmet_dets = [d for d in detections if d.class_name == "helmet"]
        no_helmet_dets = [d for d in detections if d.class_name == "no-helmet"]
        vest_dets = [d for d in detections if d.class_name == "vest"]
        no_vest_dets = [d for d in detections if d.class_name == "no-vest"]

        # ── 2. Pose estimation (full frame, single-person assumption for demo) ──
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        primary_track_id = persons[0].track_id if persons else None
        pose = self.pose_estimator.estimate(rgb, track_id=primary_track_id)

        # ── 3. Posture analysis ────────────────────────────────
        posture = self.posture_analyzer.analyze(pose) if pose else None

        # ── 4. Zone check (bbox overlap with zone polygon) ──
        zone_violations = []
        foot_point = None
        if pose and len(pose.keypoints) >= 33:
            la = pose.keypoints[LM_LEFT_ANKLE]
            ra = pose.keypoints[LM_RIGHT_ANKLE]
            if la[2] > 0.4 and ra[2] > 0.4:
                foot_point = ((la[0] + ra[0]) / 2.0, (la[1] + ra[1]) / 2.0)

        # Per-person bbox overlap check against each zone polygon
        person_zone_map: dict[int, list[ZoneViolation]] = {}
        for p in persons:
            if p.track_id is None:
                continue
            person_box = shapely_box(p.bbox[0], p.bbox[1], p.bbox[2], p.bbox[3])
            for zone in self.zone_manager.zones:
                if zone.type != "restricted":
                    continue
                if person_box.intersects(zone.polygon):
                    zv = ZoneViolation(track_id=p.track_id, zone_id=zone.id, zone_name=zone.name)
                    zone_violations.append(zv)
                    person_zone_map.setdefault(p.track_id, []).append(zv)

        # ── 5. Build assessments per person ────────────────────
        assessments: list[RiskAssessment] = []
        for p in persons:
            tid = p.track_id

            # Helmet status: detect if a "no-helmet" box overlaps this person's head region
            no_helmet = self._has_no_helmet(p, no_helmet_dets, helmet_dets)
            no_vest = self._has_no_vest(p, no_vest_dets, vest_dets)

            in_zone = tid in person_zone_map and len(person_zone_map[tid]) > 0
            unsafe_posture = posture is not None and posture.state == "bending" and tid == primary_track_id
            fall = posture is not None and posture.state == "fallen" and tid == primary_track_id

            assessment = self.decision_engine.assess(
                track_id=tid,
                no_helmet=no_helmet,
                no_vest=no_vest,
                in_restricted_zone=in_zone,
                unsafe_posture=unsafe_posture,
                fall_detected=fall,
            )
            assessments.append(assessment)

        # ── 6. FPS ─────────────────────────────────────────────
        now = time.time()
        dt = now - self._last_time
        self._last_time = now
        instant_fps = 1.0 / dt if dt > 0 else 0.0
        self._fps_smoothed = 0.9 * self._fps_smoothed + 0.1 * instant_fps if self._fps_smoothed > 0 else instant_fps

        # ── 7. Annotation ──────────────────────────────────────
        annotated = self._annotate(frame_bgr, detections, persons, pose, posture, assessments, foot_point)

        return FrameResult(
            annotated_frame=annotated,
            detections=detections,
            assessments=assessments,
            fps=self._fps_smoothed,
        )

    def _has_no_helmet(self, person, no_helmet_dets, helmet_dets):
        """Determine if a person is missing a helmet, with bias toward compliance.

        For PPE-only models where person detections ARE helmet/no-helmet detections,
        we use a tie-breaker: if both helmet and no-helmet boxes overlap the same head region,
        the higher-confidence one wins, with a slight bias toward 'helmet' (compliance)."""
        # Direct check: if this detection IS a helmet box, definitely helmeted
        if person.class_name == "helmet":
            return False

        # If this detection IS a no-helmet box, check if there's a nearby helmet box that overrides it
        if person.class_name == "no-helmet":
            # Look for any helmet detection that overlaps significantly with this no-helmet box
            for h in helmet_dets:
                if self._iou(person.bbox, h.bbox) > 0.30:
                    # There's a helmet detection in roughly the same region — trust the helmet
                    return False
            return True

        # For real 'person' bboxes, check head region
        if not no_helmet_dets and not helmet_dets:
            return False
        head_region = self._head_region(person.bbox)
        # Helmet detection wins ties
        for h in helmet_dets:
            if self._iou(head_region, h.bbox) > 0.05:
                return False
        for nh in no_helmet_dets:
            if self._iou(head_region, nh.bbox) > 0.05:
                return True
        return False

    def _has_no_vest(self, person, no_vest_dets, vest_dets):
        """Determine if a person is missing a vest. Returns False if model has no vest classes."""
        # If the model has no vest classes at all (like our PPE-only model with just Hardhat/NO-Hardhat),
        # disable vest violation reporting entirely to avoid noise.
        if not no_vest_dets and not vest_dets:
            return False
        # Direct check first
        if person.class_name == "no-vest":
            return True
        if person.class_name == "vest":
            return False
        torso = self._torso_region(person.bbox)
        for nv in no_vest_dets:
            if self._iou(torso, nv.bbox) > 0.05:
                return True
        for v in vest_dets:
            if self._iou(torso, v.bbox) > 0.05:
                return False
        return False

    @staticmethod
    def _head_region(bbox: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x1, y1, x2, y2 = bbox
        h = y2 - y1
        return (x1, y1, x2, y1 + h * 0.3)

    @staticmethod
    def _torso_region(bbox: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x1, y1, x2, y2 = bbox
        h = y2 - y1
        return (x1, y1 + h * 0.25, x2, y1 + h * 0.7)

    @staticmethod
    def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        ix1, iy1 = max(ax1, bx1), max(ay1, by1)
        ix2, iy2 = min(ax2, bx2), min(ay2, by2)
        iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
        inter = iw * ih
        if inter == 0:
            return 0.0
        a_area = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
        b_area = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
        union = a_area + b_area - inter
        return inter / union if union > 0 else 0.0

    def _annotate(
        self,
        frame,
        detections,
        persons,
        pose,
        posture,
        assessments,
        foot_point,
    ):
        out = frame.copy()

        # ── Draw zones ─────────────────────────────────────────
        for zone in self.zone_manager.zones:
            pts = np.array(zone.polygon_coords, dtype=np.int32).reshape((-1, 1, 2))
            overlay = out.copy()
            cv2.fillPoly(overlay, [pts], (0, 0, 200))
            out = cv2.addWeighted(overlay, 0.2, out, 0.8, 0)
            cv2.polylines(out, [pts], True, COLOR_RED, 2)
            if len(zone.polygon_coords) > 0:
                lbl_pos = zone.polygon_coords[0]
                cv2.putText(out, zone.name, (int(lbl_pos[0]) + 5, int(lbl_pos[1]) + 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, COLOR_RED, 2)

        # ── Draw all detections (color-coded) ─────────────────
        for d in detections:
            x1, y1, x2, y2 = map(int, d.bbox)
            color = self._color_for_class(d.class_name)
            cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
            label = f"{d.class_name} {d.confidence:.2f}"
            if d.track_id is not None:
                label = f"ID#{d.track_id} {label}"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(out, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
            cv2.putText(out, label, (x1 + 2, y1 - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_BLACK, 1)

        # ── Draw pose skeleton ────────────────────────────────
        if pose:
            self._draw_skeleton(out, pose.keypoints)

        # ── Draw foot point ───────────────────────────────────
        if foot_point:
            cv2.circle(out, (int(foot_point[0]), int(foot_point[1])), 6, COLOR_PURPLE, -1)

        # ── Per-person risk panel on each bbox ────────────────
        risk_by_track = {a.track_id: a for a in assessments if a.track_id is not None}
        for p in persons:
            tid = p.track_id
            if tid is None:
                continue
            a = risk_by_track.get(tid)
            if not a:
                continue
            x1, y1, x2, y2 = map(int, p.bbox)
            risk = a.risk_score
            color = COLOR_GREEN if risk < 30 else (COLOR_YELLOW if risk < 60 else COLOR_RED)
            # Risk bar above bbox
            bar_x1, bar_y1 = x1, max(0, y1 - 28)
            bar_x2, bar_y2 = x2, max(0, y1 - 8)
            cv2.rectangle(out, (bar_x1, bar_y1), (bar_x2, bar_y2), COLOR_BLACK, -1)
            fill_w = int((bar_x2 - bar_x1) * (risk / 100.0))
            cv2.rectangle(out, (bar_x1, bar_y1), (bar_x1 + fill_w, bar_y2), color, -1)
            cv2.putText(out, f"RISK {int(risk)}", (bar_x1 + 4, bar_y2 - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_WHITE, 1)
            # Violation list under bbox
            if a.violation_types:
                vt_text = " | ".join(v.upper().replace("_", " ") for v in a.violation_types)
                cv2.putText(out, vt_text, (x1, min(out.shape[0] - 4, y2 + 18)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_RED, 2)

        # ── Posture state label ───────────────────────────────
        if posture and pose:
            head = pose.keypoints[0]  # nose
            if head[2] > 0.4:
                px, py = int(head[0]), int(head[1] - 30)
                state_color = COLOR_RED if posture.state == "fallen" else (COLOR_YELLOW if posture.state == "bending" else COLOR_GREEN)
                cv2.putText(out, f"POSTURE: {posture.state.upper()}", (px, py),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, state_color, 2)

        # ── Top status bar ────────────────────────────────────
        h, w = out.shape[:2]
        cv2.rectangle(out, (0, 0), (w, 36), COLOR_BLACK, -1)
        cv2.putText(out, f"Edge-AI Industrial Safety  |  Workers: {len(persons)}  |  FPS: {self._fps_smoothed:.1f}",
                    (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, COLOR_WHITE, 2)
        # Highest risk badge
        if assessments:
            max_a = max(assessments, key=lambda a: a.risk_score)
            badge_color = COLOR_GREEN if max_a.risk_score < 30 else (COLOR_YELLOW if max_a.risk_score < 60 else COLOR_RED)
            badge_text = f"MAX RISK: {int(max_a.risk_score)}"
            cv2.rectangle(out, (w - 220, 4), (w - 4, 32), badge_color, -1)
            cv2.putText(out, badge_text, (w - 210, 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, COLOR_BLACK, 2)

        return out

    @staticmethod
    def _color_for_class(class_name: str):
        return {
            "helmet": COLOR_GREEN,
            "no-helmet": COLOR_RED,
            "vest": COLOR_GREEN,
            "no-vest": COLOR_RED,
            "person": COLOR_BLUE,
        }.get(class_name, COLOR_YELLOW)

    @staticmethod
    def _draw_skeleton(img, keypoints):
        # MediaPipe pose connections (subset for performance)
        connections = [
            (11, 12), (11, 23), (12, 24), (23, 24),  # torso
            (11, 13), (13, 15),  # left arm
            (12, 14), (14, 16),  # right arm
            (23, 25), (25, 27), (27, 29), (27, 31),  # left leg
            (24, 26), (26, 28), (28, 30), (28, 32),  # right leg
        ]
        for a, b in connections:
            if a < len(keypoints) and b < len(keypoints):
                pa = keypoints[a]
                pb = keypoints[b]
                if pa[2] > 0.4 and pb[2] > 0.4:
                    cv2.line(img, (int(pa[0]), int(pa[1])), (int(pb[0]), int(pb[1])), (0, 255, 200), 2)
        for i, (x, y, v) in enumerate(keypoints):
            if v > 0.4:
                cv2.circle(img, (int(x), int(y)), 3, (0, 200, 255), -1)
