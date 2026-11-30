from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import requests

from backend.config import settings_manager
from backend.core.event_bus import (
    EventBus,
    GuestSummonedWaiter,
    TableNeedsCleaning,
    TableOverdue,
)
from backend.vision.gesture import extract_table_crop, image_to_base64


class N8nListener:
    '''Subscribes to EventBus domain events and dispatches n8n webhooks asynchronously.'''

    def __init__(
        self,
        default_webhook_url: Optional[str] = None,
        frame_provider: Optional[Callable[[Optional[str]], Optional[np.ndarray]]] = None,
        tables_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    ) -> None:
        self.webhook_url = default_webhook_url or settings_manager.get(
            "n8n_webhook_url", "http://localhost:5678/webhook/saloon-alert"
        )
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="n8n_worker")
        self.lock = threading.Lock()
        self._last_dispatch: Dict[str, float] = {}
        self.cooldown_sec: float = 30.0
        self._frame_provider = frame_provider
        self._tables_provider = tables_provider

    def attach_providers(
        self,
        frame_provider: Callable[[Optional[str]], Optional[np.ndarray]],
        tables_provider: Callable[[], List[Dict[str, Any]]],
    ) -> None:
        self._frame_provider = frame_provider
        self._tables_provider = tables_provider

    def register(self, bus: EventBus) -> None:
        bus.subscribe(TableOverdue, self._on_table_overdue)
        bus.subscribe(TableNeedsCleaning, self._on_table_needs_cleaning)
        bus.subscribe(GuestSummonedWaiter, self._on_guest_summoned)

    def _find_table(self, table_id: str) -> Optional[Dict[str, Any]]:
        if self._tables_provider is None:
            return None
        tables = self._tables_provider()
        return next((t for t in tables if t.get("id") == table_id), None)

    def _get_frame_for_camera(self, camera_id: Optional[str]) -> Optional[np.ndarray]:
        if self._frame_provider is None:
            return None
        try:
            return self._frame_provider(camera_id)
        except TypeError:
            return self._frame_provider()  # type: ignore[call-arg]

    def _capture_snapshots(self, table_id: str) -> Tuple[str, str, str, str]:
        tbl = self._find_table(table_id)
        camera_id = str((tbl or {}).get("camera_id") or "default")
        station = str((tbl or {}).get("station") or "Main Hall")
        raw_frame = self._get_frame_for_camera(camera_id)
        if raw_frame is None:
            return "", "", camera_id, station
        full_b64 = image_to_base64(raw_frame, quality=80)
        crop_b64 = ""
        if tbl:
            poly = tbl.get("detection_polygon") or tbl.get("surface_polygon") or []
            if len(poly) >= 3:
                crop, _ = extract_table_crop(raw_frame, poly, padding=0.15)
                crop_b64 = image_to_base64(crop, quality=85)
        return full_b64, crop_b64, camera_id, station

    def _on_table_overdue(self, event: TableOverdue) -> None:
        full_b64, crop_b64, cid, station = self._capture_snapshots(event.table_id)
        self.dispatch_alert_async(
            event="OVERDUE_ALERT",
            table_id=event.table_id,
            table_name=event.table_name,
            message=f"⚠️ {event.table_name}: Seated over {int(event.elapsed_seconds)}s without waiter service!",
            elapsed_seconds=event.elapsed_seconds,
            people_count=event.people_count,
            full_image_base64=full_b64,
            crop_image_base64=crop_b64,
            camera_id=cid,
            station=station,
        )

    def _on_table_needs_cleaning(self, event: TableNeedsCleaning) -> None:
        full_b64, crop_b64, cid, station = self._capture_snapshots(event.table_id)
        self.dispatch_alert_async(
            event="NEEDS_CLEANING",
            table_id=event.table_id,
            table_name=event.table_name,
            message=f"🧹 {event.table_name}: Guests vacated. Table needs busboy reset.",
            elapsed_seconds=0,
            people_count=0,
            full_image_base64=full_b64,
            crop_image_base64=crop_b64,
            camera_id=cid,
            station=station,
        )

    def _on_guest_summoned(self, event: GuestSummonedWaiter) -> None:
        full_b64, crop_b64, cid, station = self._capture_snapshots(event.table_id)
        self.dispatch_alert_async(
            event="CALL_SERVER",
            table_id=event.table_id,
            table_name=event.table_name,
            message=f"✋ {event.table_name}: Patron is requesting server assistance!",
            elapsed_seconds=event.elapsed_seconds,
            people_count=event.people_count,
            full_image_base64=full_b64,
            crop_image_base64=crop_b64,
            camera_id=cid,
            station=station,
        )

    def update_webhook_url(self, url: str) -> None:
        with self.lock:
            self.webhook_url = url.strip()

    def dispatch_alert_async(
        self,
        event: str,
        table_id: str,
        table_name: str,
        message: str,
        elapsed_seconds: int = 0,
        people_count: int = 0,
        full_image_base64: Optional[str] = None,
        crop_image_base64: Optional[str] = None,
        force: bool = False,
        camera_id: str = "default",
        station: str = "Main Hall",
    ) -> bool:
        now = time.time()
        cooldown_key = f"{table_id}_{event}"

        with self.lock:
            if not force:
                last_time = self._last_dispatch.get(cooldown_key, 0.0)
                if now - last_time < self.cooldown_sec:
                    return False
            self._last_dispatch[cooldown_key] = now
            if len(self._last_dispatch) > 512:
                cutoff = now - max(self.cooldown_sec * 4.0, 300.0)
                self._last_dispatch = {k: v for k, v in self._last_dispatch.items() if v >= cutoff}
            current_url = self.webhook_url

        payload = {
            "event": event,
            "table_id": table_id,
            "table_name": table_name,
            "camera_id": camera_id,
            "station": station,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "message": message,
            "elapsed_seconds": int(elapsed_seconds),
            "people_count": int(people_count),
            "full_image_base64": full_image_base64 or "",
            "crop_image_base64": crop_image_base64 or "",
        }
        self.executor.submit(self._post_worker, current_url, payload)
        return True

    @staticmethod
    def _post_worker(url: str, payload: Dict[str, Any]) -> None:
        try:
            resp = requests.post(url, json=payload, timeout=4.0, headers={"Content-Type": "application/json"})
            print(f"📡 [n8n Webhook] Dispatched '{payload['event']}' for {payload['table_name']} -> HTTP {resp.status_code}")
        except requests.exceptions.RequestException as e:
            print(f"⚠️ [n8n Webhook] Notice: Could not deliver payload to {url} ({e.__class__.__name__}).")

    def test_webhook(self, url: Optional[str] = None) -> Tuple[bool, str]:
        target_url = (url or self.webhook_url).strip()
        test_payload = {
            "event": "TEST_PROBE",
            "table_id": "TEST_T1",
            "table_name": "Test Table (Probing)",
            "camera_id": "default",
            "station": "Main Hall",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "message": "🧪 Smart View: Webhook connection verified successfully!",
            "elapsed_seconds": 0,
            "people_count": 1,
            "full_image_base64": "",
            "crop_image_base64": "",
        }
        try:
            resp = requests.post(target_url, json=test_payload, timeout=3.5, headers={"Content-Type": "application/json"})
            if resp.status_code in (200, 201, 204):
                return True, f"Success (HTTP {resp.status_code})"
            return False, f"Unexpected HTTP status {resp.status_code}: {resp.text[:100]}"
        except Exception as e:
            return False, f"Connection failed: {str(e)}"
