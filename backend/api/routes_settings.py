from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container
from backend.config import VenuePresetName, settings_manager

router = APIRouter(tags=["settings"])


class TestWebhookRequest(BaseModel):
    webhook_url: Optional[str] = None


class SettingsUpdateModel(BaseModel):
    # Clean GM-facing settings
    venue_preset: Optional[VenuePresetName] = None
    alert_threshold_sec: Optional[float] = None
    gesture_enabled: Optional[bool] = None
    privacy_blur: Optional[bool] = None
    n8n_webhook_url: Optional[str] = None
    advanced: Optional[Dict[str, Any]] = None

    # Backward-compatible flat fields for existing frontend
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
    )
    c.gesture_engine.update_settings(
        gesture_hold_sec=saved.get("gesture_hold_sec"),
        gesture_detection_mode=saved.get("gesture_detection_mode"),
    )
    if saved.get("n8n_webhook_url"):
        c.n8n_listener.update_webhook_url(saved["n8n_webhook_url"])

    return {"status": "success", "settings": saved}


@router.post("/api/test_webhook")
def test_webhook(req: TestWebhookRequest, c: AppContainer = Depends(get_container)):
    success, message = c.n8n_listener.test_webhook(req.webhook_url)
    return {"success": success, "message": message}
