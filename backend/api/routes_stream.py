from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

import cv2
from fastapi import APIRouter, Depends, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container, get_ws_container
from backend.config import VIDEOS_DIR, settings_manager
from backend.core.gpu_monitor import get_gpu_telemetry
from backend.storage.cameras_repo import cameras_repo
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
    camera_id: Optional[str] = None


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
def get_current_video_source(camera_id: Optional[str] = Query(None), c: AppContainer = Depends(get_container)):
    cid = camera_id or c.camera.active_name
    health = c.camera.get_all_health().get(cid, {})
    return {
        "camera_id": cid,
        "current_video": health.get("source_id") or c.camera.source_id,
        "android_camera_url": settings_manager.get("android_camera_url", "https://192.168.100.45:4444"),
    }


@router.post("/api/video_source")
def switch_video_source(req: VideoSourceRequest, c: AppContainer = Depends(get_container)):
    target_cid = req.camera_id or c.camera.active_name
    repo = c.cameras_repo or cameras_repo

    if req.video_name == "android_ip_cam" or "://" in req.video_name:
        raw_url = (
            req.stream_url
            or (req.video_name if "://" in req.video_name else settings_manager.get("android_camera_url", "https://192.168.100.45:4444"))
        ).strip()
        if "://" not in raw_url:
            raw_url = f"https://{raw_url}"
        settings_manager.update({"android_camera_url": raw_url})
        try:
            c.camera.set_source(raw_url, name=target_cid, source_id="android_ip_cam")
            c.worker.reset_camera_state(target_cid)
            cam_entry = repo.get(target_cid)
            if cam_entry:
                cam_entry["source"] = raw_url
                repo.upsert(cam_entry)
            return {"status": "ok", "camera_id": target_cid, "current_video": "android_ip_cam", "stream_url": raw_url}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    video_path = VIDEOS_DIR / req.video_name
    if not video_path.is_file():
        return {"status": "error", "message": f"Video file not found: {req.video_name}"}
    try:
        c.camera.set_source(video_path, name=target_cid, source_id=req.video_name)
        c.worker.reset_camera_state(target_cid)
        cam_entry = repo.get(target_cid)
        if cam_entry:
            cam_entry["source"] = req.video_name
            repo.upsert(cam_entry)
        return {"status": "ok", "camera_id": target_cid, "current_video": req.video_name}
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
def get_snapshot(
    camera_id: Optional[str] = Query(None),
    thumb: int = Query(0),
    c: AppContainer = Depends(get_container),
):
    cid = camera_id or c.camera.active_name
    if thumb:
        thumb_bytes = c.worker.get_thumbnail_jpeg(cid)
        if thumb_bytes is not None:
            return Response(content=thumb_bytes, media_type="image/jpeg")

    frame = c.worker.get_latest_raw_frame(cid)
    if frame is None:
        frame = c.camera.get_frame(cid)
    if frame is None:
        frame = c.camera.grab_one_frame(cid)
    if frame is None:
        return Response(status_code=503)
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return Response(content=buf.tobytes(), media_type="image/jpeg")


def _generate_frames(c: AppContainer, camera_id: Optional[str] = None, raw: bool = False):
    cid = camera_id or c.camera.active_name
    last_timestamp = 0.0
    if not raw:
        c.worker.add_annotated_watcher(cid)
    try:
        while True:
            jpeg, ts = c.worker.get_stream_snapshot(cid, raw=raw)
            if jpeg is not None and ts != last_timestamp:
                last_timestamp = ts
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
            time.sleep(0.025)
    finally:
        if not raw:
            c.worker.remove_annotated_watcher(cid)


@router.get("/video_feed")
def video_feed(
    raw: int = Query(0),
    camera_id: Optional[str] = Query(None),
    c: AppContainer = Depends(get_container),
):
    return StreamingResponse(
        _generate_frames(c, camera_id=camera_id, raw=bool(raw)),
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
                        "camera_id": next_tbl.get("camera_id", "default"),
                        "elapsed_seconds": next_tbl["elapsed_seconds"],
                    }
                    if next_tbl
                    else None
                )

                events = list(c.state_manager.events_queue)
                c.state_manager.events_queue.clear()

            active_cid = c.camera.active_name
            all_overlays = c.worker.get_all_overlays()
            overlay = all_overlays.get(active_cid) or c.worker.latest_overlay

            cam_health = c.camera.get_all_health()
            cam_metrics = c.worker.get_camera_metrics()
            for cid, h in cam_health.items():
                m = cam_metrics.get(cid, {})
                h["ai_fps"] = m.get("ai_fps", 0.0)
                h["frame_ms"] = m.get("frame_ms", 0.0)
                h["total_people"] = m.get("total_people", 0)
                h["active_waiters"] = m.get("active_waiters", 0)
                h["idle_throttled"] = m.get("idle_throttled", False)

            gpu_telem = get_gpu_telemetry()
            gpu_telem["batch_ms"] = round(c.worker.last_batch_ms, 1)
            gpu_telem["batch_size"] = c.worker.last_batch_size
            gpu_telem["precision"] = c.vision.effective_precision_label()

            payload = {
                "operation_mode": c.worker.operation_mode,
                "active_camera_id": active_cid,
                "tables": data,
                "next_free_table": next_tbl_data,
                "active_model": c.vision.current_model_name,
                "alert_threshold": c.state_manager.alert_threshold,
                "events": events,
                "fps": round(c.worker.fps, 1),
                "frame_ms": round(c.worker.frame_ms, 1),
                "total_people": c.worker.total_people,
                "device": c.vision.device_name,
                "gpu": gpu_telem,
                "overlay": overlay,
                "overlays_by_camera": all_overlays,
                "cameras_health": cam_health,
            }
            await ws.send_json(payload)
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        pass
