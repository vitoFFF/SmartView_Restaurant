from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import Request, WebSocket

from backend.core.camera import CameraManager
from backend.core.event_bus import EventBus
from backend.core.worker import InferenceWorker
from backend.domain.state_machine import TableStateManager
from backend.integrations.n8n_listener import N8nListener
from backend.storage.cameras_repo import CamerasRepository
from backend.storage.database import HistoryDatabase
from backend.vision.engine import RestaurantVisionEngine
from backend.vision.gesture import CallServerGestureEngine


@dataclass
class AppContainer:
    event_bus: EventBus
    db: HistoryDatabase
    camera: CameraManager
    vision: RestaurantVisionEngine
    state_manager: TableStateManager
    gesture_engine: CallServerGestureEngine
    n8n_listener: N8nListener
    worker: InferenceWorker
    cameras_repo: Optional[CamerasRepository] = None


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def get_ws_container(ws: WebSocket) -> Optional[AppContainer]:
    return getattr(ws.app.state, "container", None)
