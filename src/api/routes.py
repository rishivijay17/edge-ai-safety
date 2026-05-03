"""REST routes for incidents and basic stats."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import desc, func, select

from src.db.models import Incident
from src.db.session import async_session_maker

router = APIRouter(prefix="/api")


@router.get("/health")
async def health():
    return {"status": "ok", "service": "edge-ai-safety"}


@router.get("/incidents")
async def list_incidents(limit: int = Query(50, le=500), offset: int = 0):
    async with async_session_maker() as session:
        result = await session.execute(
            select(Incident).order_by(desc(Incident.timestamp)).limit(limit).offset(offset)
        )
        rows = result.scalars().all()
    return {"incidents": [r.to_dict() for r in rows], "limit": limit, "offset": offset}


@router.get("/incidents/{incident_id}")
async def get_incident(incident_id: int):
    async with async_session_maker() as session:
        result = await session.execute(select(Incident).where(Incident.id == incident_id))
        incident = result.scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident.to_dict()


@router.get("/incidents/{incident_id}/snapshot")
async def get_incident_snapshot(incident_id: int):
    async with async_session_maker() as session:
        result = await session.execute(select(Incident).where(Incident.id == incident_id))
        incident = result.scalar_one_or_none()
    if not incident or not incident.frame_path:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    p = Path(incident.frame_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="Snapshot file missing")
    return FileResponse(p, media_type="image/jpeg")


@router.get("/stats")
async def stats():
    """Aggregate stats: total incidents, last 24h count, average risk, type breakdown."""
    async with async_session_maker() as session:
        total_q = await session.execute(select(func.count(Incident.id)))
        total = total_q.scalar() or 0

        cutoff = datetime.utcnow() - timedelta(hours=24)
        last_24h_q = await session.execute(
            select(func.count(Incident.id)).where(Incident.timestamp >= cutoff)
        )
        last_24h = last_24h_q.scalar() or 0

        avg_risk_q = await session.execute(select(func.avg(Incident.risk_score)))
        avg_risk = float(avg_risk_q.scalar() or 0.0)

        all_q = await session.execute(select(Incident.violation_types))
        type_counts: dict[str, int] = {}
        for (vts,) in all_q.all():
            for t in (vts or "").split(","):
                t = t.strip()
                if t:
                    type_counts[t] = type_counts.get(t, 0) + 1

    return {
        "total_incidents": total,
        "last_24h": last_24h,
        "average_risk_score": round(avg_risk, 2),
        "violation_type_counts": type_counts,
    }


@router.delete("/incidents/clear")
async def clear_incidents():
    """Clear all incidents from the database."""
    async with async_session_maker() as session:
        from sqlalchemy import delete
        await session.execute(delete(Incident))
        await session.commit()
    return {"status": "cleared", "message": "All incidents deleted"}


@router.get("/zones")
async def get_zones():
    p = Path("configs/zones.json")
    if not p.exists():
        return {"zones": []}
    return json.loads(p.read_text())
