from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container
from backend.config import OperationMode, PerformancePresetName, PrecisionMode, VenuePresetName, settings_manager
from backend.storage.cameras_repo import cameras_repo

router = APIRouter(tags=["settings"])


class TestWebhookRequest(BaseModel):
    webhook_url: Optional[str] = None


class SettingsUpdateModel(BaseModel):
    operation_mode: Optional[OperationMode] = None
    active_camera_id: Optional[str] = None
    performance_preset: Optional[PerformancePresetName] = None
    target_ai_fps: Optional[float] = None
    focus_boost_enabled: Optional[bool] = None
    focus_fps: Optional[float] = None
    eco_idle_enabled: Optional[bool] = None
    idle_fps: Optional[float] = None
    motion_gate_enabled: Optional[bool] = None
    motion_threshold: Optional[float] = None
    roi_crop_enabled: Optional[bool] = None
    inference_imgsz: Optional[int] = None
    max_batch_size: Optional[int] = None
    precision_mode: Optional[PrecisionMode] = None
    max_decode_width: Optional[int] = None
    jpeg_quality: Optional[int] = None
    matrix_fps: Optional[float] = None

    venue_preset: Optional[VenuePresetName] = None
    alert_threshold_sec: Optional[float] = None
    gesture_enabled: Optional[bool] = None
    privacy_blur: Optional[bool] = None
    n8n_webhook_url: Optional[str] = None
    advanced: Optional[Dict[str, Any]] = None

    waiter_detection_mode: Optional[str] = None
    kitchen_absence_sec: Optional[float] = None
    min_standing_ratio: Optional[float] = None
    standing_aspect_ratio: Optional[float] = None
    debounce_seated_sec: Optional[float] = None
    debounce_empty_sec: Optional[float] = None
    min_dining_sec: Optional[float] = None
    min_waiter_dwell: Optional[float] = None
    conf: Optional[float] = None
    iou: Optional[float] = None
    head_offset: Optional[float] = None
    tracker: Optional[str] = None
    gesture_hold_sec: Optional[float] = None
    gesture_detection_mode: Optional[str] = None
    show_trails: Optional[bool] = None
    trail_length_sec: Optional[float] = None
    trail_thickness: Optional[float] = None


@router.get("/api/settings")
def get_settings(c: AppContainer = Depends(get_container)):
    s = settings_manager.get_all()
    s["active_model"] = c.vision.current_model_name
    s["effective_precision"] = c.vision.effective_precision_label()
    return s


@router.post("/api/settings")
def save_settings(settings: SettingsUpdateModel, c: AppContainer = Depends(get_container)):
    updates = settings.model_dump(exclude_unset=True)
    saved = settings_manager.update(updates)

    c.state_manager.update_settings(
        waiter_detection_mode=saved.get("waiter_detection_mode"),
        debounce_seated=saved.get("debounce_seated_sec"),
        debounce_empty=saved.get("debounce_empty_sec"),
        alert_threshold=saved.get("alert_threshold_sec"),
        min_waiter_dwell=saved.get("min_waiter_dwell"),
        kitchen_absence_sec=saved.get("kitchen_absence_sec"),
        min_standing_ratio=saved.get("min_standing_ratio"),
        standing_aspect_ratio=saved.get("standing_aspect_ratio"),
        min_dining_sec=saved.get("min_dining_sec"),
    )
    c.vision.update_settings(
        conf=saved.get("conf"),
        iou=saved.get("iou"),
        head_offset=saved.get("head_offset"),
        tracker=saved.get("tracker"),
        inference_imgsz=saved.get("inference_imgsz"),
        precision_mode=saved.get("precision_mode"),
        roi_crop_enabled=saved.get("roi_crop_enabled"),
    )
    c.gesture_engine.update_settings(
        gesture_hold_sec=saved.get("gesture_hold_sec"),
        gesture_detection_mode=saved.get("gesture_detection_mode"),
    )
    if saved.get("n8n_webhook_url"):
        c.n8n_listener.update_webhook_url(saved["n8n_webhook_url"])

    if saved.get("max_decode_width") is not None:
        c.camera.set_max_width(int(saved["max_decode_width"]))

    if any(k in updates for k in ("operation_mode", "active_camera_id")):
        repo = c.cameras_repo or cameras_repo
        cams = repo.load()
        if cams:
            c.camera.sync_cameras(
                cams,
                operation_mode=saved.get("operation_mode", "single"),
                active_camera_id=saved.get("active_camera_id", "default"),
            )

    c.worker.configure_mode(
        operation_mode=saved.get("operation_mode", "single"),
        active_camera_id=c.camera.active_name,
        target_ai_fps=saved.get("target_ai_fps", 7.0),
        focus_boost_enabled=saved.get("focus_boost_enabled", True),
        focus_fps=saved.get("focus_fps", 11.0),
        eco_idle_enabled=saved.get("eco_idle_enabled", True),
        idle_fps=saved.get("idle_fps", 2.5),
        motion_gate_enabled=saved.get("motion_gate_enabled", False),
        motion_threshold=saved.get("motion_threshold", 3.0),
        max_batch_size=saved.get("max_batch_size", 7),
        jpeg_quality=saved.get("jpeg_quality", 80),
        matrix_fps=saved.get("matrix_fps", 1.5),
    )

    return {"status": "success", "settings": saved}


@router.post("/api/test_webhook")
def test_webhook(req: TestWebhookRequest, c: AppContainer = Depends(get_container)):
    success, message = c.n8n_listener.test_webhook(req.webhook_url)
    return {"success": success, "message": message}
