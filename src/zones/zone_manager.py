"""Restricted zone management using Shapely polygons."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from shapely.geometry import Point, Polygon

from src.core.schemas import ZoneViolation


class Zone:
    def __init__(self, zone_id: str, name: str, polygon: list[tuple[float, float]], zone_type: str = "restricted"):
        self.id = zone_id
        self.name = name
        self.polygon_coords = polygon
        self.polygon = Polygon(polygon)
        self.type = zone_type

    def contains_point(self, x: float, y: float) -> bool:
        return self.polygon.contains(Point(x, y))


class ZoneManager:
    def __init__(self, zones_file: str | Path):
        self.zones: list[Zone] = []
        self.load(zones_file)

    def load(self, zones_file: str | Path):
        path = Path(zones_file)
        if not path.exists():
            self.zones = []
            return
        data = json.loads(path.read_text())
        self.zones = []
        for z in data.get("zones", []):
            poly = [tuple(pt) for pt in z["polygon"]]
            self.zones.append(Zone(z["id"], z["name"], poly, z.get("type", "restricted")))

    def check_violations(self, track_id: int | None, foot_point: tuple[float, float]) -> list[ZoneViolation]:
        """Given a foot point (e.g., midpoint of ankles), return list of zone violations."""
        violations: list[ZoneViolation] = []
        for zone in self.zones:
            if zone.type != "restricted":
                continue
            if zone.contains_point(foot_point[0], foot_point[1]):
                violations.append(ZoneViolation(track_id=track_id, zone_id=zone.id, zone_name=zone.name))
        return violations
