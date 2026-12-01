from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import DB_PATH, LEGACY_HISTORY_PATH


class HistoryDatabase:
    '''SQLite-backed dining session store & real analytics calculator (WAL-enabled).'''

    def __init__(self, db_path: Path = DB_PATH, legacy_json_path: Path = LEGACY_HISTORY_PATH) -> None:
        self.db_path = Path(db_path)
        self.legacy_json_path = Path(legacy_json_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._migrate_legacy_json_once()

    def _init_schema(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=NORMAL")
            except Exception:
                pass
            self._conn.execute(
                '''
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    table_id TEXT NOT NULL,
                    table_name TEXT NOT NULL,
                    camera_id TEXT NOT NULL DEFAULT 'default',
                    station TEXT NOT NULL DEFAULT 'Main Hall',
                    started_at TEXT,
                    vacated_at TEXT,
                    dwell_duration_seconds INTEGER NOT NULL DEFAULT 0,
                    dwell_duration_minutes REAL NOT NULL DEFAULT 0.0,
                    max_guests INTEGER NOT NULL DEFAULT 0,
                    first_waiter_delay_sec INTEGER,
                    reset_delay_sec INTEGER,
                    had_overdue_alert INTEGER NOT NULL DEFAULT 0,
                    created_epoch REAL NOT NULL
                )
                '''
            )
            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "camera_id" not in cols:
                self._conn.execute("ALTER TABLE sessions ADD COLUMN camera_id TEXT NOT NULL DEFAULT 'default'")
            if "station" not in cols:
                self._conn.execute("ALTER TABLE sessions ADD COLUMN station TEXT NOT NULL DEFAULT 'Main Hall'")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_table ON sessions(table_id)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(started_at)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_camera ON sessions(camera_id)")
            self._conn.commit()

    def _migrate_legacy_json_once(self) -> None:
        with self._lock:
            count = self._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            if count > 0 or not self.legacy_json_path.is_file():
                return
            try:
                with open(self.legacy_json_path, "r", encoding="utf-8") as f:
                    items = json.load(f)
                if not isinstance(items, list):
                    return
                for item in items:
                    if not isinstance(item, dict) or not item.get("session_id"):
                        continue
                    self.log_session(item)
            except Exception as exc:
                print(f"⚠️ [HistoryDatabase] Legacy JSON migration skipped: {exc}")

    def log_session(self, session_data: Dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                '''
                INSERT OR REPLACE INTO sessions (
                    session_id, table_id, table_name, camera_id, station, started_at, vacated_at,
                    dwell_duration_seconds, dwell_duration_minutes, max_guests,
                    first_waiter_delay_sec, reset_delay_sec, had_overdue_alert, created_epoch
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    str(session_data.get("session_id") or f"{session_data.get('table_id', 'T')}_{int(time.time())}"),
                    str(session_data.get("table_id", "")),
                    str(session_data.get("table_name", "")),
                    str(session_data.get("camera_id") or "default"),
                    str(session_data.get("station") or "Main Hall"),
                    session_data.get("started_at"),
                    session_data.get("vacated_at"),
                    int(session_data.get("dwell_duration_seconds") or 0),
                    float(session_data.get("dwell_duration_minutes") or 0.0),
                    int(session_data.get("max_guests") or 0),
                    session_data.get("first_waiter_delay_sec"),
                    session_data.get("reset_delay_sec"),
                    1 if session_data.get("had_overdue_alert") else 0,
                    float(session_data.get("created_epoch") or time.time()),
                ),
            )
            self._conn.commit()

    def update_reset_delay(self, table_id: str, reset_delay_sec: int) -> None:
        with self._lock:
            row = self._conn.execute(
                '''
                SELECT session_id FROM sessions
                WHERE table_id = ? AND reset_delay_sec IS NULL
                ORDER BY created_epoch DESC
                LIMIT 1
                ''',
                (table_id,),
            ).fetchone()
            if row:
                self._conn.execute(
                    "UPDATE sessions SET reset_delay_sec = ? WHERE session_id = ?",
                    (max(0, int(reset_delay_sec)), row["session_id"]),
                )
                self._conn.commit()

    @staticmethod
    def _extract_hour(ts_str: Optional[str]) -> Optional[int]:
        if not ts_str:
            return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(ts_str[:19], fmt).hour
            except ValueError:
                continue
        return None

    def get_analytics_summary(self, total_seats: int = 0) -> Dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM sessions ORDER BY created_epoch ASC").fetchall()

        hourly_counts: Dict[str, int] = {f"{h:02d}:00": 0 for h in range(24)}
        if not rows:
            return {
                "total_sessions": 0,
                "avg_stay_minutes": 0.0,
                "avg_waiter_delay_sec": 0.0,
                "avg_reset_delay_sec": 0.0,
                "seat_utilization_pct": 0.0,
                "sla_compliance_rate": 100,
                "peak_window": "N/A",
                "hourly_stats": hourly_counts,
                "by_station": {},
            }

        total_sessions = len(rows)
        stays_min = [
            (r["dwell_duration_seconds"] / 60.0)
            for r in rows
            if r["dwell_duration_seconds"] is not None and r["dwell_duration_seconds"] > 0
        ]
        avg_stay = round(sum(stays_min) / len(stays_min), 1) if stays_min else 0.0

        waiter_delays = [r["first_waiter_delay_sec"] for r in rows if r["first_waiter_delay_sec"] is not None]
        avg_waiter_delay = round(sum(waiter_delays) / len(waiter_delays), 1) if waiter_delays else 0.0

        reset_delays = [r["reset_delay_sec"] for r in rows if r["reset_delay_sec"] is not None]
        avg_reset_delay = round(sum(reset_delays) / len(reset_delays), 1) if reset_delays else 0.0

        sla_met = sum(1 for r in rows if not r["had_overdue_alert"])
        sla_compliance = round((sla_met / total_sessions) * 100)

        station_buckets: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            hr = self._extract_hour(r["started_at"])
            if hr is None:
                hr = self._extract_hour(r["vacated_at"])
            if hr is not None:
                key = f"{hr:02d}:00"
                hourly_counts[key] = hourly_counts.get(key, 0) + 1

            st = r["station"] or "Main Hall"
            b = station_buckets.setdefault(st, {"sessions": 0, "sla_met": 0, "waiter_delays": [], "stays_min": []})
            b["sessions"] += 1
            if not r["had_overdue_alert"]:
                b["sla_met"] += 1
            if r["first_waiter_delay_sec"] is not None:
                b["waiter_delays"].append(r["first_waiter_delay_sec"])
            if r["dwell_duration_seconds"] and r["dwell_duration_seconds"] > 0:
                b["stays_min"].append(r["dwell_duration_seconds"] / 60.0)

        by_station: Dict[str, Any] = {}
        for st, b in station_buckets.items():
            cnt = b["sessions"]
            by_station[st] = {
                "sessions": cnt,
                "sla_compliance_rate": round((b["sla_met"] / cnt) * 100) if cnt else 100,
                "avg_waiter_delay_sec": round(sum(b["waiter_delays"]) / len(b["waiter_delays"]), 1) if b["waiter_delays"] else 0.0,
                "avg_stay_minutes": round(sum(b["stays_min"]) / len(b["stays_min"]), 1) if b["stays_min"] else 0.0,
            }

        hour_list = [hourly_counts[f"{h:02d}:00"] for h in range(24)]
        best_start = 0
        best_sum = -1
        for h in range(23):
            window_sum = hour_list[h] + hour_list[h + 1]
            if window_sum > best_sum:
                best_sum = window_sum
                best_start = h
        peak_window = f"{best_start:02d}:00 - {(best_start + 2) % 24:02d}:00" if best_sum > 0 else "N/A"

        seat_utilization_pct = 0.0
        if total_seats > 0:
            total_guest_sec = sum(
                max(0, r["dwell_duration_seconds"] or 0) * max(1, r["max_guests"] or 1)
                for r in rows
            )
            epochs = [r["created_epoch"] for r in rows if r["created_epoch"]]
            span_sec = max(3600.0, (max(epochs) - min(epochs)) + (rows[0]["dwell_duration_seconds"] or 0))
            seat_utilization_pct = round(min(100.0, (total_guest_sec / (total_seats * span_sec)) * 100.0), 1)

        return {
            "total_sessions": total_sessions,
            "avg_stay_minutes": avg_stay,
            "avg_waiter_delay_sec": avg_waiter_delay,
            "avg_reset_delay_sec": avg_reset_delay,
            "seat_utilization_pct": seat_utilization_pct,
            "sla_compliance_rate": sla_compliance,
            "peak_window": peak_window,
            "hourly_stats": hourly_counts,
            "by_station": by_station,
        }

    def get_sessions(self, limit: int = 20000) -> List[Dict[str, Any]]:
        """Newest completed visits, read-only, for the analytics report."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT table_id, table_name, camera_id, station, started_at, vacated_at,
                       dwell_duration_seconds, max_guests, first_waiter_delay_sec,
                       reset_delay_sec, had_overdue_alert, created_epoch
                FROM sessions ORDER BY created_epoch DESC LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def clear_all(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


history_db = HistoryDatabase()
