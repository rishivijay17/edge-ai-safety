"""SQLAlchemy ORM models for incident persistence."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    track_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    violation_types: Mapped[str] = mapped_column(String(500))
    risk_score: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    bbox_x1: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    bbox_y1: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    bbox_x2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    bbox_y2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    frame_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    llm_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "track_id": self.track_id,
            "violation_types": self.violation_types.split(",") if self.violation_types else [],
            "risk_score": self.risk_score,
            "confidence": self.confidence,
            "bbox": (self.bbox_x1, self.bbox_y1, self.bbox_x2, self.bbox_y2) if self.bbox_x1 is not None else None,
            "frame_path": self.frame_path,
            "llm_summary": self.llm_summary,
        }
