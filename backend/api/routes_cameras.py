from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container
from backend.config import settings_manager
from backend.storage.cameras_repo import cameras_repo

router = APIRouter(prefix="/api", tags=["cameras"])


class CameraUpsertModel(BaseModel):
    id: Optional[str] = None
    name: str
    station: str = "Main Hall"
    source: str
    enabled: bool = True
    loop: bool = True
    max_width: Optional[int] = None


class ActiveCameraRequest(BaseModel):
    camera_id: str
    operation_mode: Optional[str] = None


def _sync_runtime(c: AppContainer) -> None:
    repo = c.cameras_repo or cameras_repo
    cams = repo.load()
    s = settings_manager.get_all()
    op_mode = s.get("operation_mode", "single")
    active_cid = s.get("active_camera_id", "default")
    c.camera.sync_cameras(cams, operation_mode=op_mode, active_camera_id=active_cid)
    c.worker.configure_mode(
        operation_mode=op_mode,
        active_camera_id=c.camera.active_name,
        target_ai_fps=s.get("target_ai_fps", 8.0),
    )


@router.get("/cameras")
def list_cameras(c: AppContainer = Depends(get_container)):
    repo = c.cameras_repo or cameras_repo
    cams = repo.load()
    health = c.camera.get_all_health()
    metrics = c.worker.get_camera_metrics()
    out = []
    for cam in cams:
        cid = cam["id"]
        item = dict(cam)
        item["health"] = health.get(cid, {})
        item["metrics"] = metrics.get(cid, {})
        out.append(item)
    return {
        "cameras": out,
        "operation_mode": settings_manager.get("operation_mode", "single"),
        "active_camera_id": c.camera.active_name,
    }


@router.post("/cameras")
def create_or_update_camera(req: CameraUpsertModel, c: AppContainer = Depends(get_container)):
    repo = c.cameras_repo or cameras_repo
    saved = repo.upsert(req.model_dump(exclude_none=True))
    _sync_runtime(c)
    c.worker.reset_camera_state(saved["id"])
    return {"status": "ok", "camera": saved}


@router.put("/cameras/{camera_id}")
def update_camera(camera_id: str, req: CameraUpsertModel, c: AppContainer = Depends(get_container)):
    repo = c.cameras_repo or cameras_repo
    data = req.model_dump(exclude_none=True)
    data["id"] = camera_id
    saved = repo.upsert(data)
    _sync_runtime(c)
    c.worker.reset_camera_state(camera_id)
    return {"status": "ok", "camera": saved}


@router.delete("/cameras/{camera_id}")
def delete_camera(camera_id: str, c: AppContainer = Depends(get_container)):
    if camera_id == "default":
        raise HTTPException(status_code=400, detail="Default camera cannot be deleted")
    repo = c.cameras_repo or cameras_repo
    ok = repo.delete(camera_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Camera not found")
    if settings_manager.get("active_camera_id") == camera_id:
        settings_manager.update({"active_camera_id": "default"})
    _sync_runtime(c)
    return {"status": "ok", "camera_id": camera_id}


@router.post("/cameras/active")
def set_active_camera(req: ActiveCameraRequest, c: AppContainer = Depends(get_container)):
    repo = c.cameras_repo or cameras_repo
    if not repo.get(req.camera_id):
        raise HTTPException(status_code=404, detail="Camera not found")
    updates = {"active_camera_id": req.camera_id}
    if req.operation_mode in ("single", "multi"):
        updates["operation_mode"] = req.operation_mode
    settings_manager.update(updates)
    _sync_runtime(c)
    return {
        "status": "ok",
        "active_camera_id": c.camera.active_name,
        "operation_mode": c.worker.operation_mode,
    }
