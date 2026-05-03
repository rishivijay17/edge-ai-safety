"""Hybrid Decision Engine: fuses PPE + posture + zone signals into a continuous Risk Index."""
from __future__ import annotations

import yaml
from pathlib import Path

from src.core.schemas import RiskAssessment


class DecisionEngine:
    """Computes per-track Risk Index using weighted EMA smoothing."""

    def __init__(self, settings_file: str | Path):
        with open(settings_file) as f:
            cfg = yaml.safe_load(f)
        self.weights = cfg["risk"]["weights"]
        self.alpha = cfg["risk"]["ema_alpha"]
        self.alert_threshold = cfg["risk"]["alert_threshold"]
        self._risk_history: dict[int, float] = {}  # track_id -> previous EMA risk

    def assess(
        self,
        track_id: int | None,
        no_helmet: bool = False,
        no_vest: bool = False,
        in_restricted_zone: bool = False,
        unsafe_posture: bool = False,
        fall_detected: bool = False,
    ) -> RiskAssessment:
        contributing: dict[str, float] = {}
        if no_helmet:
            contributing["no_helmet"] = float(self.weights["no_helmet"])
        if no_vest:
            contributing["no_vest"] = float(self.weights["no_vest"])
        if in_restricted_zone:
            contributing["restricted_zone"] = float(self.weights["restricted_zone"])
        if unsafe_posture:
            contributing["unsafe_posture"] = float(self.weights["unsafe_posture"])
        if fall_detected:
            contributing["fall_detected"] = float(self.weights["fall_detected"])

        instant_risk = sum(contributing.values())
        instant_risk = min(instant_risk, 100.0)

        # EMA smoothing
        prev = self._risk_history.get(track_id, 0.0) if track_id is not None else 0.0
        smoothed = self.alpha * prev + (1.0 - self.alpha) * instant_risk
        if track_id is not None:
            self._risk_history[track_id] = smoothed

        violation_types = list(contributing.keys())
        return RiskAssessment(
            track_id=track_id,
            risk_score=smoothed,
            contributing_factors=contributing,
            violation_types=violation_types,
        )

    def is_alert(self, risk_score: float) -> bool:
        return risk_score >= self.alert_threshold
