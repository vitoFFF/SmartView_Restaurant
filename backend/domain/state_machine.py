from __future__ import annotations

import queue
import threading
import time
from collections import deque
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.core.event_bus import (
    EventBus,
    GuestSummonedWaiter,
    TableCleaned,
    TableNeedsCleaning,
    TableOverdue,
    TableSeated,
    WaiterArrived,
)
from backend.storage.database import HistoryDatabase, history_db

SEATED_ASPECT_RATIO_MAX = 1.38
SEATED_CONSECUTIVE_FRAMES = 8
SEATED_MAX_SCORE = 12
WALKING_ASPECT_RATIO_MIN = 1.55
WAITER_ZONE_GRACE_SEC = 2.0
WAITER_STATIONARY_WINDOW_SEC = 1.0
WAITER_STATIONARY_DISP_MAX = 0.08
SEATED_ABSENCE_GRACE_SEC = 5.0
COUNT_STABILITY_SEC = 2.5


class TableStatus(str, Enum):
    FREE = "FREE"
    OCCUPIED = "OCCUPIED"
    NEEDS_CLEANING = "NEEDS_CLEANING"


class TableStateManager:
    '''
    Pure Domain State Machine for table lifecycle, SLA tracking, and waiter confirmation.
    Emits one-shot domain events to EventBus and persists completed sessions to SQLite.
    '''

    def __init__(
        self,
        waiter_detection_mode: str = "ai_model",
        debounce_seated_sec: float = 10.0,
        debounce_empty_sec: float = 8.0,
        alert_threshold_sec: float = 90.0,
        min_waiter_dwell: float = 1.0,
        kitchen_absence_sec: float = 15.0,
        min_standing_ratio: float = 0.80,
        standing_aspect_ratio: float = 1.65,
        min_dining_sec: float = 30.0,
        event_bus: Optional[EventBus] = None,
        db: Optional[HistoryDatabase] = None,
    ) -> None:
        self.lock = threading.RLock()
        self.waiter_detection_mode = str(waiter_detection_mode)
        self.debounce_seated = float(debounce_seated_sec)
        self.debounce_empty = float(debounce_empty_sec)
        self.alert_threshold = float(alert_threshold_sec)
        self.min_waiter_dwell = float(min_waiter_dwell)
        self.kitchen_absence_sec = float(kitchen_absence_sec)
        self.min_standing_ratio = float(min_standing_ratio)
        self.standing_aspect_ratio = float(standing_aspect_ratio)
        self.min_dining_sec = float(min_dining_sec)

        self.event_bus = event_bus
        self.db = db if db is not None else history_db
        self.tables: Dict[str, Dict[str, Any]] = {}
        self.events_queue: deque = deque(maxlen=200)
        self._db_queue: queue.Queue = queue.Queue()
        self._db_thread = threading.Thread(
            target=self._db_worker_loop,
            name="saloon_db_writer",
            daemon=True,
        )
        self._db_thread.start()

    def update_settings(
        self,
        waiter_detection_mode: Optional[str] = None,
        debounce_seated: Optional[float] = None,
        debounce_empty: Optional[float] = None,
        alert_threshold: Optional[float] = None,
        min_waiter_dwell: Optional[float] = None,
        kitchen_absence_sec: Optional[float] = None,
        min_standing_ratio: Optional[float] = None,
        standing_aspect_ratio: Optional[float] = None,
        min_dining_sec: Optional[float] = None,
    ) -> None:
        with self.lock:
            if waiter_detection_mode is not None:
                self.waiter_detection_mode = str(waiter_detection_mode)
            if debounce_seated is not None:
                self.debounce_seated = float(debounce_seated)
            if debounce_empty is not None:
                self.debounce_empty = float(debounce_empty)
            if alert_threshold is not None:
                self.alert_threshold = float(alert_threshold)
            if min_waiter_dwell is not None:
                self.min_waiter_dwell = float(min_waiter_dwell)
            if kitchen_absence_sec is not None:
                self.kitchen_absence_sec = float(kitchen_absence_sec)
            if min_standing_ratio is not None:
                self.min_standing_ratio = float(min_standing_ratio)
            if standing_aspect_ratio is not None:
                self.standing_aspect_ratio = float(standing_aspect_ratio)
            if min_dining_sec is not None:
                self.min_dining_sec = float(min_dining_sec)

    def _db_worker_loop(self) -> None:
        while True:
            item = self._db_queue.get()
            if item is None:
                self._db_queue.task_done()
                break
            fn, args = item
            try:
                fn(*args)
            except Exception as e:
                print(f"⚠️ [TableStateManager DB] Async write failed: {e}")
            finally:
                self._db_queue.task_done()

    def _enqueue_db(self, fn: Any, *args: Any) -> None:
        if self.db is None:
            return
        self._db_queue.put((fn, args))

    def flush_db(self, timeout: Optional[float] = None) -> None:
        if timeout is None:
            self._db_queue.join()
            return
        deadline = time.monotonic() + max(0.0, timeout)
        while self._db_queue.unfinished_tasks > 0 and time.monotonic() < deadline:
            time.sleep(0.01)

    def _emit(self, event: Any) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(event)

    def sync_tables(self, active_table_ids: List[str]) -> None:
        with self.lock:
            active_set = set(active_table_ids)
            for tid in [k for k in self.tables if k not in active_set]:
                del self.tables[tid]

    def init_table(
        self,
        table_id: str,
        name: str,
        color: str = "#06b6d4",
        camera_id: str = "default",
        station: str = "Main Hall",
        capacity: int = 4,
    ) -> None:
        with self.lock:
            cid = str(camera_id or "default")
            st = str(station or "Main Hall")
            cap = int(capacity or 4)
            if table_id not in self.tables:
                self.tables[table_id] = {
                    "id": table_id,
                    "name": name,
                    "color": color,
                    "camera_id": cid,
                    "station": st,
                    "capacity": cap,
                    "status": TableStatus.FREE,
                    "is_debouncing": False,
                    "people_count": 0,
                    "count_history": deque(maxlen=8),
                    "seated_track_ids": set(),
                    "seated_frame_counts": {},
                    "seated_last_seen": {},
                    "displayed_people_count": 0,
                    "pending_people_count": None,
                    "pending_count_since": None,
                    "visitor_history": {},
                    "first_seen_seated": None,
                    "first_seen_empty": None,
                    "seated_timestamp": None,
                    "cleaning_started_at": None,
                    "elapsed_seconds": 0,
                    "alert": False,
                    "had_alert": False,
                    "had_alert_dispatched": False,
                    "clean_dispatched": False,
                    "call_server_alert": False,
                    "call_server_timestamp": None,
                    "waiter_visited": False,
                    "first_waiter_time_sec": None,
                    "session_start_time": None,
                    "max_guests_recorded": 0,
                }
            else:
                self.tables[table_id]["color"] = color
                self.tables[table_id]["name"] = name
                self.tables[table_id]["camera_id"] = cid
                self.tables[table_id]["station"] = st
                self.tables[table_id]["capacity"] = cap

    def trigger_call_server(self, table_id: str, reason: str = "", now: Optional[float] = None) -> bool:
        with self.lock:
            if table_id not in self.tables:
                return False
            t = self.tables[table_id]
            ts = now if now is not None else time.monotonic()
            already_active = bool(t.get("call_server_alert"))
            t["call_server_alert"] = True
            t["call_server_timestamp"] = ts
            if not already_active:
                event_msg = f"[CALL SERVER] {t['name']}: Patron is requesting server assistance!"
                self.events_queue.append(event_msg)
                self._emit(
                    GuestSummonedWaiter(
                        table_id=table_id,
                        table_name=t["name"],
                        people_count=int(t.get("people_count", 0)),
                        elapsed_seconds=int(t.get("elapsed_seconds", 0)),
                        reason=reason,
                    )
                )
            return True

    def acknowledge_alert(self, table_id: str) -> bool:
        with self.lock:
            if table_id not in self.tables:
                return False
            t = self.tables[table_id]
            t["call_server_alert"] = False
            t["alert"] = False
            t["waiter_visited"] = True
            event_msg = f"[ACKNOWLEDGED] {t['name']}: Alerts manually acknowledged."
            self.events_queue.append(event_msg)
            return True

    @staticmethod
    def _pose_indicates_seated(kpts: Any, box: Tuple[int, int, int, int]) -> Optional[bool]:
        if kpts is None or len(kpts) < 15:
            return None
        hips = [kpts[i] for i in (11, 12) if len(kpts[i]) > 2 and kpts[i][2] >= 0.35 and kpts[i][1] > 0]
        knees = [kpts[i] for i in (13, 14) if len(kpts[i]) > 2 and kpts[i][2] >= 0.35 and kpts[i][1] > 0]
        if not hips or not knees:
            return None
        hip_y = sum(float(p[1]) for p in hips) / len(hips)
        knee_y = sum(float(p[1]) for p in knees) / len(knees)
        box_h = max(1.0, float(box[3] - box[1]))
        return (knee_y - hip_y) < (0.22 * box_h)

    def _classify_seated_tracks(
        self,
        t: Dict[str, Any],
        track_ids: List[int],
        track_boxes: Dict[int, Tuple[int, int, int, int]],
        track_keypoints: Optional[Dict[int, Any]] = None,
    ) -> Set[int]:
        counts = t.setdefault("seated_frame_counts", {})
        seated: Set[int] = set()
        active = set(track_ids)
        track_keypoints = track_keypoints or {}

        for tid in track_ids:
            box = track_boxes.get(tid)
            if box is None:
                score = max(0, counts.get(tid, 0) - 1)
                counts[tid] = score
                if score >= SEATED_CONSECUTIVE_FRAMES:
                    seated.add(tid)
                continue

            bw = max(1, box[2] - box[0])
            bh = max(1, box[3] - box[1])
            ratio = bh / bw
            pose_seated = self._pose_indicates_seated(track_keypoints.get(tid), box)

            score = counts.get(tid, 0)
            if ratio >= WALKING_ASPECT_RATIO_MIN and pose_seated is not True:
                score = max(0, score - 2)
            elif ratio < SEATED_ASPECT_RATIO_MAX or pose_seated is True:
                score = min(SEATED_MAX_SCORE, score + 1)
            else:
                score = max(0, score - 1)

            counts[tid] = score
            if score >= SEATED_CONSECUTIVE_FRAMES:
                seated.add(tid)

        for tid in list(counts.keys()):
            if tid not in active:
                counts.pop(tid, None)

        return seated

    @staticmethod
    def _waiter_is_stationary(v: Dict[str, Any]) -> bool:
        samples = v.get("feet_samples") or []
        if len(samples) < 2:
            return True
        xs = [s[1] for s in samples]
        ys = [s[2] for s in samples]
        disp = ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2) ** 0.5
        return disp <= WAITER_STATIONARY_DISP_MAX

    def _reset_table_to_free(self, t: Dict[str, Any]) -> None:
        t["status"] = TableStatus.FREE
        t["is_debouncing"] = False
        t["first_seen_seated"] = None
        t["first_seen_empty"] = None
        t["seated_timestamp"] = None
        t["cleaning_started_at"] = None
        t["session_start_time"] = None
        t["seated_track_ids"] = set()
        t["seated_frame_counts"] = {}
        t["seated_last_seen"] = {}
        t["displayed_people_count"] = 0
        t["pending_people_count"] = None
        t["pending_count_since"] = None
        t["visitor_history"] = {}
        t["max_guests_recorded"] = 0
        t["call_server_alert"] = False
        t["call_server_timestamp"] = None
        t["waiter_visited"] = False
        t["first_waiter_time_sec"] = None
        t["had_alert"] = False
        t["had_alert_dispatched"] = False
        t["clean_dispatched"] = False
        t["count_history"].clear()
        t["people_count"] = 0
        t["alert"] = False
        t["elapsed_seconds"] = 0

    def update(
        self,
        table_id: str,
        current_track_ids: List[int],
        track_boxes: Optional[Dict[int, Tuple[int, int, int, int]]] = None,
        track_feet: Optional[Dict[int, Tuple[float, float]]] = None,
        waiter_track_ids: Optional[Set[int]] = None,
        attending_waiter_track_ids: Optional[Set[int]] = None,
        track_keypoints: Optional[Dict[int, Any]] = None,
        now: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], List[str]]:
        with self.lock:
            ts = now if now is not None else time.monotonic()
            if table_id not in self.tables:
                self.init_table(table_id, table_id)
            t = self.tables[table_id]
            new_events: List[str] = []

            waiter_track_ids = waiter_track_ids or set()
            attending_waiter_track_ids = (
                attending_waiter_track_ids if attending_waiter_track_ids is not None else waiter_track_ids
            )
            track_boxes = track_boxes or {}
            track_feet = track_feet or {}

            patron_tracks = [tid for tid in current_track_ids if tid not in waiter_track_ids]
            seated_tracks = self._classify_seated_tracks(t, patron_tracks, track_boxes, track_keypoints)

            raw_count = len(seated_tracks)
            t["count_history"].append(raw_count)
            smooth_count = int(round(sum(t["count_history"]) / len(t["count_history"])))
            t["people_count"] = smooth_count

            current_set = set(current_track_ids)

            if smooth_count > 0 or len(current_set) > 0:
                t["first_seen_empty"] = None

                if t["status"] == TableStatus.FREE and smooth_count > 0:
                    if t["first_seen_seated"] is None:
                        t["first_seen_seated"] = ts
                        t["is_debouncing"] = True
                    elif ts - t["first_seen_seated"] >= self.debounce_seated:
                        t["status"] = TableStatus.OCCUPIED
                        t["is_debouncing"] = False
                        t["seated_timestamp"] = ts
                        t["session_start_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        t["seated_track_ids"] = set(seated_tracks)
                        t["seated_last_seen"] = {tid: ts for tid in t["seated_track_ids"]}
                        t["people_count"] = len(t["seated_track_ids"])
                        t["displayed_people_count"] = t["people_count"]
                        t["pending_people_count"] = None
                        t["pending_count_since"] = None
                        t["max_guests_recorded"] = max(1, t["people_count"])
                        t["waiter_visited"] = False
                        t["first_waiter_time_sec"] = None
                        t["visitor_history"] = {}
                        t["had_alert"] = False
                        t["had_alert_dispatched"] = False
                        t["clean_dispatched"] = False
                        t["call_server_alert"] = False
                        msg = f"[SEATED] {t['name']}: {t['people_count']} patron(s) seated."
                        new_events.append(msg)
                        self.events_queue.append(msg)
                        self._emit(TableSeated(table_id=table_id, table_name=t["name"], people_count=t["people_count"]))

                elif t["status"] == TableStatus.NEEDS_CLEANING and smooth_count > 0:
                    if t.get("cleaning_started_at") is not None:
                        reset_delay = int(max(0.0, ts - t["cleaning_started_at"]))
                        self._enqueue_db(self.db.update_reset_delay, table_id, reset_delay)
                        t["cleaning_started_at"] = None
                    t["status"] = TableStatus.OCCUPIED
                    t["seated_timestamp"] = ts
                    t["session_start_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    t["seated_track_ids"] = set(seated_tracks)
                    t["seated_last_seen"] = {tid: ts for tid in t["seated_track_ids"]}
                    t["people_count"] = len(t["seated_track_ids"])
                    t["displayed_people_count"] = t["people_count"]
                    t["pending_people_count"] = None
                    t["pending_count_since"] = None
                    t["max_guests_recorded"] = max(1, t["people_count"])
                    t["waiter_visited"] = False
                    t["first_waiter_time_sec"] = None
                    t["had_alert"] = False
                    t["had_alert_dispatched"] = False
                    t["clean_dispatched"] = False
                    t["call_server_alert"] = False
                    t["visitor_history"] = {}
                    msg = f"[SEATED] {t['name']}: Guests seated at uncleaned table."
                    new_events.append(msg)
                    self.events_queue.append(msg)
                    self._emit(TableSeated(table_id=table_id, table_name=t["name"], people_count=t["people_count"]))

                elif t["status"] == TableStatus.OCCUPIED:
                    t["is_debouncing"] = False
                    outside_tracks = current_set - t["seated_track_ids"]

                    seated_last_seen = t.setdefault("seated_last_seen", {})
                    for tid in list(outside_tracks):
                        if tid in seated_tracks:
                            outside_tracks.discard(tid)
                            t["seated_track_ids"].add(tid)
                            seated_last_seen[tid] = ts
                            msg = f"[LATE GUEST] {t['name']}: Additional guest seated (P{tid:02d})."
                            new_events.append(msg)
                            self.events_queue.append(msg)

                    for tid in list(t["seated_track_ids"]):
                        if tid in seated_tracks:
                            seated_last_seen[tid] = ts
                        elif tid in patron_tracks:
                            box = track_boxes.get(tid)
                            if box:
                                bw = max(1, box[2] - box[0])
                                bh = max(1, box[3] - box[1])
                                if (bh / bw) < WALKING_ASPECT_RATIO_MIN:
                                    seated_last_seen[tid] = ts
                        if ts - seated_last_seen.get(tid, ts) > SEATED_ABSENCE_GRACE_SEC:
                            t["seated_track_ids"].discard(tid)
                            seated_last_seen.pop(tid, None)
                    raw_seated_count = len(t["seated_track_ids"])
                    disp = t.get("displayed_people_count")
                    if not disp:
                        t["displayed_people_count"] = raw_seated_count
                        t["pending_people_count"] = None
                        t["pending_count_since"] = None
                    elif raw_seated_count == disp:
                        t["pending_people_count"] = None
                        t["pending_count_since"] = None
                    else:
                        if t.get("pending_people_count") != raw_seated_count:
                            t["pending_people_count"] = raw_seated_count
                            t["pending_count_since"] = ts
                        elif ts - (t.get("pending_count_since") or ts) >= COUNT_STABILITY_SEC:
                            t["displayed_people_count"] = raw_seated_count
                            t["pending_people_count"] = None
                            t["pending_count_since"] = None
                    t["people_count"] = int(t["displayed_people_count"])
                    t["max_guests_recorded"] = max(t["max_guests_recorded"], t["people_count"])

                    if self.waiter_detection_mode == "ai_model":
                        for tid in set(outside_tracks) | set(attending_waiter_track_ids):
                            is_ai_waiter = tid in attending_waiter_track_ids

                            if tid not in t["visitor_history"]:
                                initial_feet = []
                                if is_ai_waiter:
                                    feet = track_feet.get(tid)
                                    if feet is not None:
                                        initial_feet.append((ts, feet[0], feet[1]))
                                t["visitor_history"][tid] = {
                                    "first_seen": ts,
                                    "last_seen": ts,
                                    "is_ai_waiter": is_ai_waiter,
                                    "waiter_first_seen": ts if is_ai_waiter else None,
                                    "waiter_last_seen": ts if is_ai_waiter else None,
                                    "status": "SERVING" if is_ai_waiter else "GUEST_CANDIDATE",
                                    "feet_samples": initial_feet,
                                }
                            else:
                                v = t["visitor_history"][tid]
                                v["last_seen"] = ts
                                v["is_ai_waiter"] = is_ai_waiter
                                if is_ai_waiter:
                                    if v.get("waiter_first_seen") is None:
                                        v["waiter_first_seen"] = ts
                                    v["waiter_last_seen"] = ts
                                    v["status"] = "SERVING"
                                    feet = track_feet.get(tid)
                                    if feet is not None:
                                        samples = v.setdefault("feet_samples", [])
                                        samples.append((ts, feet[0], feet[1]))
                                        v["feet_samples"] = [
                                            s for s in samples if ts - s[0] <= WAITER_STATIONARY_WINDOW_SEC
                                        ]
                                else:
                                    last_in_zone = v.get("waiter_last_seen")
                                    if last_in_zone is not None and ts - last_in_zone > WAITER_ZONE_GRACE_SEC:
                                        v["waiter_first_seen"] = None
                                        v["waiter_last_seen"] = None
                                    if v.get("waiter_first_seen") is None:
                                        v["status"] = "GUEST_CANDIDATE"

                                waiter_dwell = (
                                    ts - v["waiter_first_seen"]
                                    if v.get("waiter_first_seen") is not None
                                    else 0.0
                                )

                                if v.get("waiter_first_seen") is not None:
                                    t["alert"] = False
                                    t["call_server_alert"] = False

                                    if (
                                        waiter_dwell >= self.min_waiter_dwell
                                        and self._waiter_is_stationary(v)
                                        and not t["waiter_visited"]
                                    ):
                                        t["waiter_visited"] = True
                                        if t["seated_timestamp"] is not None and t["first_waiter_time_sec"] is None:
                                            t["first_waiter_time_sec"] = max(0, int(v["waiter_first_seen"] - t["seated_timestamp"]))
                                        msg = f"[WAITER AI] {t['name']}: Waiter attended table (dwell {waiter_dwell:.1f}s)."
                                        new_events.append(msg)
                                        self.events_queue.append(msg)
                                        self._emit(
                                            WaiterArrived(
                                                table_id=table_id,
                                                table_name=t["name"],
                                                dwell_sec=round(waiter_dwell, 2),
                                                delay_sec=t["first_waiter_time_sec"],
                                                mode="ai_model",
                                            )
                                        )

                        departed = [
                            tid
                            for tid in list(t["visitor_history"].keys())
                            if tid not in current_set and tid not in attending_waiter_track_ids
                        ]
                        for tid in departed:
                            t["visitor_history"].pop(tid, None)

                    else:
                        for tid in outside_tracks:
                            box = track_boxes.get(tid)
                            is_standing = False
                            if box:
                                bw = max(1, box[2] - box[0])
                                bh = max(1, box[3] - box[1])
                                is_standing = (bh / bw) >= self.standing_aspect_ratio

                            if tid not in t["visitor_history"]:
                                t["visitor_history"][tid] = {
                                    "first_seen": ts,
                                    "last_seen": ts,
                                    "standing_frames": 1 if is_standing else 0,
                                    "total_frames": 1,
                                    "status": "CANDIDATE",
                                    "left_zone_time": None,
                                }
                            else:
                                v = t["visitor_history"][tid]
                                v["last_seen"] = ts
                                v["total_frames"] += 1
                                if is_standing:
                                    v["standing_frames"] += 1

                                standing_ratio = v["standing_frames"] / max(1, v["total_frames"])
                                dwell = ts - v["first_seen"]

                                if v["status"] == "CANDIDATE":
                                    if dwell >= self.min_waiter_dwell and standing_ratio >= self.min_standing_ratio:
                                        v["status"] = "SERVING"
                                        t["alert"] = False
                                        t["call_server_alert"] = False
                                        if not t["waiter_visited"]:
                                            t["waiter_visited"] = True
                                            if t["seated_timestamp"] is not None and t["first_waiter_time_sec"] is None:
                                                t["first_waiter_time_sec"] = max(0, int(v["first_seen"] - t["seated_timestamp"]))
                                            self._emit(
                                                WaiterArrived(
                                                    table_id=table_id,
                                                    table_name=t["name"],
                                                    dwell_sec=round(dwell, 2),
                                                    delay_sec=t["first_waiter_time_sec"],
                                                    mode="heuristic",
                                                )
                                            )
                                        msg = f"[ENGAGED] {t['name']}: Waiter engaged with table ({dwell:.1f}s standing)."
                                        new_events.append(msg)
                                        self.events_queue.append(msg)

                        for tid in list(t["visitor_history"].keys()):
                            v = t["visitor_history"][tid]
                            if tid not in current_set:
                                if v["status"] == "CANDIDATE" and ts - v["last_seen"] > 3.0:
                                    t["visitor_history"].pop(tid, None)
                                    continue

                                if v["status"] == "SERVING":
                                    if v["left_zone_time"] is None:
                                        v["left_zone_time"] = ts
                                    absence_duration = ts - v["left_zone_time"]
                                    if absence_duration >= self.kitchen_absence_sec:
                                        t["waiter_visited"] = True
                                        t["alert"] = False
                                        t["call_server_alert"] = False
                                        total_interaction = v["left_zone_time"] - v["first_seen"]
                                        if t["seated_timestamp"] is not None and t["first_waiter_time_sec"] is None:
                                            t["first_waiter_time_sec"] = max(0, int(v["first_seen"] - t["seated_timestamp"]))
                                        msg = f"[WAITER CONFIRMED] {t['name']}: Order delivered to kitchen! ({total_interaction:.1f}s interaction)."
                                        new_events.append(msg)
                                        self.events_queue.append(msg)
                                        t["visitor_history"].pop(tid, None)
                            else:
                                if v.get("left_zone_time") is not None:
                                    v["left_zone_time"] = None

                    t["people_count"] = int(t.get("displayed_people_count", 0))
                    t["max_guests_recorded"] = max(t["max_guests_recorded"], t["people_count"])

            else:
                t["first_seen_seated"] = None
                t["is_debouncing"] = False

                if t["status"] == TableStatus.OCCUPIED:
                    if t["first_seen_empty"] is None:
                        t["first_seen_empty"] = ts
                    elif ts - t["first_seen_empty"] >= self.debounce_empty:
                        dwell_sec = max(0, int(ts - t["seated_timestamp"])) if t["seated_timestamp"] is not None else 0
                        if dwell_sec < self.min_dining_sec:
                            self._reset_table_to_free(t)
                            return self._snapshot_table(t), new_events

                        self._enqueue_db(
                            self.db.log_session,
                            {
                                "session_id": f"{t['id']}_{int(time.time())}",
                                "table_id": t["id"],
                                "table_name": t["name"],
                                "camera_id": t.get("camera_id", "default"),
                                "station": t.get("station", "Main Hall"),
                                "started_at": t.get("session_start_time"),
                                "vacated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "dwell_duration_seconds": dwell_sec,
                                "dwell_duration_minutes": round(dwell_sec / 60.0, 1),
                                "max_guests": t["max_guests_recorded"],
                                "first_waiter_delay_sec": t.get("first_waiter_time_sec"),
                                "had_overdue_alert": t.get("had_alert", False),
                            }
                        )

                        t["status"] = TableStatus.NEEDS_CLEANING
                        t["cleaning_started_at"] = ts
                        t["seated_timestamp"] = None
                        t["seated_track_ids"] = set()
                        t["visitor_history"] = {}
                        t["max_guests_recorded"] = 0
                        t["call_server_alert"] = False
                        t["clean_dispatched"] = True
                        msg = f"[VACATED] {t['name']}: Guests vacated. Table needs cleaning."
                        new_events.append(msg)
                        self.events_queue.append(msg)
                        self._emit(TableNeedsCleaning(table_id=table_id, table_name=t["name"], dwell_seconds=dwell_sec))

            has_active_server = any(v.get("status") == "SERVING" for v in t.get("visitor_history", {}).values())

            if t["status"] == TableStatus.OCCUPIED and t["seated_timestamp"] is not None:
                t["elapsed_seconds"] = max(0, int(ts - t["seated_timestamp"]))
                is_overdue = (t["elapsed_seconds"] >= self.alert_threshold) and (not t["waiter_visited"])
                t["alert"] = False if has_active_server else is_overdue

                if is_overdue and not t["had_alert"] and not has_active_server:
                    t["had_alert"] = True
                    t["had_alert_dispatched"] = True
                    msg = f"[OVERDUE ALERT] {t['name']}: Seated over {int(self.alert_threshold)}s without waiter!"
                    new_events.append(msg)
                    self.events_queue.append(msg)
                    self._emit(
                        TableOverdue(
                            table_id=table_id,
                            table_name=t["name"],
                            elapsed_seconds=t["elapsed_seconds"],
                            people_count=t["people_count"],
                        )
                    )
            else:
                t["elapsed_seconds"] = 0
                t["alert"] = False

            return self._snapshot_table(t), new_events

    @staticmethod
    def _snapshot_table(t: Dict[str, Any]) -> Dict[str, Any]:
        t_copy = dict(t)
        t_copy["seated_track_ids"] = list(t["seated_track_ids"])
        return t_copy

    def get_next_available_table(self) -> Optional[Dict[str, Any]]:
        with self.lock:
            occupied = [t for t in self.tables.values() if t["status"] == TableStatus.OCCUPIED]
            return max(occupied, key=lambda x: x["elapsed_seconds"]) if occupied else None

    def mark_cleaned(self, table_id: str, now: Optional[float] = None) -> None:
        with self.lock:
            if table_id not in self.tables:
                return
            ts = now if now is not None else time.monotonic()
            t = self.tables[table_id]
            reset_delay: Optional[int] = None
            if t.get("cleaning_started_at") is not None:
                reset_delay = max(0, int(ts - t["cleaning_started_at"]))
                self._enqueue_db(self.db.update_reset_delay, table_id, reset_delay)
            self._reset_table_to_free(t)
            msg = f"[CLEANED] {t['name']}: Marked clean and ready for seating."
            self.events_queue.append(msg)
            self._emit(TableCleaned(table_id=table_id, table_name=t["name"], reset_delay_sec=reset_delay))

    def reset_all_states(self) -> None:
        with self.lock:
            for t in self.tables.values():
                self._reset_table_to_free(t)
            self.events_queue.clear()
            self.events_queue.append("[RESET] Live floor counters and timers cleared.")
