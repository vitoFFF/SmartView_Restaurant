from __future__ import annotations

import gc
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from shapely.geometry import Point, Polygon
from shapely.prepared import PreparedGeometry, prep
from ultralytics import YOLO

try:
    from ultralytics import FastSAM, SAM
except Exception:
    SAM, FastSAM = None, None

from backend.config import MODELS_DIR, TABLES_CONFIG_PATH
from backend.storage.tables_repo import TablesRepository


def _box_iou(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    """Intersection-over-union of two (x1, y1, x2, y2) boxes."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def resolve_model_path(model_name: str) -> Path:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = Path(model_name)
    fname = raw_path.name

    in_models = MODELS_DIR / fname
    if in_models.is_file():
        return in_models

    in_root = Path(fname)
    if in_root.is_file():
        return in_root

    if raw_path.is_file():
        return raw_path

    return MODELS_DIR / fname


def get_available_models() -> List[Dict[str, Any]]:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    models: List[Dict[str, Any]] = []
    for f in sorted(MODELS_DIR.glob("*.pt")):
        fname = f.name
        fname_lower = fname.lower()
        if "waiter" in fname_lower:
            category = "Custom Waiter Detectors"
        elif "pose" in fname_lower:
            category = "Pose Estimation"
        elif "seg" in fname_lower:
            category = "Instance Segmentation"
        elif "sam" in fname_lower:
            category = "SAM / FastSAM"
        elif "head" in fname_lower:
            category = "Custom Models"
        else:
            category = "Object Detection"
        models.append(
            {
                "name": fname,
                "path": str(f),
                "category": category,
                "size_mb": round(f.stat().st_size / (1024 * 1024), 1),
            }
        )
    return models


class TrackIdNormalizer:
    """Maps raw tracker IDs to compact 1..49 IDs with per-frame staleness expiry."""

    def __init__(self, max_idle_frames: int = 120) -> None:
        self.max_idle_frames = int(max_idle_frames)
        self.raw_to_clean: Dict[int, int] = {}
        self.last_seen: Dict[int, int] = {}
        self.available_ids: List[int] = list(range(1, 50))
        self.frame_counter: int = 0

    def reset(self) -> None:
        self.raw_to_clean.clear()
        self.last_seen.clear()
        self.available_ids = list(range(1, 50))
        self.frame_counter = 0

    def begin_frame(self) -> None:
        """Advance frame clock once per video frame and expire stale track IDs."""
        self.frame_counter += 1
        now = self.frame_counter
        stale = [r for r, last in self.last_seen.items() if now - last > self.max_idle_frames]
        for r in stale:
            clean = self.raw_to_clean.pop(r, None)
            if clean is not None and clean not in self.available_ids:
                self.available_ids.append(clean)
            self.last_seen.pop(r, None)
        if stale:
            self.available_ids.sort()

    def get_clean_id(self, raw_id: int) -> int:
        if raw_id not in self.raw_to_clean:
            if self.available_ids:
                self.raw_to_clean[raw_id] = self.available_ids.pop(0)
            else:
                self.raw_to_clean[raw_id] = (raw_id % 40) + 1
        self.last_seen[raw_id] = self.frame_counter
        return self.raw_to_clean[raw_id]


CompiledZone = Tuple[PreparedGeometry, Polygon, Point]


class RestaurantVisionEngine:
    def __init__(
        self,
        model_path: str = "yolo11x.pt",
        config_path: Path | str = TABLES_CONFIG_PATH,
        conf: float = 0.25,
        iou: float = 0.70,
        head_offset: float = 0.20,
        tracker: str = "bytetrack.yaml",
        load_model_on_init: bool = True,
    ) -> None:
        self.lock = threading.RLock()
        self.device: Any = 0 if torch.cuda.is_available() else "cpu"
        self.device_name: str = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
        print(f"\n🔥 [Saloon Vision Engine] Initializing model on Device: {self.device_name} (ID: {self.device})\n")

        self.conf = float(conf)
        self.iou = float(iou)
        self.head_offset = float(head_offset)
        self.tracker = tracker
        self.current_model_name = Path(model_path).name
        self.repo = TablesRepository(Path(config_path))
        self.tables: List[Dict[str, Any]] = []
        self._seating_zones: Dict[str, CompiledZone] = {}
        self._waiter_zones: Dict[str, CompiledZone] = {}

        self.normalizer = TrackIdNormalizer()
        self._last_frame_shape: Optional[Tuple[int, int]] = None
        self.model: Any = None
        self.model_type = "yolo"

        self.load_tables()
        if load_model_on_init:
            self._load_model(model_path)

    @staticmethod
    def _compile_polygon(points: Any) -> Optional[CompiledZone]:
        if not points or len(points) < 3:
            return None
        poly = Polygon(points)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty:
            return None
        return prep(poly), poly, poly.centroid

    def _rebuild_zone_cache(self) -> None:
        seating: Dict[str, CompiledZone] = {}
        waiter: Dict[str, CompiledZone] = {}
        for table in self.tables:
            tid = table["id"]
            s_pts = table.get("detection_polygon") or table.get("polygon") or []
            s_compiled = self._compile_polygon(s_pts)
            if s_compiled is not None:
                seating[tid] = s_compiled

            w_pts = table.get("waiter_polygon") or table.get("detection_polygon") or table.get("polygon") or []
            w_compiled = self._compile_polygon(w_pts)
            if w_compiled is not None:
                waiter[tid] = w_compiled

        self._seating_zones = seating
        self._waiter_zones = waiter

    def _load_model(self, model_name: str) -> None:
        resolved_path = resolve_model_path(model_name)
        resolved_str = str(resolved_path)
        self.current_model_name = resolved_path.name
        name_lower = self.current_model_name.lower()
        print(f"📦 [Saloon Vision] Loading model architecture from {resolved_str}...")

        if "sam2" in name_lower or "sam3" in name_lower or name_lower.startswith("sam_"):
            if SAM is not None:
                try:
                    self.model = SAM(resolved_str)
                    self.model_type = "sam"
                    return
                except Exception as e:
                    print(f"Note: Falling back to YOLO wrapper: {e}")
            self.model = YOLO(resolved_str)
            self.model_type = "yolo"
        elif "fastsam" in name_lower:
            if FastSAM is not None:
                try:
                    self.model = FastSAM(resolved_str)
                    self.model_type = "fastsam"
                    return
                except Exception:
                    pass
            self.model = YOLO(resolved_str)
            self.model_type = "fastsam"
        else:
            self.model = YOLO(resolved_str)
            self.model_type = "yolo"

    def set_model(self, model_name: str) -> bool:
        with self.lock:
            fname = Path(model_name).name
            if fname == self.current_model_name and self.model is not None:
                return True

            prev_model_name = self.current_model_name
            print(f"🔄 [Saloon Vision] Switching model from {prev_model_name} to {fname}...")

            if self.model is not None:
                try:
                    del self.model
                    self.model = None
                except Exception:
                    pass

            gc.collect()
            if torch.cuda.is_available():
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass

            try:
                self._load_model(model_name)
                print(f"✓ [Saloon Vision] Model {self.current_model_name} loaded successfully.")
                return True
            except Exception as e:
                print(f"❌ [Saloon Vision] Failed to load {model_name}: {e}")
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                try:
                    if prev_model_name and prev_model_name != fname:
                        self._load_model(prev_model_name)
                except Exception:
                    pass
                return False

    def update_settings(
        self,
        conf: Optional[float] = None,
        iou: Optional[float] = None,
        head_offset: Optional[float] = None,
        tracker: Optional[str] = None,
    ) -> None:
        with self.lock:
            if conf is not None:
                self.conf = float(conf)
            if iou is not None:
                self.iou = float(iou)
            if head_offset is not None:
                self.head_offset = float(head_offset)
            if tracker is not None:
                self.tracker = tracker

    def load_tables(self) -> None:
        with self.lock:
            self.tables = self.repo.load()
            self._rebuild_zone_cache()

    def save_tables(self, tables_data: List[Dict[str, Any]]) -> None:
        with self.lock:
            self.tables = self.repo.save(tables_data)
            self._rebuild_zone_cache()

    @staticmethod
    def _assign_nearest_zone(pt: Point, zones: Dict[str, CompiledZone]) -> Optional[str]:
        best_dist: Optional[float] = None
        best_tid: Optional[str] = None
        for tid, (prepared, _, centroid) in zones.items():
            if prepared.contains(pt):
                dist = centroid.distance(pt)
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    best_tid = tid
        return best_tid

    def process_frame(self, frame: np.ndarray) -> Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]]:
        with self.lock:
            tables_copy = list(self.tables)
            seating_zones = dict(self._seating_zones)
            waiter_zones = dict(self._waiter_zones)
            conf_val = self.conf
            iou_val = self.iou
            head_offset_val = self.head_offset
            tracker_val = self.tracker

        h, w = frame.shape[:2]
        if self._last_frame_shape is not None and self._last_frame_shape != (h, w):
            self.normalizer.reset()
            predictor = getattr(self.model, "predictor", None)
            if predictor is not None and hasattr(predictor, "trackers"):
                predictor.trackers = []
        self._last_frame_shape = (h, w)
        self.normalizer.begin_frame()
        name_lower = self.current_model_name.lower()
        is_custom_head = "head" in name_lower

        model_names = getattr(self.model, "names", {}) or {}
        waiter_class_ids = set()
        for class_key, class_name in model_names.items():
            if "waiter" in str(class_name).lower():
                try:
                    waiter_class_ids.add(int(class_key))
                except (TypeError, ValueError):
                    continue
        has_waiter_class = len(waiter_class_ids) > 0

        if has_waiter_class:
            classes_filter: Optional[List[int]] = [0, 1]
        elif not is_custom_head:
            classes_filter = [0]
        else:
            classes_filter = None

        results = None
        if self.model is not None:
            try:
                if self.model_type == "sam":
                    try:
                        results = self.model(frame, prompts=["person"], conf=conf_val, device=self.device, verbose=False)[0]
                    except Exception:
                        results = self.model(frame, device=self.device, verbose=False)[0]
                else:
                    results = self.model.track(
                        frame,
                        persist=True,
                        tracker=tracker_val,
                        classes=classes_filter,
                        conf=conf_val,
                        iou=iou_val,
                        device=self.device,
                        verbose=False,
                    )[0]
            except Exception:
                try:
                    results = self.model.track(frame, persist=True, conf=conf_val, device=self.device, verbose=False)[0]
                except Exception:
                    results = None

        heads: List[Tuple[float, float, int, Tuple[int, int, int, int]]] = []
        extra_visuals: Dict[str, Any] = {"masks": [], "keypoints": [], "kpts_data": None}
        detections: List[Dict[str, Any]] = []

        if results is not None and results.boxes is not None and len(results.boxes) > 0:
            boxes = results.boxes.xyxy.cpu().numpy()
            raw_ids = results.boxes.id.int().cpu().numpy().tolist() if results.boxes.id is not None else list(range(len(boxes)))
            cls_ids = results.boxes.cls.int().cpu().numpy().tolist() if results.boxes.cls is not None else [0] * len(boxes)
            confs = results.boxes.conf.cpu().numpy().tolist() if results.boxes.conf is not None else [0.0] * len(boxes)

            has_kpts = hasattr(results, "keypoints") and results.keypoints is not None and (
                hasattr(results.keypoints, "data") or hasattr(results.keypoints, "xy")
            )
            if has_kpts:
                if hasattr(results.keypoints, "data") and results.keypoints.data is not None:
                    kpts_data = results.keypoints.data.cpu().numpy()
                else:
                    kpts_data = results.keypoints.xy.cpu().numpy()
            else:
                kpts_data = None
            extra_visuals["kpts_data"] = kpts_data

            if hasattr(results, "masks") and results.masks is not None and results.masks.xy is not None:
                extra_visuals["masks"] = [np.int32(poly) for poly in results.masks.xy if len(poly) > 2]

            for i, box in enumerate(boxes):
                x1, y1, x2, y2 = box
                refined_head = False
                person_kpt = kpts_data[i] if (kpts_data is not None and i < len(kpts_data)) else None

                if person_kpt is not None and len(person_kpt) > 0:
                    if person_kpt[0][0] > 0 and person_kpt[0][1] > 0:
                        nx, ny = float(person_kpt[0][0]), float(person_kpt[0][1])
                        if x1 <= nx <= x2 and y1 <= ny <= y2:
                            head_x, head_y = nx, ny
                            refined_head = True
                            extra_visuals["keypoints"].append((int(nx), int(ny)))

                if not refined_head:
                    head_x = float((x1 + x2) / 2.0)
                    head_y = float(y1 + head_offset_val * (y2 - y1))

                clean_id = self.normalizer.get_clean_id(raw_ids[i])
                box_int = (int(x1), int(y1), int(x2), int(y2))
                norm_head = (head_x / w, head_y / h)
                norm_feet = (float((x1 + x2) / 2.0 / w), float(y2 / h))
                heads.append((norm_head[0], norm_head[1], clean_id, box_int))

                cls_id = cls_ids[i]
                is_waiter = cls_id in waiter_class_ids

                detections.append(
                    {
                        "clean_id": clean_id,
                        "raw_id": raw_ids[i],
                        "box": box_int,
                        "norm_box": (float(x1 / w), float(y1 / h), float(x2 / w), float(y2 / h)),
                        "norm_head": norm_head,
                        "norm_feet": norm_feet,
                        "head": (head_x, head_y),
                        "keypoints": person_kpt,
                        "class_id": cls_id,
                        "is_waiter": is_waiter,
                        "conf": float(confs[i]) if i < len(confs) else 0.0,
                        "table_id": None,
                    }
                )

        # Deduplicate overlapping waiter/person boxes
        person_boxes = [d["box"] for d in detections if not d["is_waiter"]]
        if person_boxes:
            for d in detections:
                if d["is_waiter"] and any(_box_iou(d["box"], pb) >= 0.5 for pb in person_boxes):
                    d["is_waiter"] = False

        # Precompiled nearest-centroid assignment for seating zones
        table_track_ids: Dict[str, List[int]] = {table["id"]: [] for table in tables_copy}
        for det in detections:
            hx, hy = det["norm_head"]
            assigned_tid = self._assign_nearest_zone(Point(hx, hy), seating_zones)
            det["table_id"] = assigned_tid
            if assigned_tid is not None:
                table_track_ids.setdefault(assigned_tid, []).append(det["clean_id"])

        # Precompiled nearest-centroid assignment for waiter service zones (feet)
        table_waiter_track_ids: Dict[str, List[int]] = {table["id"]: [] for table in tables_copy}
        for det in detections:
            if not det.get("is_waiter"):
                continue
            fx, fy = det["norm_feet"]
            assigned_wtid = self._assign_nearest_zone(Point(fx, fy), waiter_zones)
            if assigned_wtid is not None:
                table_waiter_track_ids.setdefault(assigned_wtid, []).append(det["clean_id"])

        extra_visuals["detections"] = detections
        extra_visuals["table_waiter_track_ids"] = table_waiter_track_ids
        return table_track_ids, heads, extra_visuals
