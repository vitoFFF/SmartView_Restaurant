from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from backend.config import HUD_FONT_PATH, settings_manager
from backend.core.camera import CameraManager
from backend.domain.state_machine import TableStateManager, TableStatus
from backend.vision.engine import RestaurantVisionEngine
from backend.vision.gesture import CallServerGestureEngine

SEMANTIC_BGR = {
    "vacant": (129, 185, 16),
    "seating": (11, 158, 245),
    "occupied": (212, 182, 6),
    "waiter": (246, 92, 139),
    "summoned": (0, 200, 255),
    "overdue": (68, 68, 239),
    "reset": (22, 115, 249),
}

BOX_WAITER_BGR = (90, 180, 232)
BOX_GUEST_BGR = (252, 177, 125)
TRAIL_MOVE_WINDOW_SEC = 0.3
TRAIL_MOVE_MIN_PX = 6.0


def format_time(sec: int) -> str:
    m = sec // 60
    s = sec % 60
    return f"{m:02d}:{s:02d}"


def _trail_is_moving(trail: deque, now: float) -> bool:
    recent = [p for p in trail if now - p[2] <= TRAIL_MOVE_WINDOW_SEC]
    if len(recent) < 2:
        return False
    dx = recent[-1][0] - recent[0][0]
    dy = recent[-1][1] - recent[0][1]
    return (dx * dx + dy * dy) ** 0.5 >= TRAIL_MOVE_MIN_PX


def _resolve_hud_font_path() -> Optional[str]:
    candidates = [
        str(HUD_FONT_PATH),
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/sylfaen.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


_RESOLVED_HUD_FONT = _resolve_hud_font_path()
_hud_fonts: Dict[int, Any] = {}
_hud_measure_ctx = ImageDraw.Draw(Image.new("RGB", (8, 8)))


def _get_hud_font(size_px: int) -> Any:
    if size_px not in _hud_fonts:
        try:
            _hud_fonts[size_px] = ImageFont.truetype(_RESOLVED_HUD_FONT, size_px) if _RESOLVED_HUD_FONT else None
        except Exception:
            _hud_fonts[size_px] = None
    return _hud_fonts[size_px]


def _hud_font_scale(size_px: int) -> float:
    return size_px / 27.0


def measure_hud_text(text: str, size_px: int) -> Any:
    font = _get_hud_font(size_px)
    if font is None:
        return cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, _hud_font_scale(size_px), 1)[0]
    box = _hud_measure_ctx.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def draw_hud_text(
    frame: np.ndarray,
    text: str,
    x: int,
    y: int,
    size_px: int,
    color=(255, 255, 255),
    stroke: int = 0,
) -> None:
    font = _get_hud_font(size_px)
    stroke_color = (6, 9, 14)
    if font is None:
        cv2.putText(frame, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, _hud_font_scale(size_px), color, 1 + stroke, cv2.LINE_AA)
        return
    box = _hud_measure_ctx.textbbox((0, 0), text, font=font)
    h, w = frame.shape[:2]
    pad = stroke + 2
    x0, y0 = max(0, x + box[0] - pad), max(0, y + box[1] - pad)
    x1, y1 = min(w, x + box[2] + pad), min(h, y + box[3] + pad)
    if x1 <= x0 or y1 <= y0:
        return
    crop = frame[y0:y1, x0:x1]
    pil_img = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_img)
    draw.text(
        (x - x0, y - y0),
        text,
        font=font,
        fill=(int(color[0]), int(color[1]), int(color[2])),
        stroke_width=stroke,
        stroke_fill=stroke_color,
    )
    frame[y0:y1, x0:x1] = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)


def draw_corner_bbox(img: np.ndarray, x1: int, y1: int, x2: int, y2: int, color=(248, 189, 56), c_len: Optional[int] = None, thickness: int = 2) -> None:
    if c_len is None:
        c_len = max(5, min(14, (x2 - x1) // 4, (y2 - y1) // 4))
    cv2.rectangle(img, (x1, y1), (x2, y2), (140, 150, 165), 1, cv2.LINE_AA)
    cv2.line(img, (x1, y1), (x1 + c_len, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y1), (x1, y1 + c_len), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y1), (x2 - c_len, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y1), (x2, y1 + c_len), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y2), (x1 + c_len, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y2), (x1, y2 - c_len), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y2), (x2 - c_len, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y2), (x2, y2 - c_len), color, thickness, cv2.LINE_AA)


def fill_rounded_rect(img: np.ndarray, box, radius: int, color, alpha: float = 1.0) -> None:
    x1, y1, x2, y2 = box
    r = max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    layer = img if alpha >= 1.0 else img.copy()
    cv2.rectangle(layer, (x1 + r, y1), (x2 - r, y2), color, -1, cv2.LINE_AA)
    cv2.rectangle(layer, (x1, y1 + r), (x2, y2 - r), color, -1, cv2.LINE_AA)
    for ccx, ccy in ((x1 + r, y1 + r), (x2 - r, y1 + r), (x1 + r, y2 - r), (x2 - r, y2 - r)):
        cv2.circle(layer, (ccx, ccy), r, color, -1, cv2.LINE_AA)
    if alpha < 1.0:
        cv2.addWeighted(layer, alpha, img, 1 - alpha, 0, img)


def stroke_rounded_rect(img: np.ndarray, box, radius: int, color, thickness: int = 1) -> None:
    x1, y1, x2, y2 = box
    r = max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    cv2.line(img, (x1 + r, y1), (x2 - r, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1 + r, y2), (x2 - r, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y1 + r), (x1, y2 - r), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y1 + r), (x2, y2 - r), color, thickness, cv2.LINE_AA)
    for ccx, ccy, start, end in (
        (x1 + r, y1 + r, 180, 270),
        (x2 - r, y1 + r, 270, 360),
        (x2 - r, y2 - r, 0, 90),
        (x1 + r, y2 - r, 90, 180),
    ):
        cv2.ellipse(img, (ccx, ccy), (r, r), 0, start, end, color, thickness, cv2.LINE_AA)


def hex_to_bgr(value: Any, fallback: Tuple[int, int, int] = (212, 182, 6)) -> Tuple[int, int, int]:
    text = str(value or "").lstrip("#")
    if len(text) != 6:
        return fallback
    try:
        r, g, b = (int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return fallback
    return (b, g, r)


def draw_flag_hud(
    frame: np.ndarray,
    pts_surf: np.ndarray,
    name: str,
    status: str,
    is_debouncing: bool,
    people_count: int,
    elapsed_sec: int,
    is_alert: bool,
    is_call_server: bool,
    waiter_visited: bool = False,
    table_color: Optional[str] = None,
) -> None:
    h, w = frame.shape[:2]
    M = cv2.moments(pts_surf)
    if M["m00"] > 0:
        cx = int(M["m10"] / M["m00"])
        cy = int(M["m01"] / M["m00"])
    else:
        cx = int(np.mean(pts_surf[:, 0]))
        cy = int(np.mean(pts_surf[:, 1]))

    if is_call_server:
        color_theme = SEMANTIC_BGR["summoned"]
    elif is_alert:
        color_theme = SEMANTIC_BGR["overdue"]
    elif status == "NEEDS_CLEANING":
        color_theme = SEMANTIC_BGR["reset"]
    elif waiter_visited:
        color_theme = SEMANTIC_BGR["waiter"]
    elif status == "OCCUPIED":
        color_theme = SEMANTIC_BGR["occupied"]
    elif is_debouncing:
        color_theme = SEMANTIC_BGR["seating"]
    else:
        color_theme = SEMANTIC_BGR["vacant"]

    short_name = name.replace("Table ", "T-").upper()
    if is_call_server:
        flag_text = f"! {short_name} CALL SERVER"
    elif is_debouncing:
        flag_text = f"{short_name}  SEATING..."
    elif status == "FREE":
        flag_text = f"{short_name}  VACANT"
    elif status == "NEEDS_CLEANING":
        flag_text = f"{short_name}  RESET"
    elif is_alert:
        flag_text = f"! {short_name}  {format_time(elapsed_sec)}"
    else:
        flag_text = f"{short_name}  {people_count}P  {format_time(elapsed_sec)}"

    font_size = max(14, int(round(h * 0.021)))
    text_w, text_h = measure_hud_text(flag_text, font_size)

    pill_w = text_w + 30
    pill_h = text_h + 16
    stem_h = 18
    radius = max(6, pill_h // 2 - 1)

    x1 = max(6, min(w - pill_w - 6, cx - (pill_w // 2)))
    y1 = max(6, min(h - pill_h - stem_h - 6, cy - stem_h - pill_h))
    x2 = x1 + pill_w
    y2 = y1 + pill_h

    fill_rounded_rect(frame, (x1 + 2, y1 + 3, x2 + 2, y2 + 3), radius, (0, 0, 0), alpha=0.35)
    cv2.circle(frame, (cx, cy), 3, hex_to_bgr(table_color, color_theme), -1, cv2.LINE_AA)
    cv2.circle(frame, (cx, cy), 5, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.line(frame, (cx, cy), (cx, y2), (255, 255, 255), 1, cv2.LINE_AA)

    fill_rounded_rect(frame, (x1, y1, x2, y2), radius, (10, 14, 22), alpha=0.84)
    stroke_rounded_rect(frame, (x1, y1, x2, y2), radius, color_theme, thickness=1)
    cv2.rectangle(frame, (x1, y1 + radius), (x1 + 3, y2 - radius), hex_to_bgr(table_color, color_theme), -1, cv2.LINE_AA)

    draw_hud_text(frame, flag_text, x1 + 11, y1 + (pill_h - text_h) // 2, font_size, stroke=1)


def _apply_privacy_blur(frame: np.ndarray, detections: List[Dict[str, Any]]) -> None:
    h, w = frame.shape[:2]
    for det in detections:
        x1, y1, x2, y2 = det["box"]
        rx1 = max(0, x1)
        ry1 = max(0, y1)
        rx2 = min(w, x2)
        ry2 = min(h, y1 + max(12, int((y2 - y1) * 0.35)))
        if rx2 > rx1 + 4 and ry2 > ry1 + 4:
            roi = frame[ry1:ry2, rx1:rx2]
            frame[ry1:ry2, rx1:rx2] = cv2.GaussianBlur(roi, (23, 23), 0)


@dataclass
class CameraRuntimeState:
    camera_id: str
    latest_jpeg: Optional[bytes] = None
    latest_raw_jpeg: Optional[bytes] = None
    latest_thumb_jpeg: Optional[bytes] = None
    latest_raw_frame: Optional[np.ndarray] = None
    latest_annotated_frame: Optional[np.ndarray] = None
    latest_timestamp: float = 0.0
    latest_thumb_ts: float = 0.0
    latest_overlay: Dict[str, Any] = field(default_factory=lambda: {"detections": [], "table_polygons": []})
    last_frame_seq: int = -1
    last_infer_time: float = 0.0
    last_gpu_infer_time: float = 0.0
    prev_motion_tiny: Optional[np.ndarray] = None
    last_vision_output: Optional[Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]]] = None
    empty_frames_streak: int = 0
    is_idle_throttled: bool = False
    skipped_motion_frames: int = 0
    frame_times: deque = field(default_factory=lambda: deque(maxlen=30))
    fps: float = 0.0
    frame_ms: float = 0.0
    total_people: int = 0
    active_waiters: int = 0
    person_track_ids: set = field(default_factory=set)
    person_frames_since_seen: Dict[int, int] = field(default_factory=dict)
    total_people_ema: float = 0.0
    trails: Dict[int, deque] = field(default_factory=dict)


class InferenceWorker:
    '''
    Dual-mode inference worker optimized for GTX 1660 Ti (6 GB VRAM):
    - `single` mode: dedicated zero-batch fast path on active_camera_id.
    - `multi` mode: dynamic micro-batched inference with focus priority,
      eco-idle throttling, motion-gate skip, and lazy JPEG/thumbnail encoding.
    '''

    def __init__(
        self,
        camera: CameraManager,
        vision_engine: RestaurantVisionEngine,
        table_manager: TableStateManager,
        gesture_engine: CallServerGestureEngine,
        start_immediately: bool = True,
        operation_mode: str = "single",
        active_camera_id: str = "default",
        target_ai_fps: float = 7.0,
        focus_boost_enabled: bool = True,
        focus_fps: float = 11.0,
        eco_idle_enabled: bool = True,
        idle_fps: float = 2.5,
        motion_gate_enabled: bool = False,
        motion_threshold: float = 3.0,
        max_batch_size: int = 7,
        jpeg_quality: int = 80,
        matrix_fps: float = 1.5,
    ) -> None:
        self.camera = camera
        self.vision = vision_engine
        self.state_manager = table_manager
        self.gesture_engine = gesture_engine
        self.running = True
        self.lock = threading.RLock()

        self.operation_mode: str = "multi" if operation_mode == "multi" else "single"
        self.active_camera_id: str = str(active_camera_id or "default")
        self.target_ai_fps: float = float(max(1.0, target_ai_fps))
        self.focus_boost_enabled: bool = bool(focus_boost_enabled)
        self.focus_fps: float = float(max(2.0, focus_fps))
        self.eco_idle_enabled: bool = bool(eco_idle_enabled)
        self.idle_fps: float = float(max(0.5, idle_fps))
        self.motion_gate_enabled: bool = bool(motion_gate_enabled)
        self.motion_threshold: float = float(max(0.5, motion_threshold))
        self.max_batch_size: int = int(max(1, min(16, max_batch_size)))
        self.jpeg_quality: int = int(max(45, min(95, jpeg_quality)))
        self.matrix_fps: float = float(max(0.5, matrix_fps))

        self.show_boxes: bool = True
        self.show_hud: bool = True
        self.person_grace_frames: int = 5

        self._cam_states: Dict[str, CameraRuntimeState] = {}
        self._annotated_watchers: Dict[str, int] = {}
        self._pause_event = threading.Event()
        self._pause_ack = threading.Event()
        self._last_loop_mode: str = self.operation_mode

        self.frame_times: deque = deque(maxlen=30)
        self.fps: float = 0.0
        self.frame_ms: float = 0.0
        self.last_batch_ms: float = 0.0
        self.last_batch_size: int = 1

        self.thread: Optional[threading.Thread] = None
        if start_immediately:
            self.start()

    def _get_cam_state(self, camera_id: Optional[str] = None) -> CameraRuntimeState:
        cid = str(camera_id or self.active_camera_id or "default")
        with self.lock:
            if cid not in self._cam_states:
                self._cam_states[cid] = CameraRuntimeState(camera_id=cid)
            return self._cam_states[cid]

    def configure_mode(
        self,
        operation_mode: Optional[str] = None,
        active_camera_id: Optional[str] = None,
        target_ai_fps: Optional[float] = None,
        focus_boost_enabled: Optional[bool] = None,
        focus_fps: Optional[float] = None,
        eco_idle_enabled: Optional[bool] = None,
        idle_fps: Optional[float] = None,
        motion_gate_enabled: Optional[bool] = None,
        motion_threshold: Optional[float] = None,
        max_batch_size: Optional[int] = None,
        jpeg_quality: Optional[int] = None,
        matrix_fps: Optional[float] = None,
    ) -> None:
        with self.lock:
            if operation_mode in ("single", "multi"):
                self.operation_mode = operation_mode
            if active_camera_id:
                self.active_camera_id = str(active_camera_id)
            if target_ai_fps is not None:
                self.target_ai_fps = float(max(1.0, target_ai_fps))
            if focus_boost_enabled is not None:
                self.focus_boost_enabled = bool(focus_boost_enabled)
            if focus_fps is not None:
                self.focus_fps = float(max(2.0, focus_fps))
            if eco_idle_enabled is not None:
                self.eco_idle_enabled = bool(eco_idle_enabled)
            if idle_fps is not None:
                self.idle_fps = float(max(0.5, idle_fps))
            if motion_gate_enabled is not None:
                self.motion_gate_enabled = bool(motion_gate_enabled)
            if motion_threshold is not None:
                self.motion_threshold = float(max(0.5, motion_threshold))
            if max_batch_size is not None:
                self.max_batch_size = int(max(1, min(16, int(max_batch_size))))
            if jpeg_quality is not None:
                self.jpeg_quality = int(max(45, min(95, int(jpeg_quality))))
            if matrix_fps is not None:
                self.matrix_fps = float(max(0.5, matrix_fps))

    def add_annotated_watcher(self, camera_id: Optional[str]) -> None:
        cid = str(camera_id or self.active_camera_id or "default")
        with self.lock:
            self._annotated_watchers[cid] = self._annotated_watchers.get(cid, 0) + 1

    def remove_annotated_watcher(self, camera_id: Optional[str]) -> None:
        cid = str(camera_id or self.active_camera_id or "default")
        with self.lock:
            cnt = self._annotated_watchers.get(cid, 0)
            if cnt <= 1:
                self._annotated_watchers.pop(cid, None)
            else:
                self._annotated_watchers[cid] = cnt - 1

    @property
    def latest_jpeg(self) -> Optional[bytes]:
        return self._get_cam_state().latest_jpeg

    @property
    def latest_raw_jpeg(self) -> Optional[bytes]:
        return self._get_cam_state().latest_raw_jpeg

    @property
    def latest_raw_frame(self) -> Optional[np.ndarray]:
        return self._get_cam_state().latest_raw_frame

    @property
    def latest_annotated_frame(self) -> Optional[np.ndarray]:
        return self._get_cam_state().latest_annotated_frame

    @property
    def latest_timestamp(self) -> float:
        return self._get_cam_state().latest_timestamp

    @property
    def latest_overlay(self) -> Dict[str, Any]:
        return self._get_cam_state().latest_overlay

    @property
    def total_people(self) -> int:
        with self.lock:
            if self.operation_mode == "single":
                return self._get_cam_state().total_people
            active_cids = set(self.camera.get_camera_ids(enabled_only=True))
            return sum(st.total_people for cid, st in self._cam_states.items() if cid in active_cids)

    def get_stream_snapshot(self, camera_id: Optional[str] = None, raw: bool = False) -> Tuple[Optional[bytes], float]:
        st = self._get_cam_state(camera_id)
        with self.lock:
            if raw:
                return st.latest_raw_jpeg, st.latest_timestamp
            return (st.latest_jpeg or st.latest_raw_jpeg), st.latest_timestamp

    def get_thumbnail_jpeg(self, camera_id: Optional[str] = None) -> Optional[bytes]:
        st = self._get_cam_state(camera_id)
        with self.lock:
            return st.latest_thumb_jpeg or st.latest_raw_jpeg

    def get_latest_raw_frame(self, camera_id: Optional[str] = None) -> Optional[np.ndarray]:
        st = self._get_cam_state(camera_id)
        with self.lock:
            return st.latest_raw_frame.copy() if st.latest_raw_frame is not None else None

    def get_all_overlays(self) -> Dict[str, Dict[str, Any]]:
        with self.lock:
            return {cid: st.latest_overlay for cid, st in self._cam_states.items()}

    def get_camera_metrics(self) -> Dict[str, Dict[str, Any]]:
        with self.lock:
            return {
                cid: {
                    "ai_fps": round(st.fps, 1),
                    "frame_ms": round(st.frame_ms, 1),
                    "total_people": st.total_people,
                    "active_waiters": st.active_waiters,
                    "idle_throttled": st.is_idle_throttled,
                }
                for cid, st in self._cam_states.items()
            }

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="InferenceWorkerThread")
        self.thread.start()

    def reset_camera_state(self, camera_id: str) -> None:
        cid = str(camera_id or "default")
        with self.lock:
            st = self._cam_states.get(cid)
            if st is not None:
                st.total_people = 0
                st.active_waiters = 0
                st.person_track_ids.clear()
                st.person_frames_since_seen.clear()
                st.total_people_ema = 0.0
                st.trails.clear()
                st.prev_motion_tiny = None
                st.last_vision_output = None
                st.empty_frames_streak = 0
                st.is_idle_throttled = False
        self.vision.reset_camera(cid)
        self.gesture_engine.reset_camera(cid)

    def reset_state(self) -> None:
        with self.lock:
            for st in self._cam_states.values():
                st.total_people = 0
                st.active_waiters = 0
                st.person_track_ids.clear()
                st.person_frames_since_seen.clear()
                st.total_people_ema = 0.0
                st.trails.clear()
                st.prev_motion_tiny = None
                st.last_vision_output = None
                st.empty_frames_streak = 0
                st.is_idle_throttled = False
        self.vision.reset_all_trackers()
        self.gesture_engine.reset_all()

    def stop(self) -> None:
        self.running = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=2.0)

    def _effective_camera_fps(self, cid: str, st: CameraRuntimeState) -> float:
        if self.operation_mode == "single":
            return 60.0
        if cid == self.active_camera_id and self.focus_boost_enabled:
            st.is_idle_throttled = False
            return max(self.target_ai_fps, self.focus_fps)
        if self.eco_idle_enabled and st.empty_frames_streak >= 10:
            st.is_idle_throttled = True
            return min(self.target_ai_fps, self.idle_fps)
        st.is_idle_throttled = False
        return self.target_ai_fps

    def _should_skip_motion(self, cid: str, raw_frame: np.ndarray, st: CameraRuntimeState, now: float) -> bool:
        if not self.motion_gate_enabled or st.last_vision_output is None:
            return False
        if (now - st.last_gpu_infer_time) >= 1.2:
            return False
        if st.total_people > 0 or st.active_waiters > 0:
            return False

        # Never skip if any table on this camera is non-free or debouncing
        with self.state_manager.lock:
            for t in self.state_manager.tables.values():
                if str(t.get("camera_id") or "default") == cid:
                    if t.get("status") != TableStatus.FREE or t.get("is_debouncing"):
                        return False

        tiny = cv2.resize(cv2.cvtColor(raw_frame, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
        if st.prev_motion_tiny is None:
            st.prev_motion_tiny = tiny
            return False
        diff = float(np.mean(cv2.absdiff(tiny, st.prev_motion_tiny)))
        if diff < self.motion_threshold:
            st.skipped_motion_frames += 1
            return True
        st.prev_motion_tiny = tiny
        return False

    def _apply_vision_outputs(
        self,
        cid: str,
        raw_frame: np.ndarray,
        seq: int,
        now: float,
        vision_out: Tuple[Dict[str, List[int]], List[Any], Dict[str, Any]],
        iter_ms_override: Optional[float] = None,
    ) -> None:
        st = self._get_cam_state(cid)
        t_start = time.monotonic()
        st.last_frame_seq = seq
        st.last_infer_time = now
        st.last_vision_output = vision_out

        h, w = raw_frame.shape[:2]
        table_tracks, _heads, extra_visuals = vision_out
        detections = extra_visuals.get("detections", [])

        if detections:
            st.empty_frames_streak = 0
        else:
            st.empty_frames_streak += 1

        if settings_manager.get("privacy_blur", False) and detections:
            _apply_privacy_blur(raw_frame, detections)

        current_person_ids = {d["clean_id"] for d in detections if not d.get("is_waiter")}
        for tid in current_person_ids:
            st.person_frames_since_seen.setdefault(tid, 0)

        new_frames_seen: Dict[int, int] = {}
        for tid, missed in st.person_frames_since_seen.items():
            new_frames_seen[tid] = 0 if tid in current_person_ids else missed + 1

        st.person_track_ids = {
            tid for tid, frames in new_frames_seen.items()
            if tid in current_person_ids or frames <= self.person_grace_frames
        }
        st.person_frames_since_seen = {
            tid: frames for tid, frames in new_frames_seen.items()
            if (tid in st.person_track_ids or frames <= self.person_grace_frames) and frames < 100
        }

        raw_total = len(st.person_track_ids)
        if st.total_people_ema == 0.0:
            st.total_people_ema = float(raw_total)
        else:
            st.total_people_ema = 0.05 * float(raw_total) + 0.95 * st.total_people_ema
        st.total_people = int(round(st.total_people_ema))

        track_boxes = {d["clean_id"]: d["box"] for d in detections}
        track_feet = {d["clean_id"]: d["norm_feet"] for d in detections if d.get("norm_feet")}
        track_kpts = {d["clean_id"]: d["keypoints"] for d in detections if d.get("keypoints") is not None}
        waiter_track_ids = {d["clean_id"] for d in detections if d.get("is_waiter")}
        st.active_waiters = len(waiter_track_ids)
        table_waiter_tracks = extra_visuals.get("table_waiter_track_ids") or {}

        show_trails = bool(settings_manager.get("show_trails", True))
        trail_length = float(settings_manager.get("trail_length_sec", 0.9))
        trail_thickness = float(settings_manager.get("trail_thickness", 3.0))
        if show_trails:
            max_points = max(8, int(trail_length * 60))
            for det in detections:
                d_cid = det["clean_id"]
                bx1, by1, bx2, by2 = det["box"]
                trail = st.trails.setdefault(d_cid, deque())
                trail.append(((bx1 + bx2) // 2, (by1 + by2) // 2, now))
                while trail and now - trail[0][2] > trail_length:
                    trail.popleft()
                while len(trail) > max_points:
                    trail.popleft()
            for d_cid in list(st.trails.keys()):
                trail = st.trails[d_cid]
                while trail and now - trail[0][2] > trail_length:
                    trail.popleft()
                if not trail:
                    del st.trails[d_cid]
        else:
            st.trails.clear()

        with self.vision.lock:
            tables_snapshot = [t for t in self.vision.tables if str(t.get("camera_id") or "default") == cid]

        table_states: Dict[str, Dict[str, Any]] = {}
        for table in tables_snapshot:
            tid = table["id"]
            self.state_manager.init_table(
                tid,
                table["name"],
                table.get("color", "#06b6d4"),
                camera_id=cid,
                station=table.get("station", "Main Hall"),
                capacity=int(table.get("capacity") or 4),
            )
            attending_waiter_ids = set(table_waiter_tracks.get(tid, [])) if table_waiter_tracks else waiter_track_ids
            t_updated, _ = self.state_manager.update(
                table_id=tid,
                current_track_ids=table_tracks.get(tid, []),
                track_boxes=track_boxes,
                track_feet=track_feet,
                waiter_track_ids=waiter_track_ids,
                attending_waiter_track_ids=attending_waiter_ids,
                track_keypoints=track_kpts,
                now=now,
            )
            table_states[tid] = t_updated

        for det in detections:
            d_cid = det["clean_id"]
            tid = det["table_id"]
            is_seated = (
                tid is not None
                and table_states.get(tid, {}).get("status") == TableStatus.OCCUPIED
                and not det.get("is_waiter")
            )
            _, is_trig, reason = self.gesture_engine.evaluate_person(
                track_id=d_cid,
                box=det["box"],
                keypoints=det["keypoints"],
                is_seated_at_table=is_seated,
                now=now,
                surface_polygon=next((tbl.get("surface_polygon") for tbl in tables_snapshot if tbl["id"] == tid), None) if tid else None,
                frame_shape=raw_frame.shape,
                camera_id=cid,
            )
            if is_trig and tid:
                t_info = table_states.get(tid)
                if t_info and not t_info.get("call_server_alert"):
                    self.state_manager.trigger_call_server(tid, reason=reason, now=now)
                    t_info["call_server_alert"] = True

        is_focused = cid == self.active_camera_id
        q_val = self.jpeg_quality
        raw_jpeg_bytes = None
        if is_focused or self.operation_mode == "single" or st.latest_raw_jpeg is None:
            ret_raw, buf_raw = cv2.imencode(".jpg", raw_frame, [cv2.IMWRITE_JPEG_QUALITY, q_val])
            if ret_raw:
                raw_jpeg_bytes = buf_raw.tobytes()

        thumb_bytes = None
        thumb_interval = 1.0 / max(0.5, self.matrix_fps)
        if st.latest_thumb_jpeg is None or (now - st.latest_thumb_ts) >= thumb_interval:
            st.latest_thumb_ts = now
            if w > 640:
                th_h = max(2, int(round(h * (640.0 / w))))
                thumb = cv2.resize(raw_frame, (640, th_h), interpolation=cv2.INTER_AREA)
                ret_th, buf_th = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, max(55, min(85, q_val - 8))])
                if ret_th:
                    thumb_bytes = buf_th.tobytes()
            else:
                thumb_bytes = raw_jpeg_bytes

        # Annotated OpenCV stream ONLY rendered when an annotated watcher is connected
        with self.lock:
            need_annotated = self._annotated_watchers.get(cid, 0) > 0

        annotated_bytes = None
        annotated_frame = None
        if need_annotated:
            frame = raw_frame.copy()
            for table in tables_snapshot:
                tid = table["id"]
                t_state = table_states.get(tid, {})
                status_val = t_state.get("status", "FREE")
                status_val = status_val.value if hasattr(status_val, "value") else str(status_val).split(".")[-1]

                is_alert = t_state.get("alert", False)
                is_call_server = t_state.get("call_server_alert", False)
                is_debouncing = t_state.get("is_debouncing", False)

                surf_poly = table.get("surface_polygon")
                if not surf_poly or len(surf_poly) < 3:
                    surf_poly = table.get("detection_polygon") or table.get("polygon", [])

                if len(surf_poly) >= 3:
                    pts_surf = np.array([[int(p[0] * w), int(p[1] * h)] for p in surf_poly], np.int32)
                    overlay_img = frame.copy()

                    if is_call_server:
                        bgr_semantic, alpha, thickness = SEMANTIC_BGR["summoned"], 0.38, 3
                    elif is_alert:
                        bgr_semantic, alpha, thickness = SEMANTIC_BGR["overdue"], 0.35, 3
                    elif status_val == "OCCUPIED":
                        bgr_semantic, alpha, thickness = SEMANTIC_BGR["occupied"], 0.22, 2
                    elif status_val == "NEEDS_CLEANING":
                        bgr_semantic, alpha, thickness = SEMANTIC_BGR["reset"], 0.25, 2
                    elif is_debouncing:
                        bgr_semantic, alpha, thickness = SEMANTIC_BGR["seating"], 0.20, 1
                    else:
                        bgr_semantic, alpha, thickness = SEMANTIC_BGR["vacant"], 0.08, 1

                    cv2.fillPoly(overlay_img, [pts_surf], bgr_semantic)
                    cv2.addWeighted(overlay_img, alpha, frame, 1 - alpha, 0, frame)
                    # Fill = live status. Outline = table identity color, unless urgent.
                    urgent = is_call_server or is_alert
                    outline = bgr_semantic if urgent else hex_to_bgr(table.get("color"), bgr_semantic)
                    cv2.polylines(frame, [pts_surf], isClosed=True, color=outline, thickness=thickness if urgent else 2, lineType=cv2.LINE_AA)

                    if self.show_hud:
                        draw_flag_hud(
                            frame=frame,
                            pts_surf=pts_surf,
                            name=table["name"],
                            status=status_val,
                            is_debouncing=is_debouncing,
                            people_count=t_state.get("people_count", 0),
                            elapsed_sec=t_state.get("elapsed_seconds", 0),
                            is_alert=is_alert,
                            is_call_server=is_call_server,
                            waiter_visited=t_state.get("waiter_visited", False),
                            table_color=table.get("color"),
                        )

            if self.show_boxes:
                if extra_visuals.get("masks"):
                    mask_overlay = frame.copy()
                    for m_poly in extra_visuals["masks"]:
                        cv2.fillPoly(mask_overlay, [m_poly], (168, 85, 247))
                    cv2.addWeighted(mask_overlay, 0.22, frame, 0.78, 0, frame)
                    for m_poly in extra_visuals["masks"]:
                        cv2.polylines(frame, [m_poly], isClosed=True, color=(216, 180, 254), thickness=1, lineType=cv2.LINE_AA)

                for kx, ky in extra_visuals.get("keypoints", []):
                    cv2.circle(frame, (kx, ky), 3, (56, 189, 248), -1, cv2.LINE_AA)

                for det in detections:
                    d_cid = det["clean_id"]
                    x1, y1, x2, y2 = det["box"]
                    is_waiter = det.get("is_waiter", False)

                    if is_waiter:
                        col_accent = BOX_WAITER_BGR
                        id_txt = f"WAITER W{d_cid:02d}"
                        tag_bg = (24, 18, 8)
                    else:
                        t_state = table_states.get(det.get("table_id") or "", {})
                        if det.get("table_id") and t_state.get("call_server_alert"):
                            col_accent = SEMANTIC_BGR["summoned"]
                        elif t_state.get("is_debouncing"):
                            col_accent = SEMANTIC_BGR["seating"]
                        elif t_state.get("status") == TableStatus.NEEDS_CLEANING:
                            col_accent = SEMANTIC_BGR["reset"]
                        elif t_state.get("waiter_visited"):
                            col_accent = SEMANTIC_BGR["waiter"]
                        elif t_state.get("status") == TableStatus.FREE or not t_state:
                            col_accent = SEMANTIC_BGR["vacant"]
                        else:
                            col_accent = BOX_GUEST_BGR
                        id_txt = f"P{d_cid:02d}"
                        tag_bg = (12, 15, 24)

                    draw_corner_bbox(frame, x1, y1, x2, y2, color=col_accent, thickness=2)
                    (tw, th), _ = cv2.getTextSize(id_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.32, 1)
                    bx, by = x1, y1 - 4
                    cv2.rectangle(frame, (bx, by - th - 5), (bx + tw + 6, by + 2), tag_bg, -1)
                    cv2.rectangle(frame, (bx, by - th - 5), (bx + tw + 6, by + 2), col_accent, 1, cv2.LINE_AA)
                    cv2.putText(frame, id_txt, (bx + 3, by - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.32, (255, 255, 255), 1, cv2.LINE_AA)

            if show_trails:
                trail_layer = None
                for det in detections:
                    trail = st.trails.get(det["clean_id"])
                    if not trail or len(trail) < 2 or not _trail_is_moving(trail, now):
                        continue
                    if trail_layer is None:
                        trail_layer = np.zeros_like(frame)
                    accent = BOX_WAITER_BGR if det.get("is_waiter") else BOX_GUEST_BGR
                    pts = list(trail)
                    for i in range(1, len(pts)):
                        f = i / (len(pts) - 1)
                        color = tuple(int(c * (0.22 + 0.78 * f)) for c in accent)
                        thickness = max(1, int(round(trail_thickness * (0.4 + 0.6 * f))))
                        cv2.line(trail_layer, (pts[i - 1][0], pts[i - 1][1]), (pts[i][0], pts[i][1]), color, thickness, cv2.LINE_AA)
                    hx, hy = pts[-1][0], pts[-1][1]
                    cv2.circle(trail_layer, (hx, hy), max(2, int(round(trail_thickness * 0.9))), tuple(int(c * 0.85) for c in accent), -1, cv2.LINE_AA)
                if trail_layer is not None:
                    cv2.add(frame, trail_layer, dst=frame)

            ret, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, q_val])
            if ret:
                annotated_bytes = buffer.tobytes()
                annotated_frame = frame

        overlay_payload = {
            "camera_id": cid,
            "detections": [
                {
                    "id": d["clean_id"],
                    "box": list(d["norm_box"]),
                    "is_waiter": bool(d.get("is_waiter")),
                    "table_id": d.get("table_id"),
                }
                for d in detections
            ],
            "table_polygons": [
                {
                    "id": tbl["id"],
                    "name": tbl["name"],
                    "color": tbl.get("color", "#06b6d4"),
                    "camera_id": tbl.get("camera_id", "default"),
                    "station": tbl.get("station", "Main Hall"),
                    "capacity": tbl.get("capacity", 4),
                    "surface_polygon": tbl.get("surface_polygon") or tbl.get("detection_polygon") or [],
                    "detection_polygon": tbl.get("detection_polygon") or [],
                    "waiter_polygon": tbl.get("waiter_polygon") or [],
                }
                for tbl in tables_snapshot
            ],
        }

        with self.lock:
            if annotated_bytes is not None:
                st.latest_jpeg = annotated_bytes
                st.latest_annotated_frame = annotated_frame
            elif raw_jpeg_bytes is not None:
                st.latest_jpeg = raw_jpeg_bytes
            if raw_jpeg_bytes is not None:
                st.latest_raw_jpeg = raw_jpeg_bytes
            if thumb_bytes is not None:
                st.latest_thumb_jpeg = thumb_bytes
            st.latest_raw_frame = raw_frame
            st.latest_timestamp = now
            st.latest_overlay = overlay_payload

        iter_ms = iter_ms_override if iter_ms_override is not None else ((time.monotonic() - t_start) * 1000.0)
        st.frame_times.append(iter_ms)
        st.frame_ms = sum(st.frame_times) / len(st.frame_times)
        st.fps = 1000.0 / st.frame_ms if st.frame_ms > 0 else 0.0

        self.frame_times.append(iter_ms)
        self.frame_ms = sum(self.frame_times) / len(self.frame_times)
        self.fps = 1000.0 / self.frame_ms if self.frame_ms > 0 else 0.0

    def _run_loop(self) -> None:
        print("🚀 [InferenceWorker] Dual-mode GTX 1660 Ti GPU processing loop started.")
        while self.running:
            mode = self.operation_mode
            active_cid = self.active_camera_id

            if mode != self._last_loop_mode:
                if mode == "single":
                    self.last_batch_size = 1
                    try:
                        import torch
                        if torch.cuda.is_available():
                            torch.cuda.empty_cache()
                    except Exception:
                        pass
                self._last_loop_mode = mode

            if mode == "single":
                st = self._get_cam_state(active_cid)
                cap_fps = 24.0 if self.target_ai_fps >= 10.0 else max(self.focus_fps, 15.0)
                if (time.monotonic() - st.last_infer_time) < (1.0 / max(1.0, cap_fps)):
                    time.sleep(0.005)
                    continue
                raw_frame, seq = self.camera.get_frame_with_seq(active_cid)
                if raw_frame is None or seq == st.last_frame_seq:
                    time.sleep(0.006)
                    continue
                t0 = time.monotonic()
                vision_out = self.vision.process_frame(raw_frame, camera_id=active_cid)
                st.last_gpu_infer_time = time.monotonic()
                dt_ms = (st.last_gpu_infer_time - t0) * 1000.0
                self.last_batch_ms = dt_ms
                self.last_batch_size = 1
                self._apply_vision_outputs(active_cid, raw_frame, seq, t0, vision_out, iter_ms_override=dt_ms)
                time.sleep(0.001)
                continue

            # Multi-Camera Dynamic Micro-Batched Loop
            cam_ids = self.camera.get_camera_ids(enabled_only=True) or [active_cid]
            due_candidates: List[Tuple[int, float, str, np.ndarray, int]] = []
            now = time.monotonic()

            for cid in cam_ids:
                st = self._get_cam_state(cid)
                eff_fps = self._effective_camera_fps(cid, st)
                min_interval = 1.0 / max(0.5, eff_fps)
                elapsed = now - st.last_infer_time
                if elapsed < min_interval:
                    continue

                raw_frame, seq = self.camera.get_frame_with_seq(cid)
                if raw_frame is None or seq == st.last_frame_seq:
                    continue

                if self._should_skip_motion(cid, raw_frame, st, now) and st.last_vision_output is not None:
                    self._apply_vision_outputs(cid, raw_frame, seq, now, st.last_vision_output, iter_ms_override=2.0)
                    continue

                priority = 0 if cid == active_cid else 1
                due_candidates.append((priority, -elapsed, cid, raw_frame, seq))

            if not due_candidates:
                time.sleep(0.005)
                continue

            due_candidates.sort(key=lambda item: (item[0], item[1]))
            selected = due_candidates[: self.max_batch_size]
            batch_items = [(cid, frm) for _p, _e, cid, frm, _seq in selected]

            t0 = time.monotonic()
            batch_results = self.vision.process_batch(batch_items)
            batch_end = time.monotonic()
            batch_ms = (batch_end - t0) * 1000.0
            per_cam_ms = batch_ms / max(1, len(selected))

            self.last_batch_ms = batch_ms
            self.last_batch_size = len(selected)

            for _p, _e, cid, frm, seq in selected:
                st = self._get_cam_state(cid)
                st.last_gpu_infer_time = batch_end
                vision_out = batch_results[cid]
                self._apply_vision_outputs(cid, frm, seq, t0, vision_out, iter_ms_override=per_cam_ms)

            time.sleep(0.001)
