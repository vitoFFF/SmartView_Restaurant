from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api.deps import AppContainer
from backend.api.routes_analytics import router as analytics_router
from backend.api.routes_cameras import router as cameras_router
from backend.api.routes_gpu import router as gpu_router
from backend.api.routes_settings import router as settings_router
from backend.api.routes_stream import router as stream_router
from backend.api.routes_tables import router as tables_router
from backend.config import MODELS_DIR, VIDEOS_DIR, settings_manager
from backend.core.camera import CameraManager
from backend.core.event_bus import EventBus
from backend.core.worker import InferenceWorker
from backend.domain.state_machine import TableStateManager
from backend.integrations.n8n_listener import N8nListener
from backend.storage.cameras_repo import cameras_repo
from backend.storage.database import history_db
from backend.vision.engine import RestaurantVisionEngine
from backend.vision.gesture import CallServerGestureEngine


def build_container(start_runtime: bool = True) -> AppContainer:
    init_settings = settings_manager.get_all()
    event_bus = EventBus()

    cameras = cameras_repo.ensure_seeded(default_video="test_video.mp4")
    op_mode = init_settings.get("operation_mode", "single")
    active_cid = init_settings.get("active_camera_id", "default")
    max_decode_width = int(init_settings.get("max_decode_width", 1280))

    state_manager = TableStateManager(
        waiter_detection_mode=init_settings.get("waiter_detection_mode", "ai_model"),
        debounce_seated_sec=init_settings.get("debounce_seated_sec", 10.0),
        debounce_empty_sec=init_settings.get("debounce_empty_sec", 6.0),
        alert_threshold_sec=init_settings.get("alert_threshold_sec", 90.0),
        min_waiter_dwell=init_settings.get("min_waiter_dwell", 1.0),
        kitchen_absence_sec=init_settings.get("kitchen_absence_sec", 15.0),
        min_standing_ratio=init_settings.get("min_standing_ratio", 0.80),
        standing_aspect_ratio=init_settings.get("standing_aspect_ratio", 1.65),
        min_dining_sec=init_settings.get("min_dining_sec", 30.0),
        event_bus=event_bus,
        db=history_db,
    )

    initial_model = "yolo11m-waiter.pt" if (MODELS_DIR / "yolo11m-waiter.pt").is_file() else "yolo11x.pt"
    vision = RestaurantVisionEngine(
        model_path=initial_model,
        conf=init_settings.get("conf", 0.25),
        iou=init_settings.get("iou", 0.70),
        head_offset=init_settings.get("head_offset", 0.20),
        tracker=init_settings.get("tracker", "bytetrack.yaml"),
        inference_imgsz=int(init_settings.get("inference_imgsz", 640)),
        precision_mode=str(init_settings.get("precision_mode", "auto")),
        roi_crop_enabled=bool(init_settings.get("roi_crop_enabled", False)),
        load_model_on_init=start_runtime,
    )

    for tbl in vision.tables:
        state_manager.init_table(
            tbl["id"],
            tbl["name"],
            tbl.get("color", "#06b6d4"),
            camera_id=tbl.get("camera_id", "default"),
            station=tbl.get("station", "Main Hall"),
            capacity=int(tbl.get("capacity") or 4),
        )

    gesture_engine = CallServerGestureEngine(
        gesture_hold_sec=init_settings.get("gesture_hold_sec", 2.2),
        gesture_detection_mode=init_settings.get("gesture_detection_mode", "disabled"),
    )

    camera = CameraManager(
        VIDEOS_DIR / "test_video.mp4",
        start_immediately=start_runtime,
        max_width=max_decode_width,
    )
    camera.sync_cameras(
        cameras,
        operation_mode=op_mode,
        active_camera_id=active_cid,
        start_immediately=start_runtime,
    )

    worker = InferenceWorker(
        camera,
        vision,
        state_manager,
        gesture_engine,
        start_immediately=start_runtime,
        operation_mode=op_mode,
        active_camera_id=camera.active_name,
        target_ai_fps=float(init_settings.get("target_ai_fps", 7.0)),
        focus_boost_enabled=bool(init_settings.get("focus_boost_enabled", True)),
        focus_fps=float(init_settings.get("focus_fps", 11.0)),
        eco_idle_enabled=bool(init_settings.get("eco_idle_enabled", True)),
        idle_fps=float(init_settings.get("idle_fps", 2.5)),
        motion_gate_enabled=bool(init_settings.get("motion_gate_enabled", False)),
        motion_threshold=float(init_settings.get("motion_threshold", 3.0)),
        max_batch_size=int(init_settings.get("max_batch_size", 7)),
        jpeg_quality=int(init_settings.get("jpeg_quality", 80)),
        matrix_fps=float(init_settings.get("matrix_fps", 1.5)),
    )

    def _raw_frame_provider(camera_id: Optional[str] = None):
        return worker.get_latest_raw_frame(camera_id)

    def _tables_provider():
        with vision.lock:
            return list(vision.tables)

    n8n_listener = N8nListener(
        default_webhook_url=init_settings.get("n8n_webhook_url"),
        frame_provider=_raw_frame_provider,
        tables_provider=_tables_provider,
    )
    n8n_listener.register(event_bus)

    return AppContainer(
        event_bus=event_bus,
        db=history_db,
        camera=camera,
        vision=vision,
        state_manager=state_manager,
        gesture_engine=gesture_engine,
        n8n_listener=n8n_listener,
        worker=worker,
        cameras_repo=cameras_repo,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    container = build_container(start_runtime=True)
    try:
        container.event_bus.set_loop(asyncio.get_running_loop())
    except RuntimeError:
        pass
    app.state.container = container
    yield
    container.worker.stop()
    container.camera.stop_all()


def create_app() -> FastAPI:
    application = FastAPI(title="Smart View Vision Platform", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(stream_router)
    application.include_router(cameras_router)
    application.include_router(gpu_router)
    application.include_router(tables_router)
    application.include_router(settings_router)
    application.include_router(analytics_router)
    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
    if frontend_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(frontend_dir)), name="assets")
    return application


app = create_app()
