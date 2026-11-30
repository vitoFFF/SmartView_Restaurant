from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
MODELS_DIR = ROOT_DIR / "models"
VIDEOS_DIR = ROOT_DIR / "videos"
HISTORY_DIR = ROOT_DIR / "history"
DB_PATH = HISTORY_DIR / "saloon.db"
LEGACY_HISTORY_PATH = HISTORY_DIR / "dining_history.json"
SETTINGS_PATH = BACKEND_DIR / "settings.json"
TABLES_CONFIG_PATH = BACKEND_DIR / "tables_config.json"
CAMERAS_CONFIG_PATH = BACKEND_DIR / "cameras.json"
HUD_FONT_PATH = BACKEND_DIR / "fonts" / "NotoSansGeorgian-Regular.ttf"

VenuePresetName = Literal["fine_dining", "bistro", "high_turnover"]
OperationMode = Literal["single", "multi"]
PerformancePresetName = Literal["eco", "balanced", "rush", "custom"]
PrecisionMode = Literal["auto", "fp16", "fp32"]

VENUE_PRESETS: Dict[str, Dict[str, float]] = {
    "fine_dining": {
        "debounce_seated_sec": 12.0,
        "debounce_empty_sec": 10.0,
        "min_dining_sec": 45.0,
        "min_waiter_dwell": 0.6,
        "standing_aspect_ratio": 1.65,
        "kitchen_absence_sec": 20.0,
    },
    "bistro": {
        "debounce_seated_sec": 10.0,
        "debounce_empty_sec": 6.0,
        "min_dining_sec": 30.0,
        "min_waiter_dwell": 0.4,
        "standing_aspect_ratio": 1.65,
        "kitchen_absence_sec": 15.0,
    },
    "high_turnover": {
        "debounce_seated_sec": 6.0,
        "debounce_empty_sec": 4.0,
        "min_dining_sec": 15.0,
        "min_waiter_dwell": 0.3,
        "standing_aspect_ratio": 1.60,
        "kitchen_absence_sec": 10.0,
    },
}

PERFORMANCE_PRESETS: Dict[str, Dict[str, Any]] = {
    "eco": {
        "target_ai_fps": 5.0,
        "focus_boost_enabled": True,
        "focus_fps": 9.0,
        "eco_idle_enabled": True,
        "idle_fps": 2.0,
        "motion_gate_enabled": True,
        "motion_threshold": 3.5,
        "roi_crop_enabled": False,
        "inference_imgsz": 512,
        "max_batch_size": 4,
        "precision_mode": "auto",
        "max_decode_width": 960,
        "jpeg_quality": 74,
        "matrix_fps": 1.0,
    },
    "balanced": {
        "target_ai_fps": 7.0,
        "focus_boost_enabled": True,
        "focus_fps": 11.0,
        "eco_idle_enabled": True,
        "idle_fps": 2.5,
        "motion_gate_enabled": False,
        "motion_threshold": 3.0,
        "roi_crop_enabled": False,
        "inference_imgsz": 640,
        "max_batch_size": 7,
        "precision_mode": "auto",
        "max_decode_width": 1280,
        "jpeg_quality": 80,
        "matrix_fps": 1.5,
    },
    "rush": {
        "target_ai_fps": 10.0,
        "focus_boost_enabled": True,
        "focus_fps": 14.0,
        "eco_idle_enabled": False,
        "idle_fps": 4.0,
        "motion_gate_enabled": False,
        "motion_threshold": 2.5,
        "roi_crop_enabled": True,
        "inference_imgsz": 640,
        "max_batch_size": 7,
        "precision_mode": "auto",
        "max_decode_width": 1280,
        "jpeg_quality": 84,
        "matrix_fps": 2.0,
    },
}

GPU_TUNABLE_KEYS = set(PERFORMANCE_PRESETS["balanced"].keys())
LEGACY_DEAD_KEYS = {"max_waiter_visit", "late_guest_threshold", "waiter_dwell_sec"}


class AdvancedVisionSettings(BaseModel):
    waiter_detection_mode: str = "ai_model"
    conf: float = 0.25
    iou: float = 0.50
    head_offset: float = 0.20
    tracker: str = "bytetrack.yaml"
    show_trails: bool = False
    trail_length_sec: float = 4.0
    trail_thickness: float = 3.0
    gesture_hold_sec: float = 2.2
    gesture_detection_mode: str = "auto"
    min_standing_ratio: float = 0.80
    debounce_seated_sec: Optional[float] = None
    debounce_empty_sec: Optional[float] = None
    min_dining_sec: Optional[float] = None
    min_waiter_dwell: Optional[float] = None
    standing_aspect_ratio: Optional[float] = None
    kitchen_absence_sec: Optional[float] = None


class AppSettings(BaseModel):
    operation_mode: OperationMode = "single"
    active_camera_id: str = "default"
    performance_preset: PerformancePresetName = "balanced"
    target_ai_fps: float = 7.0
    focus_boost_enabled: bool = True
    focus_fps: float = 11.0
    eco_idle_enabled: bool = True
    idle_fps: float = 2.5
    motion_gate_enabled: bool = False
    motion_threshold: float = 3.0
    roi_crop_enabled: bool = False
    inference_imgsz: int = 640
    max_batch_size: int = 7
    precision_mode: PrecisionMode = "auto"
    max_decode_width: int = 1280
    jpeg_quality: int = 80
    matrix_fps: float = 1.5

    venue_preset: VenuePresetName = "bistro"
    alert_threshold_sec: float = 90.0
    gesture_enabled: bool = False
    privacy_blur: bool = False
    n8n_webhook_url: str = "http://localhost:5678/webhook/saloon-alert"
    android_camera_url: str = "https://192.168.100.45:4444"
    advanced: AdvancedVisionSettings = Field(default_factory=AdvancedVisionSettings)


class SettingsManager:
    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._model = self._load()

    def _load(self) -> AppSettings:
        with self.lock:
            if self.path.exists():
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, dict):
                        migrated = self._migrate_raw(raw)
                        model = AppSettings.model_validate(migrated)
                        self._save_raw(model.model_dump())
                        return model
                except Exception as e:
                    print(f"⚠️ Error reading {self.path}, reverting to defaults: {e}")

            model = AppSettings()
            self._save_raw(model.model_dump())
            return model

    @staticmethod
    def _migrate_raw(raw: Dict[str, Any]) -> Dict[str, Any]:
        data = {k: v for k, v in raw.items() if k not in LEGACY_DEAD_KEYS}
        adv = dict(data.get("advanced") or {})

        adv_keys = set(AdvancedVisionSettings.model_fields.keys())
        for k in list(data.keys()):
            if k in adv_keys and k not in ("gesture_enabled",):
                adv.setdefault(k, data.pop(k))

        if "gesture_enabled" not in data:
            g_mode = str(adv.get("gesture_detection_mode", "disabled")).lower()
            data["gesture_enabled"] = g_mode != "disabled"
            if g_mode == "disabled":
                adv["gesture_detection_mode"] = "auto"

        if data.get("venue_preset", "bistro") not in VENUE_PRESETS:
            data["venue_preset"] = "bistro"

        if data.get("operation_mode") not in ("single", "multi"):
            data["operation_mode"] = "single"

        if data.get("performance_preset") not in ("eco", "balanced", "rush", "custom"):
            data["performance_preset"] = "balanced"

        if data.get("precision_mode") not in ("auto", "fp16", "fp32"):
            data["precision_mode"] = "auto"

        if not data.get("active_camera_id"):
            data["active_camera_id"] = "default"

        data["advanced"] = adv
        return data

    def _save_raw(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def get_all(self) -> Dict[str, Any]:
        with self.lock:
            d = self._model.model_dump()
            preset_name = d["venue_preset"]
            preset_vals = VENUE_PRESETS[preset_name]
            adv = d["advanced"]

            effective: Dict[str, Any] = {
                "operation_mode": d["operation_mode"],
                "active_camera_id": d["active_camera_id"],
                "performance_preset": d["performance_preset"],
                "target_ai_fps": d["target_ai_fps"],
                "focus_boost_enabled": d["focus_boost_enabled"],
                "focus_fps": d["focus_fps"],
                "eco_idle_enabled": d["eco_idle_enabled"],
                "idle_fps": d["idle_fps"],
                "motion_gate_enabled": d["motion_gate_enabled"],
                "motion_threshold": d["motion_threshold"],
                "roi_crop_enabled": d["roi_crop_enabled"],
                "inference_imgsz": d["inference_imgsz"],
                "max_batch_size": d["max_batch_size"],
                "precision_mode": d["precision_mode"],
                "max_decode_width": d["max_decode_width"],
                "jpeg_quality": d["jpeg_quality"],
                "matrix_fps": d["matrix_fps"],
                "venue_preset": preset_name,
                "alert_threshold_sec": d["alert_threshold_sec"],
                "gesture_enabled": d["gesture_enabled"],
                "privacy_blur": d["privacy_blur"],
                "n8n_webhook_url": d["n8n_webhook_url"],
                "android_camera_url": d["android_camera_url"],
                "debounce_seated_sec": adv["debounce_seated_sec"] if adv.get("debounce_seated_sec") is not None else preset_vals["debounce_seated_sec"],
                "debounce_empty_sec": adv["debounce_empty_sec"] if adv.get("debounce_empty_sec") is not None else preset_vals["debounce_empty_sec"],
                "min_dining_sec": adv["min_dining_sec"] if adv.get("min_dining_sec") is not None else preset_vals["min_dining_sec"],
                "min_waiter_dwell": adv["min_waiter_dwell"] if adv.get("min_waiter_dwell") is not None else preset_vals["min_waiter_dwell"],
                "standing_aspect_ratio": adv["standing_aspect_ratio"] if adv.get("standing_aspect_ratio") is not None else preset_vals["standing_aspect_ratio"],
                "kitchen_absence_sec": adv["kitchen_absence_sec"] if adv.get("kitchen_absence_sec") is not None else preset_vals["kitchen_absence_sec"],
                "waiter_detection_mode": adv["waiter_detection_mode"],
                "conf": adv["conf"],
                "iou": adv["iou"],
                "head_offset": adv["head_offset"],
                "tracker": adv["tracker"],
                "show_trails": adv["show_trails"],
                "trail_length_sec": adv["trail_length_sec"],
                "trail_thickness": adv["trail_thickness"],
                "gesture_hold_sec": adv["gesture_hold_sec"],
                "gesture_detection_mode": adv["gesture_detection_mode"] if d["gesture_enabled"] else "disabled",
                "min_standing_ratio": adv["min_standing_ratio"],
                "advanced": adv,
                "presets": VENUE_PRESETS,
                "gpu_presets": PERFORMANCE_PRESETS,
            }
            return effective

    def get(self, key: str, default: Any = None) -> Any:
        return self.get_all().get(key, default)

    def update(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            current = self._model.model_dump()
            adv = dict(current["advanced"])

            perf_preset = updates.get("performance_preset")
            if perf_preset in ("eco", "balanced", "rush"):
                current["performance_preset"] = perf_preset
                for pk, pv in PERFORMANCE_PRESETS[perf_preset].items():
                    if pk not in updates or updates[pk] is None:
                        current[pk] = pv

            explicit_gpu_tweak = False
            for k, v in updates.items():
                if v is None or k in LEGACY_DEAD_KEYS:
                    continue
                if k == "advanced" and isinstance(v, dict):
                    for ak, av in v.items():
                        if av is not None and ak in adv:
                            adv[ak] = av
                elif k == "performance_preset":
                    if v in ("eco", "balanced", "rush", "custom"):
                        current[k] = v
                elif k in GPU_TUNABLE_KEYS:
                    if k == "precision_mode" and v not in ("auto", "fp16", "fp32"):
                        continue
                    current[k] = v
                    if perf_preset not in ("eco", "balanced", "rush"):
                        explicit_gpu_tweak = True
                elif k in (
                    "operation_mode",
                    "active_camera_id",
                    "venue_preset",
                    "alert_threshold_sec",
                    "gesture_enabled",
                    "privacy_blur",
                    "n8n_webhook_url",
                    "android_camera_url",
                ):
                    if k == "venue_preset":
                        if v not in VENUE_PRESETS:
                            continue
                        for pk in ("debounce_seated_sec", "debounce_empty_sec", "min_dining_sec", "min_waiter_dwell", "standing_aspect_ratio", "kitchen_absence_sec"):
                            if pk not in updates and pk not in (updates.get("advanced") or {}):
                                adv[pk] = None
                    elif k == "operation_mode" and v not in ("single", "multi"):
                        continue
                    current[k] = v
                elif k == "gesture_detection_mode":
                    mode_str = str(v).lower()
                    if mode_str == "disabled":
                        current["gesture_enabled"] = False
                    else:
                        current["gesture_enabled"] = True
                        adv["gesture_detection_mode"] = mode_str
                elif k in adv:
                    adv[k] = v

            if explicit_gpu_tweak:
                active_p = current.get("performance_preset")
                if active_p in PERFORMANCE_PRESETS:
                    ref = PERFORMANCE_PRESETS[active_p]
                    if any(current.get(rk) != rv for rk, rv in ref.items()):
                        current["performance_preset"] = "custom"

            current["advanced"] = adv
            self._model = AppSettings.model_validate(current)
            self._save_raw(self._model.model_dump())
            return self.get_all()


settings_manager = SettingsManager()
