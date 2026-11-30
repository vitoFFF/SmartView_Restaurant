from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List

from shapely.geometry import Polygon

from backend.config import TABLES_CONFIG_PATH


def _clamp_ring(coords: Any) -> List[List[float]]:
    pts: List[List[float]] = []
    for x, y in coords:
        pts.append([round(max(0.0, min(1.0, float(x))), 6), round(max(0.0, min(1.0, float(y))), 6)])
    if len(pts) > 3 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def generate_auto_rings(
    surface_polygon: List[List[float]],
    seating_pad: float = 0.06,
    waiter_pad: float = 0.12,
) -> Dict[str, List[List[float]]]:
    '''Generate clamped [0, 1] seating & waiter rings around a table surface polygon.'''
    if len(surface_polygon) < 3:
        raise ValueError("surface_polygon must contain at least 3 points")

    poly = Polygon(surface_polygon)
    if not poly.is_valid:
        poly = poly.buffer(0)

    seating_poly = poly.buffer(float(seating_pad), join_style=2)
    waiter_poly = poly.buffer(float(waiter_pad), join_style=2)

    if seating_poly.geom_type == "MultiPolygon":
        seating_poly = max(seating_poly.geoms, key=lambda g: g.area)
    if waiter_poly.geom_type == "MultiPolygon":
        waiter_poly = max(waiter_poly.geoms, key=lambda g: g.area)

    return {
        "detection_polygon": _clamp_ring(seating_poly.exterior.coords),
        "waiter_polygon": _clamp_ring(waiter_poly.exterior.coords),
    }


class TablesRepository:
    '''Thread-safe repository for `tables_config.json` with camera_id, station & capacity defaults.'''

    def __init__(self, path: Path = TABLES_CONFIG_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    @staticmethod
    def normalize_table(raw: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(raw)
        item.setdefault("color", "#06b6d4")
        item.setdefault("station", "Main Hall")
        item["camera_id"] = str(item.get("camera_id") or "default").strip() or "default"
        item["capacity"] = int(item.get("capacity") or 4)
        return item

    def load(self) -> List[Dict[str, Any]]:
        with self._lock:
            if not self.path.is_file():
                return []
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, list):
                    return []
                return [self.normalize_table(t) for t in data if isinstance(t, dict)]
            except Exception as exc:
                print(f"⚠️ [TablesRepository] Failed to load {self.path}: {exc}")
                return []

    def save(self, tables_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        with self._lock:
            normalized = [self.normalize_table(t) for t in tables_data]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(normalized, f, indent=2)
            return normalized


tables_repo = TablesRepository()
