from __future__ import annotations

import base64
import threading
import time
from collections import deque
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


class CallServerGestureEngine:
    '''
    Hybrid Gesture Engine for Overhead Call-Server Gesture Detection (camera-isolated):
    - Pose mode: confident wrist above elbow and shoulder/ear.
    - BBox mode: upper edge rises at least 15% above a fixed seated baseline.
    - Auto selects pose when present and uses BBox for detection-only models.
    - Default sustained hold duration is 2.2 seconds.
    '''

    VALID_MODES = {"auto", "pose_only", "bbox_only", "disabled"}

    def __init__(self, gesture_hold_sec: float = 2.2, gesture_detection_mode: str = "auto") -> None:
        self._lock = threading.RLock()
        self.gesture_hold_sec = float(gesture_hold_sec)
        self.gesture_detection_mode = self._normalize_mode(gesture_detection_mode)
        self.bbox_history: Dict[Tuple[str, int], deque] = {}
        self.bbox_baselines: Dict[Tuple[str, int], Tuple[float, float, float, float]] = {}
        self.gesture_start_times: Dict[Tuple[str, int], float] = {}
        self.gesture_last_seen: Dict[Tuple[str, int], float] = {}

    @classmethod
    def _normalize_mode(cls, mode: str) -> str:
        mode = str(mode or "auto").lower()
        return mode if mode in cls.VALID_MODES else "auto"

    def update_settings(
        self,
        gesture_hold_sec: Optional[float] = None,
        gesture_detection_mode: Optional[str] = None,
    ) -> None:
        with self._lock:
            if gesture_hold_sec is not None:
                self.gesture_hold_sec = float(gesture_hold_sec)
            if gesture_detection_mode is not None:
                next_mode = self._normalize_mode(gesture_detection_mode)
                if next_mode != self.gesture_detection_mode:
                    self.gesture_detection_mode = next_mode
                    self.reset_all()

    @staticmethod
    def _evaluate_pose(keypoints: Optional[np.ndarray], box_h: int) -> Tuple[bool, str]:
        if keypoints is None or len(keypoints) < 11:
            return False, ""
        lwrist, rwrist = keypoints[9], keypoints[10]
        lear, rear = keypoints[3], keypoints[4]
        lsh, rsh = keypoints[5], keypoints[6]
        lelb, relb = keypoints[7], keypoints[8]
        lhip = keypoints[11] if len(keypoints) > 11 else [0, 0, 0]
        rhip = keypoints[12] if len(keypoints) > 12 else [0, 0, 0]
        hips = [p[1] for p in (lhip, rhip) if p[1] > 0]
        shoulders = [p[1] for p in (lsh, rsh) if p[1] > 0]
        torso_height = (
            max(20.0, abs(float(np.mean(hips)) - float(np.mean(shoulders))))
            if hips and shoulders
            else max(20.0, box_h * 0.45)
        )
        elevation = max(25.0, 0.30 * torso_height)

        for wrist, elbow, shoulder, ear, side in (
            (rwrist, relb, rsh, rear, "Right"),
            (lwrist, lelb, lsh, lear, "Left"),
        ):
            confidence = float(wrist[2]) if len(wrist) > 2 else 0.0
            if confidence < 0.50 or wrist[1] <= 0:
                continue
            if elbow[1] > 0 and wrist[1] >= elbow[1] - 5:
                continue
            above_shoulder = shoulder[1] > 0 and wrist[1] < shoulder[1] - elevation
            above_ear = ear[1] > 0 and wrist[1] < ear[1] + 5
            if above_shoulder or above_ear:
                return True, f"{side} wrist ({wrist[1]:.0f}, conf={confidence:.2f}) raised above shoulder/ear"
        return False, ""

    def _evaluate_bbox(
        self,
        key: Tuple[str, int],
        box: Tuple[int, int, int, int],
        surface_polygon: Optional[List[List[float]]],
        frame_shape: Optional[Tuple[int, ...]],
    ) -> Tuple[bool, str]:
        x1, y1, x2, y2 = box
        box_h = max(1, y2 - y1)
        history = self.bbox_history.setdefault(key, deque(maxlen=30))
        samples = list(history)
        if key not in self.bbox_baselines and len(samples) >= 5:
            initial = samples[:15]
            self.bbox_baselines[key] = (
                float(np.median([sample[0] for sample in initial])),
                float(np.median([sample[1] for sample in initial])),
                float(np.median([sample[2] for sample in initial])),
                float(np.median([sample[0] + sample[1] / 2 for sample in initial])),
            )

        raised, reason = False, ""
        if key in self.bbox_baselines:
            baseline_y1, baseline_h, baseline_x, baseline_center_y = self.bbox_baselines[key]
            elevation = baseline_y1 - y1
            threshold = 0.15 * baseline_h
            if elevation >= threshold and baseline_h > 20:
                reaching = False
                if surface_polygon and frame_shape and len(surface_polygon) >= 3:
                    frame_h, frame_w = frame_shape[:2]
                    polygon = np.array([[p[0] * frame_w, p[1] * frame_h] for p in surface_polygon], np.float32)
                    moments = cv2.moments(polygon)
                    if moments["m00"]:
                        surface_x = moments["m10"] / moments["m00"]
                        old_center = (float(baseline_x), float(baseline_center_y))
                        new_center = (float((x1 + x2) / 2), float((y1 + y2) / 2))
                        old_distance = cv2.pointPolygonTest(polygon, old_center, True)
                        new_distance = cv2.pointPolygonTest(polygon, new_center, True)
                        toward_table = abs(new_center[0] - surface_x) < abs(old_center[0] - surface_x)
                        shifted = abs(new_center[0] - old_center[0]) >= max(8.0, 0.06 * baseline_h)
                        reaching = toward_table and shifted and new_distance > old_distance
                if reaching:
                    reason = "BBox elevation suppressed: horizontal reach toward tabletop"
                else:
                    raised = True
                    reason = f"BBox upper elevation {elevation:.1f}px >= 15% baseline ({threshold:.1f}px)"
        history.append((y1, box_h, (x1 + x2) / 2))
        return raised, reason

    def evaluate_person(
        self,
        track_id: int,
        box: Tuple[int, int, int, int],
        keypoints: Optional[np.ndarray],
        is_seated_at_table: bool,
        now: Optional[float] = None,
        static_eval: bool = False,
        surface_polygon: Optional[List[List[float]]] = None,
        frame_shape: Optional[Tuple[int, ...]] = None,
        camera_id: str = "default",
    ) -> Tuple[bool, bool, str]:
        with self._lock:
            if now is None:
                now = time.monotonic()

            key = (str(camera_id or "default"), int(track_id))
            x1, y1, x2, y2 = box
            box_h = max(1, y2 - y1)
            hand_raised = False
            reason = ""

            if self.gesture_detection_mode == "disabled":
                self.reset_track(track_id, camera_id=camera_id)
                return False, False, "Gesture detection disabled"

            if self.gesture_detection_mode in ("auto", "pose_only"):
                hand_raised, reason = self._evaluate_pose(keypoints, box_h)

            use_bbox = self.gesture_detection_mode == "bbox_only" or (
                self.gesture_detection_mode == "auto" and keypoints is None
            )
            if self.gesture_detection_mode == "pose_only" and not hand_raised:
                self.bbox_history.pop(key, None)
                if key in self.gesture_last_seen and now - self.gesture_last_seen[key] > 0.25:
                    self.gesture_start_times.pop(key, None)
                    self.gesture_last_seen.pop(key, None)
                return False, False, "Pose keypoints unavailable or no valid raised wrist"

            if use_bbox and not hand_raised and is_seated_at_table:
                hand_raised, reason = self._evaluate_bbox(key, box, surface_polygon, frame_shape)

            if static_eval:
                return hand_raised, hand_raised, reason

            is_triggered = False
            if hand_raised and is_seated_at_table:
                if key not in self.gesture_start_times:
                    self.gesture_start_times[key] = now
                self.gesture_last_seen[key] = now
                hold_sec = now - self.gesture_start_times[key]
                if hold_sec >= self.gesture_hold_sec:
                    is_triggered = True
                    reason += f" [Held for {hold_sec:.2f}s >= {self.gesture_hold_sec}s]"
            else:
                if key in self.gesture_last_seen and (now - self.gesture_last_seen[key] > 0.25):
                    self.gesture_start_times.pop(key, None)
                    self.gesture_last_seen.pop(key, None)

            return hand_raised, is_triggered, reason

    def reset_all(self) -> None:
        with self._lock:
            self.bbox_history.clear()
            self.bbox_baselines.clear()
            self.gesture_start_times.clear()
            self.gesture_last_seen.clear()

    def reset_camera(self, camera_id: str) -> None:
        cid = str(camera_id or "default")
        with self._lock:
            for d in (self.bbox_history, self.bbox_baselines, self.gesture_start_times, self.gesture_last_seen):
                for k in [k for k in d if k[0] == cid]:
                    d.pop(k, None)

    def reset_track(self, track_id: int, camera_id: str = "default") -> None:
        key = (str(camera_id or "default"), int(track_id))
        with self._lock:
            self.bbox_history.pop(key, None)
            self.bbox_baselines.pop(key, None)
            self.gesture_start_times.pop(key, None)
            self.gesture_last_seen.pop(key, None)


def extract_table_crop(
    frame: np.ndarray,
    polygon_normalized: List[List[float]],
    padding: float = 0.15,
) -> Tuple[np.ndarray, Tuple[int, int, int, int]]:
    h, w = frame.shape[:2]
    pts = np.array([[int(p[0] * w), int(p[1] * h)] for p in polygon_normalized], np.int32)
    min_x, min_y = np.min(pts, axis=0)
    max_x, max_y = np.max(pts, axis=0)

    box_w = max_x - min_x
    box_h = max_y - min_y
    pad_w = int(box_w * padding)
    pad_h = int(box_h * padding)

    crop_x1 = max(0, min_x - pad_w)
    crop_y1 = max(0, min_y - pad_h)
    crop_x2 = min(w, max_x + pad_w)
    crop_y2 = min(h, max_y + pad_h)

    crop = frame[crop_y1:crop_y2, crop_x1:crop_x2]
    return crop, (crop_x1, crop_y1, crop_x2, crop_y2)


def image_to_base64(img: Optional[np.ndarray], quality: int = 88) -> str:
    if img is None or img.size == 0:
        return ""
    success, buffer = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not success:
        return ""
    return base64.b64encode(buffer.tobytes()).decode("utf-8")
