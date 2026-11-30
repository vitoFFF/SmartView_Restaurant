from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from backend.api.deps import AppContainer, get_container
from backend.storage.tables_repo import generate_auto_rings

router = APIRouter(tags=["tables"])

ACTION_CONFIRM_HTML = '''<!DOCTYPE html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Smart View - Action Confirmed</title>
  <style>
    body { background: #080b11; color: #f1f5f9; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
    .card { background: #0e131f; border: 1px solid rgba(255,255,255,0.08); padding: 32px; border-radius: 20px; text-align: center; max-width: 380px; box-shadow: 0 20px 40px rgba(0,0,0,0.5); }
    .icon { font-size: 46px; margin-bottom: 14px; }
    h2 { margin: 0 0 8px 0; font-size: 20px; font-weight: 700; color: #fff; }
    p { color: #94a3b8; font-size: 13px; line-height: 1.5; margin: 0 0 20px 0; }
    .badge { display: inline-block; padding: 4px 12px; background: rgba(99,102,241,0.15); border: 1px solid rgba(99,102,241,0.3); color: #818cf8; border-radius: 9999px; font-size: 11px; font-family: monospace; }
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">✅</div>
    <h2>Action Confirmed</h2>
    <p>Table state has been successfully updated on the live console.<br>You can close this tab and return to Telegram.</p>
    <span class="badge">SMART VIEW // REAL-TIME SYNC</span>
  </div>
</body>
</html>'''


class TableConfigModel(BaseModel):
    id: str
    name: str
    color: str = "#06b6d4"
    camera_id: str = "default"
    station: str = "Main Hall"
    capacity: int = 4
    detection_polygon: List[List[float]]
    surface_polygon: Optional[List[List[float]]] = None
    waiter_polygon: Optional[List[List[float]]] = None


class AutoRingsRequest(BaseModel):
    surface_polygon: List[List[float]]
    seating_pad: float = 0.06
    waiter_pad: float = 0.12


@router.get("/api/tables")
def get_tables(camera_id: Optional[str] = Query(None), c: AppContainer = Depends(get_container)):
    with c.vision.lock:
        tables = list(c.vision.tables)
    if camera_id:
        return [t for t in tables if str(t.get("camera_id") or "default") == camera_id]
    return tables


@router.post("/api/tables")
def save_tables(
    tables: List[TableConfigModel],
    camera_id: Optional[str] = Query(None),
    c: AppContainer = Depends(get_container),
):
    incoming = [t.model_dump() for t in tables]
    if camera_id:
        for item in incoming:
            item["camera_id"] = camera_id
        with c.vision.lock:
            preserved = [t for t in c.vision.tables if str(t.get("camera_id") or "default") != camera_id]
        data = preserved + incoming
    else:
        data = incoming

    c.vision.save_tables(data)

    active_ids = [t["id"] for t in data]
    c.state_manager.sync_tables(active_ids)
    for t in data:
        c.state_manager.init_table(
            t["id"],
            t["name"],
            t.get("color", "#06b6d4"),
            camera_id=t.get("camera_id", "default"),
            station=t.get("station", "Main Hall"),
            capacity=int(t.get("capacity") or 4),
        )
    return {"status": "success", "count": len(data)}


@router.post("/api/tables/auto_rings")
def auto_rings(req: AutoRingsRequest):
    try:
        return generate_auto_rings(req.surface_polygon, req.seating_pad, req.waiter_pad)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/tables/{table_id}/acknowledge")
@router.post("/api/tables/{table_id}/acknowledge")
@router.post("/api/tables/{table_id}/dismiss_alert")
def acknowledge_alert(table_id: str, request: Request, c: AppContainer = Depends(get_container)):
    success = c.state_manager.acknowledge_alert(table_id)
    if request.method == "GET":
        return HTMLResponse(content=ACTION_CONFIRM_HTML)
    return {"status": "ok" if success else "not_found", "table_id": table_id}


@router.get("/api/tables/{table_id}/clean")
@router.post("/api/tables/{table_id}/clean")
def mark_cleaned(table_id: str, request: Request, c: AppContainer = Depends(get_container)):
    c.state_manager.mark_cleaned(table_id)
    if request.method == "GET":
        return HTMLResponse(content=ACTION_CONFIRM_HTML)
    return {"status": "ok", "table_id": table_id}


@router.post("/api/tables/reset_state")
def reset_live_state(c: AppContainer = Depends(get_container)):
    c.state_manager.reset_all_states()
    c.worker.reset_state()
    return {"status": "ok"}
