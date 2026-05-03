from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Detection(BaseModel):
    id: int
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]
    track_id: Optional[int] = None


class PoseKeypoints(BaseModel):
    track_id: Optional[int] = None
    keypoints: list[tuple[float, float, float]]
    timestamp: float


class PostureState(BaseModel):
    track_id: Optional[int] = None
    state: Literal["standing", "walking", "bending", "fallen", "unknown"]
    confidence: float


class ZoneViolation(BaseModel):
    track_id: Optional[int] = None
    zone_id: str
    zone_name: str


class ViolationEvent(BaseModel):
    id: Optional[int] = None
    timestamp: datetime
    track_id: Optional[int] = None
    violation_types: list[str]
    risk_score: float
    confidence: float
    bbox: Optional[tuple[float, float, float, float]] = None
    frame_path: Optional[str] = None
    llm_summary: Optional[str] = None


class RiskAssessment(BaseModel):
    track_id: Optional[int] = None
    risk_score: float = Field(ge=0, le=100)
    contributing_factors: dict[str, float]
    violation_types: list[str]
