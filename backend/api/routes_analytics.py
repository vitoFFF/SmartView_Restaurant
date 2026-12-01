from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.deps import AppContainer, get_container

router = APIRouter(tags=["analytics"])


@router.get("/api/analytics")
def get_analytics(c: AppContainer = Depends(get_container)):
    with c.vision.lock:
        total_seats = sum(int(t.get("capacity") or 4) for t in c.vision.tables)
    return c.db.get_analytics_summary(total_seats=total_seats)

@router.get("/api/analytics/sessions")
def get_analytics_sessions(c: AppContainer = Depends(get_container)):
    return {"sessions": c.db.get_sessions()}

@router.post("/api/analytics/reset")
def reset_analytics(c: AppContainer = Depends(get_container)):
    c.db.clear_all()
    return {"status": "ok"}
