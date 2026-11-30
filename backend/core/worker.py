from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional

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
    cv2.circle(frame, (cx, cy), 3, color_theme, -1, cv2.LINE_AA)
    cv2.circle(frame, (cx, cy), 5, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.line(frame, (cx, cy), (cx, y2), (255, 255, 255), 1, cv2.LINE_AA)

    fill_rounded_rect(frame, (x1, y1, x2, y2), radius, (10, 14, 22), alpha=0.84)
    stroke_rounded_rect(frame, (x1, y1, x2, y2), radius, color_theme, thickness=1)
    cv2.rectangle(frame, (x1, y1 + radius), (x1 + 3, y2 - radius), color_theme, -1, cv2.LINE_AA)

    draw_hud_text(frame, flag_text, x1 + 11, y1 + (pill_h - text_h) // 2, font_size, stroke=1)


def _apply_privacy_blur(frame: np.ndarray, detections: List[Dict[str, Any]]) -> None:
    """Blur upper head/face region of detected persons in-place when privacy_blur is enabled."""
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


class InferenceWorker:
    """Background inference worker skipping duplicate frames via CameraManager.frame_seq."""

    def __init__(
        self,
        camera: CameraManager,
        vision_engine: RestaurantVisionEngine,
        table_manager: TableStateManager,
        gesture_engine: CallServerGestureEngine,
        start_immediately: bool = True,
    ) -> None:
        self.camera = camera
        self.vision = vision_engine
        self.state_manager = table_manager
        self.gesture_engine = gesture_engine
        self.running = True
        self.lock = threading.Lock()

        self.show_boxes: bool = True
        self.show_hud: bool = True

        self.latest_jpeg: Optional[bytes] = None
        self.latest_raw_jpeg: Optional[bytes] = None
        self.latest_raw_frame: Optional[np.ndarray] = None
        self.latest_annotated_frame: Optional[np.ndarray] = None
        self.latest_timestamp: float = 0.0
        self.latest_overlay: Dict[str, Any] = {"detections": [], "table_polygons": []}

        self._last_frame_seq: int = -1
        self.frame_times: deque = deque(maxlen=30)
        self.fps: float = 0.0
        self.frame_ms: float = 0.0

        self.total_people: int = 0
        self.person_track_ids: set = set()
        self.person_frames_since_seen: Dict[int, int] = {}
        self.person_grace_frames: int = 5
        self.total_people_ema: float = 0.0
        self.trails: Dict[int, deque] = {}

        self.thread: Optional[threading.Thread] = None
        if start_immediately:
            self.start()

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="InferenceWorkerThread")
        self.thread.start()

    def reset_state(self) -> None:
        with self.lock:
            self.total_people = 0
            self.person_track_ids.clear()
            self.person_frames_since_seen.clear()
            self.total_people_ema = 0.0
            self.trails.clear()
        self.vision.normalizer.reset()
        self.gesture_engine.reset_all()

    def stop(self) -> None:
        self.running = False
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=2.0)

    def _run_loop(self) -> None:
        print("🚀 [InferenceWorker] Background GPU processing loop started.")
        while self.running:
            raw_frame, seq = self.camera.get_frame_with_seq()
            if raw_frame is None or seq == self._last_frame_seq:
                time.sleep(0.008)
                continue

            self._last_frame_seq = seq
            t_iter_start = time.monotonic()
            now = t_iter_start

            frame = raw_frame.copy()
            h, w = frame.shape[:2]

            # 1. Vision inference pass
            table_tracks, _heads, extra_visuals = self.vision.process_frame(frame)
            detections = extra_visuals.get("detections", [])

            if settings_manager.get("privacy_blur", False) and detections:
                _apply_privacy_blur(raw_frame, detections)
                _apply_privacy_blur(frame, detections)

            # Sticky person counting
            current_person_ids = {d["clean_id"] for d in detections if not d.get("is_waiter")}
            for tid in current_person_ids:
                self.person_frames_since_seen.setdefault(tid, 0)

            new_frames_seen: Dict[int, int] = {}
            for tid, missed in self.person_frames_since_seen.items():
                new_frames_seen[tid] = 0 if tid in current_person_ids else missed + 1

            self.person_track_ids = {
                tid for tid, frames in new_frames_seen.items()
                if tid in current_person_ids or frames <= self.person_grace_frames
            }
            self.person_frames_since_seen = {
                tid: frames for tid, frames in new_frames_seen.items()
                if (tid in self.person_track_ids or frames <= self.person_grace_frames) and frames < 100
            }

            raw_total = len(self.person_track_ids)
            if self.total_people_ema == 0.0:
                self.total_people_ema = float(raw_total)
            else:
                self.total_people_ema = 0.05 * float(raw_total) + 0.95 * self.total_people_ema
            self.total_people = int(round(self.total_people_ema))

            track_boxes = {d["clean_id"]: d["box"] for d in detections}
            track_feet = {d["clean_id"]: d["norm_feet"] for d in detections if d.get("norm_feet")}
            track_kpts = {d["clean_id"]: d["keypoints"] for d in detections if d.get("keypoints") is not None}
            waiter_track_ids = {d["clean_id"] for d in detections if d.get("is_waiter")}
            table_waiter_tracks = extra_visuals.get("table_waiter_track_ids") or {}

            # Trails
            show_trails = bool(settings_manager.get("show_trails", True))
            trail_length = float(settings_manager.get("trail_length_sec", 0.9))
            trail_thickness = float(settings_manager.get("trail_thickness", 3.0))
            if show_trails:
                max_points = max(8, int(trail_length * 60))
                for det in detections:
                    cid = det["clean_id"]
                    bx1, by1, bx2, by2 = det["box"]
                    trail = self.trails.setdefault(cid, deque())
                    trail.append(((bx1 + bx2) // 2, (by1 + by2) // 2, now))
                    while trail and now - trail[0][2] > trail_length:
                        trail.popleft()
                    while len(trail) > max_points:
                        trail.popleft()
                for cid in list(self.trails.keys()):
                    trail = self.trails[cid]
                    while trail and now - trail[0][2] > trail_length:
                        trail.popleft()
                    if not trail:
                        del self.trails[cid]
            else:
                self.trails.clear()

            # 2. Table State Machine updates
            with self.vision.lock:
                tables_snapshot = list(self.vision.tables)

            table_states: Dict[str, Dict[str, Any]] = {}
            for table in tables_snapshot:
                tid = table["id"]
                self.state_manager.init_table(tid, table["name"], table.get("color", "#06b6d4"))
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

            # 3. Gesture Detection for seated patrons
            for det in detections:
                cid = det["clean_id"]
                tid = det["table_id"]
                is_seated = (
                    tid is not None
                    and table_states.get(tid, {}).get("status") == TableStatus.OCCUPIED
                    and not det.get("is_waiter")
                )
                _, is_trig, reason = self.gesture_engine.evaluate_person(
                    track_id=cid,
                    box=det["box"],
                    keypoints=det["keypoints"],
                    is_seated_at_table=is_seated,
                    now=now,
                    surface_polygon=next((tbl.get("surface_polygon") for tbl in tables_snapshot if tbl["id"] == tid), None) if tid else None,
                    frame_shape=raw_frame.shape,
                )
                if is_trig and tid:
                    t_info = table_states.get(tid)
                    if t_info and not t_info.get("call_server_alert"):
                        self.state_manager.trigger_call_server(tid, reason=reason, now=now)
                        t_info["call_server_alert"] = True

            # Encode raw clean JPEG before drawing overlays
            ret_raw, buf_raw = cv2.imencode(".jpg", raw_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            raw_jpeg_bytes = buf_raw.tobytes() if ret_raw else None

            # 4. Render Table overlays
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
                    cv2.polylines(frame, [pts_surf], isClosed=True, color=bgr_semantic, thickness=thickness, lineType=cv2.LINE_AA)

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
                        )

            # 5. Render Bounding boxes & Keypoints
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
                    cid = det["clean_id"]
                    x1, y1, x2, y2 = det["box"]
                    is_waiter = det.get("is_waiter", False)

                    if is_waiter:
                        col_accent = BOX_WAITER_BGR
                        id_txt = f"WAITER W{cid:02d}"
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
                        id_txt = f"P{cid:02d}"
                        tag_bg = (12, 15, 24)

                    draw_corner_bbox(frame, x1, y1, x2, y2, color=col_accent, thickness=2)
                    (tw, th), _ = cv2.getTextSize(id_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.32, 1)
                    bx, by = x1, y1 - 4
                    cv2.rectangle(frame, (bx, by - th - 5), (bx + tw + 6, by + 2), tag_bg, -1)
                    cv2.rectangle(frame, (bx, by - th - 5), (bx + tw + 6, by + 2), col_accent, 1, cv2.LINE_AA)
                    cv2.putText(frame, id_txt, (bx + 3, by - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.32, (255, 255, 255), 1, cv2.LINE_AA)

            # 5b. Trails
            if show_trails:
                trail_layer = None
                for det in detections:
                    trail = self.trails.get(det["clean_id"])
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

            # 6. Structured overlay telemetry for Phase 2 frontend
            overlay_payload = {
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
                        "station": tbl.get("station", "Main Hall"),
                        "capacity": tbl.get("capacity", 4),
                        "surface_polygon": tbl.get("surface_polygon") or tbl.get("detection_polygon") or [],
                        "detection_polygon": tbl.get("detection_polygon") or [],
                        "waiter_polygon": tbl.get("waiter_polygon") or [],
                    }
                    for tbl in tables_snapshot
                ],
            }

            # 7. Encode and cache frames
            ret, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ret:
                with self.lock:
                    self.latest_jpeg = buffer.tobytes()
                    if raw_jpeg_bytes is not None:
                        self.latest_raw_jpeg = raw_jpeg_bytes
                    self.latest_raw_frame = raw_frame
                    self.latest_annotated_frame = frame
                    self.latest_timestamp = now
                    self.latest_overlay = overlay_payload

            iter_ms = (time.monotonic() - t_iter_start) * 1000.0
            self.frame_times.append(iter_ms)
            self.frame_ms = sum(self.frame_times) / len(self.frame_times)
            self.fps = 1000.0 / self.frame_ms if self.frame_ms > 0 else 0.0

            time.sleep(0.002)
