from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
from fastapi import APIRouter, Depends, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container, get_ws_container
from backend.config import VIDEOS_DIR, settings_manager
from backend.vision.engine import get_available_models

router = APIRouter(tags=["stream"])


class ModelSwitchRequest(BaseModel):
    model_name: str


class ToggleBoxesRequest(BaseModel):
    show_boxes: bool


class ToggleHudRequest(BaseModel):
    show_hud: bool


class VideoSourceRequest(BaseModel):
    video_name: str
    stream_url: Optional[str] = None


@router.get("/")
def get_dashboard():
    return FileResponse("frontend/index.html")


@router.get("/waiter")
def get_waiter_app():
    return FileResponse("frontend/waiter_app.html")


@router.get("/api/model")
def get_current_model(c: AppContainer = Depends(get_container)):
    return {"current_model": c.vision.current_model_name, "device": c.vision.device}


@router.get("/api/models")
def list_models():
    return {"models": get_available_models()}


@router.post("/api/model")
def switch_model(req: ModelSwitchRequest, c: AppContainer = Depends(get_container)):
    success = c.vision.set_model(req.model_name)
    return {"status": "ok" if success else "fallback", "current_model": c.vision.current_model_name}


@router.get("/api/videos")
def list_videos():
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    videos: List[Dict[str, Any]] = []
    for f in sorted(VIDEOS_DIR.glob("*.mp4")):
        videos.append(
            {
                "name": f.name,
                "path": str(f),
                "kind": "file",
                "size_mb": round(f.stat().st_size / (1024 * 1024), 1),
            }
        )
    android_url = settings_manager.get("android_camera_url", "https://192.168.100.45:4444")
    videos.append(
        {
            "name": "android_ip_cam",
            "label": "📱 Android IP Camera",
            "path": android_url,
            "url": android_url,
            "kind": "stream",
            "size_mb": "LIVE",
        }
    )
    return {"videos": videos, "android_camera_url": android_url}


@router.get("/api/video_source")
def get_current_video_source(c: AppContainer = Depends(get_container)):
    return {
        "current_video": c.camera.source_id,
        "android_camera_url": settings_manager.get("android_camera_url", "https://192.168.100.45:4444"),
    }


@router.post("/api/video_source")
def switch_video_source(req: VideoSourceRequest, c: AppContainer = Depends(get_container)):
    if req.video_name == "android_ip_cam" or "://" in req.video_name:
        raw_url = (
            req.stream_url
            or (req.video_name if "://" in req.video_name else settings_manager.get("android_camera_url", "https://192.168.100.45:4444"))
        ).strip()
        if "://" not in raw_url:
            raw_url = f"https://{raw_url}"
        settings_manager.update({"android_camera_url": raw_url})
        try:
            c.camera.set_source(raw_url, source_id="android_ip_cam")
            return {"status": "ok", "current_video": "android_ip_cam", "stream_url": raw_url}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    video_path = VIDEOS_DIR / req.video_name
    if not video_path.is_file():
        return {"status": "error", "message": f"Video file not found: {req.video_name}"}
    try:
        c.camera.set_source(video_path, source_id=req.video_name)
        return {"status": "ok", "current_video": req.video_name}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@router.post("/api/toggle_boxes")
def toggle_boxes(req: ToggleBoxesRequest, c: AppContainer = Depends(get_container)):
    c.worker.show_boxes = req.show_boxes
    return {"status": "ok", "show_boxes": c.worker.show_boxes}


@router.post("/api/toggle_hud")
def toggle_hud(req: ToggleHudRequest, c: AppContainer = Depends(get_container)):
    c.worker.show_hud = req.show_hud
    return {"status": "ok", "show_hud": c.worker.show_hud}


@router.get("/api/snapshot")
def get_snapshot(c: AppContainer = Depends(get_container)):
    with c.worker.lock:
        frame = c.worker.latest_raw_frame
    if frame is None:
        frame = c.camera.get_frame()
    if frame is None:
        return Response(status_code=503)
    _, buf = cv2.imencode(".jpg", frame)
    return Response(content=buf.tobytes(), media_type="image/jpeg")


def _generate_frames(c: AppContainer, raw: bool = False):
    last_timestamp = 0.0
    while True:
        with c.worker.lock:
            jpeg = c.worker.latest_raw_jpeg if raw else c.worker.latest_jpeg
            ts = c.worker.latest_timestamp

        if jpeg is not None and ts != last_timestamp:
            last_timestamp = ts
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"

        time.sleep(0.025)


@router.get("/video_feed")
def video_feed(raw: int = Query(0), c: AppContainer = Depends(get_container)):
    return StreamingResponse(
        _generate_frames(c, raw=bool(raw)),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    c = get_ws_container(ws)
    if c is None:
        await ws.close()
        return

    try:
        while True:
            data = []
            with c.state_manager.lock:
                for t in c.state_manager.tables.values():
                    t_copy = dict(t)
                    if hasattr(t_copy["status"], "value"):
                        t_copy["status"] = t_copy["status"].value
                    t_copy["seated_track_ids"] = list(t_copy.get("seated_track_ids", []))
                    t_copy.pop("visitor_history", None)
                    t_copy.pop("count_history", None)
                    data.append(t_copy)

                next_tbl = c.state_manager.get_next_available_table()
                next_tbl_data = (
                    {
                        "id": next_tbl["id"],
                        "name": next_tbl["name"],
                        "elapsed_seconds": next_tbl["elapsed_seconds"],
                    }
                    if next_tbl
                    else None
                )

                events = list(c.state_manager.events_queue)
                c.state_manager.events_queue.clear()

            with c.worker.lock:
                overlay = c.worker.latest_overlay

            payload = {
                "tables": data,
                "next_free_table": next_tbl_data,
                "active_model": c.vision.current_model_name,
                "alert_threshold": c.state_manager.alert_threshold,
                "events": events,
                "fps": round(c.worker.fps, 1),
                "frame_ms": round(c.worker.frame_ms, 1),
                "total_people": c.worker.total_people,
                "device": c.vision.device_name,
                "overlay": overlay,
            }
            await ws.send_json(payload)
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        pass
