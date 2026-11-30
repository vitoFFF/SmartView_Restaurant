from __future__ import annotations

import gc
import threading
import time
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

try:
    from ultralytics.trackers import BOTSORT, BYTETracker
    from ultralytics.utils import IterableSimpleNamespace, YAML
    from ultralytics.utils.checks import check_yaml
except Exception:
    BOTSORT, BYTETracker = None, None
    IterableSimpleNamespace, YAML, check_yaml = None, None, None

from backend.config import MODELS_DIR, TABLES_CONFIG_PATH
from backend.core.gpu_monitor import is_tensorrt_available
from backend.storage.tables_repo import TablesRepository


def _box_iou(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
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
    files = sorted(list(MODELS_DIR.glob("*.pt")) + list(MODELS_DIR.glob("*.engine")), key=lambda p: p.name.lower())
    for f in files:
        fname = f.name
        fname_lower = fname.lower()
        if fname_lower.endswith(".engine"):
            category = "TensorRT Engine"
        elif "waiter" in fname_lower:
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
    '''Maps raw tracker IDs to compact 1..49 IDs per camera with staleness expiry.'''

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


def _build_tracker_instance(tracker_name: str, frame_rate: int = 15) -> Any:
    if BYTETracker is None or IterableSimpleNamespace is None or YAML is None or check_yaml is None:
        return None
    try:
        cfg_path = check_yaml(tracker_name)
        cfg_dict = YAML.load(cfg_path) or {}
    except Exception:
        cfg_dict = {
            "tracker_type": "bytetrack",
            "track_high_thresh": 0.25,
            "track_low_thresh": 0.1,
            "new_track_thresh": 0.25,
            "track_buffer": 30,
            "match_thresh": 0.8,
            "fuse_score": True,
        }
    if str(cfg_dict.get("tracker_type", "")).lower() == "botsort":
        cfg_dict["gmc_method"] = "none"
    args = IterableSimpleNamespace(**cfg_dict)
    tracker_type = str(getattr(args, "tracker_type", "bytetrack")).lower()
    cls = BOTSORT if (tracker_type == "botsort" and BOTSORT is not None) else BYTETracker
    try:
        return cls(args, frame_rate=frame_rate)
    except TypeError:
        return cls(args)


class RestaurantVisionEngine:
    def __init__(
        self,
        model_path: str = "yolo11x.pt",
        config_path: Path | str = TABLES_CONFIG_PATH,
        conf: float = 0.25,
        iou: float = 0.70,
        head_offset: float = 0.20,
        tracker: str = "bytetrack.yaml",
        inference_imgsz: int = 640,
        precision_mode: str = "auto",
        roi_crop_enabled: bool = False,
        load_model_on_init: bool = True,
    ) -> None:
        self.lock = threading.RLock()
        self.device: Any = 0 if torch.cuda.is_available() else "cpu"
        self.device_name: str = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
        if torch.cuda.is_available():
            try:
                torch.backends.cudnn.benchmark = True
            except Exception:
                pass
        print(f"\n[Smart View Vision Engine] Initializing model on Device: {self.device_name} (ID: {self.device})\n")

        self.conf = float(conf)
        self.iou = float(iou)
        self.head_offset = float(head_offset)
        self.tracker = tracker
        self.inference_imgsz = int(inference_imgsz)
        self.precision_mode = str(precision_mode or "auto").lower()
        self.roi_crop_enabled = bool(roi_crop_enabled)

        self.current_model_name = Path(model_path).name
        self.repo = TablesRepository(Path(config_path))
        self.tables: List[Dict[str, Any]] = []

        self._seating_zones: Dict[str, CompiledZone] = {}
        self._waiter_zones: Dict[str, CompiledZone] = {}
        self._seating_zones_by_cam: Dict[str, Dict[str, CompiledZone]] = {}
        self._waiter_zones_by_cam: Dict[str, Dict[str, CompiledZone]] = {}
        self._roi_bounds_by_cam: Dict[str, Tuple[float, float, float, float]] = {}

        self._normalizers: Dict[str, TrackIdNormalizer] = {"default": TrackIdNormalizer()}
        self._trackers: Dict[str, Any] = {}
        self._tracker_names: Dict[str, str] = {}
        self._last_frame_shapes: Dict[str, Tuple[int, int]] = {}

        self.model: Any = None
        self.model_type = "yolo"
        self._fp16_failed = False

        self.load_tables()
        if load_model_on_init:
            self._load_model(model_path)

    @property
    def normalizer(self) -> TrackIdNormalizer:
        return self.get_normalizer("default")

    def get_normalizer(self, camera_id: str = "default") -> TrackIdNormalizer:
        cid = str(camera_id or "default")
        with self.lock:
            if cid not in self._normalizers:
                self._normalizers[cid] = TrackIdNormalizer()
            return self._normalizers[cid]

    def reset_camera(self, camera_id: str = "default") -> None:
        cid = str(camera_id or "default")
        with self.lock:
            if cid in self._normalizers:
                self._normalizers[cid].reset()
            self._trackers.pop(cid, None)
            self._tracker_names.pop(cid, None)
            self._last_frame_shapes.pop(cid, None)

    def reset_all_trackers(self) -> None:
        with self.lock:
            for norm in self._normalizers.values():
                norm.reset()
            self._trackers.clear()
            self._tracker_names.clear()
            self._last_frame_shapes.clear()

    def _get_or_create_tracker(self, camera_id: str, tracker_name: str) -> Any:
        cid = str(camera_id or "default")
        with self.lock:
            if cid not in self._trackers or self._tracker_names.get(cid) != tracker_name:
                self._trackers[cid] = _build_tracker_instance(tracker_name)
                self._tracker_names[cid] = tracker_name
            return self._trackers[cid]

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
        seating_by_cam: Dict[str, Dict[str, CompiledZone]] = {}
        waiter_by_cam: Dict[str, Dict[str, CompiledZone]] = {}
        roi_acc: Dict[str, List[float]] = {}

        for table in self.tables:
            tid = table["id"]
            cid = str(table.get("camera_id") or "default")
            s_pts = table.get("detection_polygon") or table.get("polygon") or []
            s_compiled = self._compile_polygon(s_pts)
            if s_compiled is not None:
                seating[tid] = s_compiled
                seating_by_cam.setdefault(cid, {})[tid] = s_compiled

            w_pts = table.get("waiter_polygon") or table.get("detection_polygon") or table.get("polygon") or []
            w_compiled = self._compile_polygon(w_pts)
            if w_compiled is not None:
                waiter[tid] = w_compiled
                waiter_by_cam.setdefault(cid, {})[tid] = w_compiled
                minx, miny, maxx, maxy = w_compiled[1].bounds
                b = roi_acc.get(cid)
                if b is None:
                    roi_acc[cid] = [minx, miny, maxx, maxy]
                else:
                    b[0] = min(b[0], minx)
                    b[1] = min(b[1], miny)
                    b[2] = max(b[2], maxx)
                    b[3] = max(b[3], maxy)

        roi_bounds: Dict[str, Tuple[float, float, float, float]] = {}
        for cid, (x0, y0, x1, y1) in roi_acc.items():
            pad_x = max(0.06, (x1 - x0) * 0.10)
            pad_y = max(0.06, (y1 - y0) * 0.12)
            nx0 = max(0.0, x0 - pad_x)
            ny0 = max(0.0, y0 - pad_y)
            nx1 = min(1.0, x1 + pad_x)
            ny1 = min(1.0, y1 + pad_y)
            area = (nx1 - nx0) * (ny1 - ny0)
            if area < 0.85 and (nx1 - nx0) > 0.20 and (ny1 - ny0) > 0.20:
                roi_bounds[cid] = (nx0, ny0, nx1, ny1)

        self._seating_zones = seating
        self._waiter_zones = waiter
        self._seating_zones_by_cam = seating_by_cam
        self._waiter_zones_by_cam = waiter_by_cam
        self._roi_bounds_by_cam = roi_bounds

    def get_camera_roi_norm(self, camera_id: str) -> Optional[Tuple[float, float, float, float]]:
        with self.lock:
            return self._roi_bounds_by_cam.get(str(camera_id or "default"))

    def _resolve_use_half(self) -> bool:
        if self.device == "cpu" or not torch.cuda.is_available():
            return False
        if self._fp16_failed:
            return False
        if self.precision_mode == "fp32":
            return False
        if self.precision_mode == "fp16":
            return True
        # "auto": enable FP16 on CUDA for 50% activation VRAM savings across 7 channels
        return self.model_type == "yolo"

    def effective_precision_label(self) -> str:
        if self.current_model_name.lower().endswith(".engine"):
            return "TensorRT"
        if self.device == "cpu" or not torch.cuda.is_available():
            return "CPU FP32"
        return "FP16" if self._resolve_use_half() else "FP32"

    def _load_model(self, model_name: str) -> None:
        resolved_path = resolve_model_path(model_name)
        resolved_str = str(resolved_path)
        self.current_model_name = resolved_path.name
        self._fp16_failed = False
        name_lower = self.current_model_name.lower()
        print(f"[Smart View] Loading model architecture from {resolved_str}...")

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
            self.model = YOLO(resolved_str, task="detect")
            self.model_type = "yolo"

    def set_model(self, model_name: str) -> bool:
        with self.lock:
            fname = Path(model_name).name
            if fname == self.current_model_name and self.model is not None:
                return True

            prev_model_name = self.current_model_name
            print(f"🔄 [Smart View] Switching model from {prev_model_name} to {fname}...")

            if self.model is not None:
                try:
                    del self.model
                    self.model = None
                except Exception:
                    pass

            self.reset_all_trackers()
            gc.collect()
            if torch.cuda.is_available():
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass

            try:
                self._load_model(model_name)
                print(f"✓ [Smart View] Model {self.current_model_name} loaded successfully.")
                return True
            except Exception as e:
                print(f"❌ [Smart View] Failed to load {model_name}: {e}")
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
        inference_imgsz: Optional[int] = None,
        precision_mode: Optional[str] = None,
        roi_crop_enabled: Optional[bool] = None,
    ) -> None:
        with self.lock:
            if conf is not None:
                self.conf = float(conf)
            if iou is not None:
                self.iou = float(iou)
            if head_offset is not None:
                self.head_offset = float(head_offset)
            if tracker is not None and tracker != self.tracker:
                self.tracker = tracker
                self._trackers.clear()
                self._tracker_names.clear()
            if inference_imgsz is not None:
                self.inference_imgsz = int(max(320, min(1280, int(inference_imgsz))))
            if precision_mode is not None:
                p = str(precision_mode).lower()
                if p in ("auto", "fp16", "fp32"):
                    self.precision_mode = p
                    self._fp16_failed = False
            if roi_crop_enabled is not None:
                self.roi_crop_enabled = bool(roi_crop_enabled)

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

    def _get_classes_filter(self) -> Tuple[Optional[List[int]], set]:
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
            return [0, 1], waiter_class_ids
        if not is_custom_head:
            return [0], waiter_class_ids
        return None, waiter_class_ids

    def _prepare_roi_input(self, frame: np.ndarray, camera_id: str, use_roi: bool) -> Tuple[np.ndarray, int, int]:
        if not use_roi:
            return frame, 0, 0
        bounds = self._roi_bounds_by_cam.get(camera_id)
        if not bounds:
            return frame, 0, 0
        h, w = frame.shape[:2]
        x0 = max(0, min(w - 32, int(bounds[0] * w)))
        y0 = max(0, min(h - 32, int(bounds[1] * h)))
        x1 = max(x0 + 32, min(w, int(bounds[2] * w)))
        y1 = max(y0 + 32, min(h, int(bounds[3] * h)))
        return frame[y0:y1, x0:x1], x0, y0

    def _postprocess_single_result(
        self,
        cid: str,
        full_frame: np.ndarray,
        results: Any,
        offset_x: int,
        offset_y: int,
        tables_copy: List[Dict[str, Any]],
        seating_zones: Dict[str, CompiledZone],
        waiter_zones: Dict[str, CompiledZone],
        waiter_class_ids: set,
        head_offset_val: float,
        tracker_val: str,
    ) -> Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]]:
        h, w = full_frame.shape[:2]
        prev_shape = self._last_frame_shapes.get(cid)
        if prev_shape is not None and prev_shape != (h, w):
            self.reset_camera(cid)
        self._last_frame_shapes[cid] = (h, w)

        normalizer = self.get_normalizer(cid)
        normalizer.begin_frame()

        heads: List[Tuple[float, float, int, Tuple[int, int, int, int]]] = []
        extra_visuals: Dict[str, Any] = {"masks": [], "keypoints": [], "kpts_data": None}
        detections: List[Dict[str, Any]] = []

        if results is not None and results.boxes is not None:
            tracks = None
            tracker_inst = self._get_or_create_tracker(cid, tracker_val) if self.model_type != "sam" else None

            det_boxes = None
            try:
                det_boxes = results.boxes.cpu().numpy()
                if (offset_x != 0 or offset_y != 0) and len(det_boxes) > 0:
                    data = det_boxes.data.copy()
                    data[:, 0] += offset_x
                    data[:, 1] += offset_y
                    data[:, 2] += offset_x
                    data[:, 3] += offset_y
                    det_boxes = type(det_boxes)(data, (h, w))
            except Exception:
                det_boxes = None

            if tracker_inst is not None and det_boxes is not None:
                try:
                    tracks = tracker_inst.update(det_boxes, full_frame)
                except Exception:
                    tracks = None

            if tracks is not None and len(tracks) > 0:
                boxes = tracks[:, :4]
                raw_ids = tracks[:, 4].astype(int).tolist()
                confs = tracks[:, 5].tolist()
                cls_ids = tracks[:, 6].astype(int).tolist()
                orig_indices = tracks[:, -1].astype(int).tolist()
            elif det_boxes is not None and len(det_boxes) > 0 and tracker_inst is None:
                boxes = det_boxes.xyxy
                raw_ids = det_boxes.id.astype(int).tolist() if det_boxes.id is not None else list(range(len(boxes)))
                cls_ids = det_boxes.cls.astype(int).tolist() if det_boxes.cls is not None else [0] * len(boxes)
                confs = det_boxes.conf.tolist() if det_boxes.conf is not None else [0.0] * len(boxes)
                orig_indices = list(range(len(boxes)))
            elif len(results.boxes) > 0 and tracks is None:
                boxes = results.boxes.xyxy.cpu().numpy().copy()
                if offset_x != 0 or offset_y != 0:
                    boxes[:, [0, 2]] += offset_x
                    boxes[:, [1, 3]] += offset_y
                raw_ids = list(range(len(boxes)))
                cls_ids = results.boxes.cls.int().cpu().numpy().tolist() if results.boxes.cls is not None else [0] * len(boxes)
                confs = results.boxes.conf.cpu().numpy().tolist() if results.boxes.conf is not None else [0.0] * len(boxes)
                orig_indices = list(range(len(boxes)))
            else:
                boxes = np.empty((0, 4))
                raw_ids, cls_ids, confs, orig_indices = [], [], [], []

            has_kpts = hasattr(results, "keypoints") and results.keypoints is not None and (
                hasattr(results.keypoints, "data") or hasattr(results.keypoints, "xy")
            )
            if has_kpts:
                if hasattr(results.keypoints, "data") and results.keypoints.data is not None:
                    kpts_data = results.keypoints.data.cpu().numpy().copy()
                else:
                    kpts_data = results.keypoints.xy.cpu().numpy().copy()
                if kpts_data is not None and len(kpts_data) > 0 and (offset_x != 0 or offset_y != 0):
                    mask_nz = (kpts_data[..., 0] > 0) | (kpts_data[..., 1] > 0)
                    kpts_data[..., 0] = np.where(mask_nz, kpts_data[..., 0] + offset_x, kpts_data[..., 0])
                    kpts_data[..., 1] = np.where(mask_nz, kpts_data[..., 1] + offset_y, kpts_data[..., 1])
            else:
                kpts_data = None
            extra_visuals["kpts_data"] = kpts_data

            if hasattr(results, "masks") and results.masks is not None and results.masks.xy is not None:
                raw_masks = results.masks.xy
                shifted_masks = []
                for oi in orig_indices:
                    if oi < len(raw_masks) and len(raw_masks[oi]) > 2:
                        poly_arr = np.int32(raw_masks[oi]).copy()
                        if offset_x != 0 or offset_y != 0:
                            poly_arr[:, 0] += offset_x
                            poly_arr[:, 1] += offset_y
                        shifted_masks.append(poly_arr)
                extra_visuals["masks"] = shifted_masks

            for i, box in enumerate(boxes):
                x1, y1, x2, y2 = box
                oi = orig_indices[i] if i < len(orig_indices) else i
                refined_head = False
                person_kpt = kpts_data[oi] if (kpts_data is not None and oi < len(kpts_data)) else None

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

                clean_id = normalizer.get_clean_id(raw_ids[i])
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

        person_boxes = [d["box"] for d in detections if not d["is_waiter"]]
        if person_boxes:
            for d in detections:
                if d["is_waiter"] and any(_box_iou(d["box"], pb) >= 0.5 for pb in person_boxes):
                    d["is_waiter"] = False

        table_track_ids: Dict[str, List[int]] = {table["id"]: [] for table in tables_copy}
        for det in detections:
            hx, hy = det["norm_head"]
            assigned_tid = self._assign_nearest_zone(Point(hx, hy), seating_zones)
            det["table_id"] = assigned_tid
            if assigned_tid is not None:
                table_track_ids.setdefault(assigned_tid, []).append(det["clean_id"])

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

    def _run_predict_batch(
        self,
        inputs: List[np.ndarray],
        classes_filter: Optional[List[int]],
        conf_val: float,
        iou_val: float,
        imgsz_val: int,
        use_half: bool,
    ) -> List[Any]:
        if self.model is None or not inputs:
            return [None] * len(inputs)

        if self.model_type == "sam":
            out = []
            for img in inputs:
                try:
                    out.append(self.model(img, prompts=["person"], conf=conf_val, device=self.device, verbose=False)[0])
                except Exception:
                    try:
                        out.append(self.model(img, device=self.device, verbose=False)[0])
                    except Exception:
                        out.append(None)
            return out

        is_engine = self.current_model_name.lower().endswith(".engine")
        try:
            if len(inputs) == 1:
                res = self.model.predict(
                    inputs[0],
                    imgsz=imgsz_val,
                    quantize=16 if use_half else None,
                    classes=classes_filter,
                    conf=conf_val,
                    iou=iou_val,
                    device=self.device,
                    verbose=False,
                )
            else:
                res = self.model.predict(
                    inputs,
                    imgsz=imgsz_val,
                    quantize=16 if use_half else None,
                    rect=False,
                    classes=classes_filter,
                    conf=conf_val,
                    iou=iou_val,
                    device=self.device,
                    verbose=False,
                )
            return list(res)
        except Exception:
            if use_half and not is_engine:
                self._fp16_failed = True
                try:
                    res = self.model.predict(
                        inputs[0] if len(inputs) == 1 else inputs,
                        imgsz=imgsz_val,
                        quantize=None,
                        rect=False,
                        classes=classes_filter,
                        conf=conf_val,
                        iou=iou_val,
                        device=self.device,
                        verbose=False,
                    )
                    return list(res)
                except Exception:
                    pass
            # Fallback to single-item inference (e.g. static-batch TensorRT engine)
            out = []
            for img in inputs:
                try:
                    out.append(
                        self.model.predict(
                            img,
                            imgsz=imgsz_val,
                            quantize=16 if (use_half and not self._fp16_failed) else None,
                            classes=classes_filter,
                            conf=conf_val,
                            iou=iou_val,
                            device=self.device,
                            verbose=False,
                        )[0]
                    )
                except Exception:
                    out.append(None)
            return out

    def process_frame(self, frame: np.ndarray, camera_id: str = "default") -> Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]]:
        res = self.process_batch([(camera_id, frame)])
        return res[str(camera_id or "default")]

    def process_batch(
        self,
        items: List[Tuple[str, np.ndarray]],
    ) -> Dict[str, Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]]]:
        if not items:
            return {}

        with self.lock:
            conf_val = self.conf
            iou_val = self.iou
            head_offset_val = self.head_offset
            tracker_val = self.tracker
            imgsz_val = self.inference_imgsz
            use_roi = self.roi_crop_enabled
            use_half = self._resolve_use_half()
            classes_filter, waiter_class_ids = self._get_classes_filter()

            per_cam_cfg: List[Tuple[str, np.ndarray, np.ndarray, int, int, List[Dict[str, Any]], Dict[str, CompiledZone], Dict[str, CompiledZone]]] = []
            for raw_cid, full_frame in items:
                cid = str(raw_cid or "default")
                inp, ox, oy = self._prepare_roi_input(full_frame, cid, use_roi)
                tables_copy = [t for t in self.tables if str(t.get("camera_id") or "default") == cid]
                seating_zones = dict(self._seating_zones_by_cam.get(cid) or {})
                waiter_zones = dict(self._waiter_zones_by_cam.get(cid) or {})
                per_cam_cfg.append((cid, full_frame, inp, ox, oy, tables_copy, seating_zones, waiter_zones))

            batch_inputs = [cfg[2] for cfg in per_cam_cfg]
            results_list = self._run_predict_batch(
                batch_inputs,
                classes_filter=classes_filter,
                conf_val=conf_val,
                iou_val=iou_val,
                imgsz_val=imgsz_val,
                use_half=use_half,
            )

            outputs: Dict[str, Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]]] = {}
            for idx, cfg in enumerate(per_cam_cfg):
                cid, full_frame, _inp, ox, oy, tables_copy, seating_zones, waiter_zones = cfg
                res_obj = results_list[idx] if idx < len(results_list) else None
                outputs[cid] = self._postprocess_single_result(
                    cid=cid,
                    full_frame=full_frame,
                    results=res_obj,
                    offset_x=ox,
                    offset_y=oy,
                    tables_copy=tables_copy,
                    seating_zones=seating_zones,
                    waiter_zones=waiter_zones,
                    waiter_class_ids=waiter_class_ids,
                    head_offset_val=head_offset_val,
                    tracker_val=tracker_val,
                )
            return outputs

    def benchmark_precision(self, batch_size: int = 4) -> Dict[str, Any]:
        with self.lock:
            if self.model is None or self.device == "cpu" or not torch.cuda.is_available():
                return {"supported": False, "message": "CUDA GPU not active"}
            imgsz = self.inference_imgsz
            dummy = [np.zeros((imgsz, imgsz, 3), dtype=np.uint8) for _ in range(max(1, min(7, int(batch_size))))]
            results: Dict[str, Any] = {"supported": True, "batch_size": len(dummy), "imgsz": imgsz}

            for label, use_half in (("fp16", True), ("fp32", False)):
                try:
                    for _ in range(2):
                        self.model.predict(dummy, imgsz=imgsz, quantize=16 if use_half else None, rect=False, device=self.device, verbose=False)
                    torch.cuda.synchronize()
                    t0 = time.perf_counter()
                    iters = 4
                    for _ in range(iters):
                        self.model.predict(dummy, imgsz=imgsz, quantize=16 if use_half else None, rect=False, device=self.device, verbose=False)
                    torch.cuda.synchronize()
                    dt_ms = ((time.perf_counter() - t0) / iters) * 1000.0
                    results[f"{label}_ms"] = round(dt_ms, 1)
                except Exception as exc:
                    results[f"{label}_ms"] = None
                    results[f"{label}_error"] = str(exc)

            fp16_ms = results.get("fp16_ms")
            fp32_ms = results.get("fp32_ms")
            if fp16_ms is not None and fp32_ms is not None:
                results["recommended"] = "fp16" if fp16_ms <= fp32_ms * 1.05 else "fp32"
            elif fp16_ms is not None:
                results["recommended"] = "fp16"
            else:
                results["recommended"] = "fp32"
            return results

    def export_tensorrt_engine(self) -> Dict[str, Any]:
        if not is_tensorrt_available():
            return {
                "status": "missing_dependency",
                "message": "TensorRT Python package is not installed in .venv. Optional: PyTorch FP16/FP32 already runs smoothly.",
            }
        with self.lock:
            if self.model is None or self.device == "cpu":
                return {"status": "error", "message": "CUDA model not loaded"}
            if self.current_model_name.lower().endswith(".engine"):
                return {"status": "ok", "engine_name": self.current_model_name, "message": "Already using TensorRT engine"}
            try:
                use_half = self.precision_mode != "fp32"
                exported_path = self.model.export(
                    format="engine",
                    imgsz=self.inference_imgsz,
                    quantize=16 if use_half else 32,
                    dynamic=True,
                    device=self.device,
                )
                return {
                    "status": "ok",
                    "engine_name": Path(str(exported_path)).name,
                    "path": str(exported_path),
                    "message": f"Exported {Path(str(exported_path)).name}",
                }
            except Exception as exc:
                return {"status": "error", "message": str(exc)}
