from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from backend.config import CAMERAS_CONFIG_PATH, VIDEOS_DIR


def resolve_camera_source(source: str) -> Union[str, Path]:
    raw = str(source or "").strip()
    if "://" in raw:
        return raw
    p = Path(raw)
    if p.is_file():
        return p
    in_videos = VIDEOS_DIR / raw
    if in_videos.is_file():
        return in_videos
    return in_videos if not p.is_absolute() else p


class CamerasRepository:
    '''Thread-safe repository for `backend/cameras.json` with MP4 auto-seeding.'''

    def __init__(self, path: Path = CAMERAS_CONFIG_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    @staticmethod
    def normalize_camera(raw: Dict[str, Any], index: int = 0) -> Dict[str, Any]:
        cid = str(raw.get("id") or f"cam_{index + 1}").strip() or f"cam_{index + 1}"
        name = str(raw.get("name") or (f"Camera {index + 1}" if cid != "default" else "Main Hall")).strip()
        station = str(raw.get("station") or "Main Hall").strip() or "Main Hall"
        source = str(raw.get("source") or "test_video.mp4").strip()
        enabled = bool(raw.get("enabled", True))
        loop = bool(raw.get("loop", True))
        max_width = raw.get("max_width")
        item: Dict[str, Any] = {
            "id": cid,
            "name": name,
            "station": station,
            "source": source,
            "enabled": enabled,
            "loop": loop,
        }
        if max_width is not None:
            item["max_width"] = int(max_width)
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
                return [self.normalize_camera(c, idx) for idx, c in enumerate(data) if isinstance(c, dict)]
            except Exception as exc:
                print(f"⚠️ [CamerasRepository] Failed to load {self.path}: {exc}")
                return []

    def save(self, cameras_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        with self._lock:
            seen = set()
            normalized: List[Dict[str, Any]] = []
            for idx, c in enumerate(cameras_data):
                item = self.normalize_camera(c, idx)
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                normalized.append(item)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(normalized, f, indent=2, ensure_ascii=False)
            return normalized

    def ensure_seeded(self, default_video: str = "test_video.mp4") -> List[Dict[str, Any]]:
        with self._lock:
            existing = self.load()
            if existing:
                return existing

            VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
            mp4s = sorted(VIDEOS_DIR.glob("*.mp4"), key=lambda p: (p.name != default_video, p.name.lower()))
            seeded: List[Dict[str, Any]] = []
            if not mp4s:
                seeded.append(
                    {
                        "id": "default",
                        "name": "Main Hall",
                        "station": "Main Hall",
                        "source": default_video,
                        "enabled": True,
                        "loop": True,
                    }
                )
            else:
                station_cycle = ["Main Hall", "Main Hall", "Terrace", "VIP", "Bar", "Terrace", "Lounge"]
                for idx, mp4 in enumerate(mp4s):
                    cid = "default" if idx == 0 else f"cam_{idx + 1}"
                    st = station_cycle[idx % len(station_cycle)]
                    name = "Main Hall" if idx == 0 else f"Camera {idx + 1} ({mp4.stem})"
                    seeded.append(
                        {
                            "id": cid,
                            "name": name,
                            "station": st,
                            "source": mp4.name,
                            "enabled": True,
                            "loop": True,
                        }
                    )
            return self.save(seeded)

    def get(self, camera_id: str) -> Optional[Dict[str, Any]]:
        for c in self.load():
            if c["id"] == camera_id:
                return c
        return None

    def upsert(self, cam_data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            cams = self.load()
            item = self.normalize_camera(cam_data, len(cams))
            replaced = False
            for idx, existing in enumerate(cams):
                if existing["id"] == item["id"]:
                    cams[idx] = item
                    replaced = True
                    break
            if not replaced:
                cams.append(item)
            self.save(cams)
            return item

    def delete(self, camera_id: str) -> bool:
        with self._lock:
            if camera_id == "default":
                return False
            cams = self.load()
            filtered = [c for c in cams if c["id"] != camera_id]
            if len(filtered) == len(cams):
                return False
            self.save(filtered)
            return True


cameras_repo = CamerasRepository()
