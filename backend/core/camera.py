from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlsplit, urlunsplit

import cv2
import numpy as np
import requests
import urllib3

from backend.storage.cameras_repo import resolve_camera_source

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def normalize_stream_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if "://" in url:
        scheme, rest = url.split("://", 1)
        url = f"{scheme.lower()}://{rest}"
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and parts.path in ("", "/"):
        parts = parts._replace(path="/video/mjpeg")
        return urlunsplit(parts)
    return url


class VideoSourceStream:
    '''
    Hardened background capture stream supporting MP4 files (wall-clock paced),
    RTSP sub-streams (low-buffer + backoff reconnect), and HTTP/HTTPS MJPEG.
    '''

    def __init__(
        self,
        src: Union[str, Path],
        source_id: Optional[str] = None,
        camera_id: str = "default",
        loop: bool = True,
        max_width: int = 1280,
        target_fps: float = 20.0,
        paused: bool = False,
    ) -> None:
        self.camera_id = str(camera_id or "default")
        self.src: Union[str, Path] = src
        self.source_id: str = source_id or (src.name if isinstance(src, Path) else str(src))
        self.loop = bool(loop)
        self.max_width = int(max_width)
        self.target_fps = float(max(1.0, target_fps))
        self.paused = bool(paused)

        self.running = True
        self.frame: Optional[np.ndarray] = None
        self.frame_seq: int = 0
        self._gen: int = 0
        self.lock = threading.Lock()
        self.cap: Optional[cv2.VideoCapture] = None
        self._http_resp: Optional[requests.Response] = None

        self.online: bool = False
        self.capture_fps: float = 0.0
        self.frame_size: Tuple[int, int] = (0, 0)
        self.reconnect_count: int = 0
        self.last_frame_ts: float = 0.0
        self._backoff_sec: float = 0.5

        if not self.paused and not self.is_http_stream:
            self.cap = self._open_capture(self.src)

        self.thread = threading.Thread(
            target=self._update_loop,
            daemon=True,
            name=f"CamCapture-{self.camera_id}",
        )
        self.thread.start()

    @property
    def is_http_stream(self) -> bool:
        return isinstance(self.src, str) and self.src.lower().startswith(("http://", "https://"))

    @property
    def is_rtsp_stream(self) -> bool:
        return isinstance(self.src, str) and self.src.lower().startswith(("rtsp://", "rtsps://"))

    @property
    def is_file_source(self) -> bool:
        return isinstance(self.src, Path) or (
            isinstance(self.src, str) and not self.src.lower().startswith(("rtsp://", "rtsps://", "http://", "https://"))
        )

    def _open_capture(self, src: Union[str, Path]) -> cv2.VideoCapture:
        cap = cv2.VideoCapture(str(src))
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        if isinstance(src, str) and src.lower().startswith(("rtsp://", "rtsps://")):
            for prop_name, val in (("CAP_PROP_OPEN_TIMEOUT_MSEC", 4000), ("CAP_PROP_READ_TIMEOUT_MSEC", 4000)):
                prop = getattr(cv2, prop_name, None)
                if prop is not None:
                    try:
                        cap.set(prop, val)
                    except Exception:
                        pass
        return cap

    def _resize_if_needed(self, frame: np.ndarray) -> np.ndarray:
        if self.max_width > 0:
            h, w = frame.shape[:2]
            if w > self.max_width:
                scale = self.max_width / float(w)
                nh = max(2, int(round(h * scale)))
                return cv2.resize(frame, (self.max_width, nh), interpolation=cv2.INTER_AREA)
        return frame

    def _publish_frame(self, frame: np.ndarray, gen: int) -> None:
        frame = self._resize_if_needed(frame)
        now = time.monotonic()
        with self.lock:
            if gen != self._gen:
                return
            if self.last_frame_ts > 0:
                dt = max(1e-3, now - self.last_frame_ts)
                inst_fps = 1.0 / dt
                self.capture_fps = inst_fps if self.capture_fps == 0.0 else (0.15 * inst_fps + 0.85 * self.capture_fps)
            self.last_frame_ts = now
            self.online = True
            self._backoff_sec = 0.5
            self.frame_size = (frame.shape[1], frame.shape[0])
            self.frame = frame
            self.frame_seq += 1

    def _run_http_mjpeg(self, url: str, gen: int) -> None:
        candidates = [normalize_stream_url(url)]
        parts = urlsplit(candidates[0])
        if parts.path == "/video/mjpeg":
            candidates.append(urlunsplit(parts._replace(path="/stream")))

        for target in candidates:
            if not self.running or gen != self._gen or self.paused:
                return
            resp: Optional[requests.Response] = None
            try:
                resp = requests.get(target, stream=True, verify=False, timeout=(4.0, 8.0))
                if resp.status_code == 404:
                    resp.close()
                    continue
                resp.raise_for_status()
                with self.lock:
                    self._http_resp = resp

                buf = bytearray()
                for chunk in resp.iter_content(chunk_size=16384):
                    if not self.running or gen != self._gen or self.paused:
                        break
                    if not chunk:
                        continue
                    buf.extend(chunk)
                    while True:
                        soi = buf.find(b"\xff\xd8")
                        if soi == -1:
                            if len(buf) > 65536:
                                del buf[:-2]
                            break
                        eoi = buf.find(b"\xff\xd9", soi + 2)
                        if eoi == -1:
                            if soi > 0:
                                del buf[:soi]
                            if len(buf) > 2_000_000:
                                del buf[:-65536]
                            break
                        jpg_bytes = bytes(buf[soi : eoi + 2])
                        del buf[: eoi + 2]
                        frame = cv2.imdecode(np.frombuffer(jpg_bytes, np.uint8), cv2.IMREAD_COLOR)
                        if frame is not None and gen == self._gen:
                            self._publish_frame(frame, gen)
                return
            except Exception as exc:
                if gen == self._gen and not self.paused:
                    with self.lock:
                        self.online = False
                        self.reconnect_count += 1
                    print(f"⚠️ [CameraStream:{self.camera_id}] MJPEG retry ({target}): {exc.__class__.__name__}")
            finally:
                with self.lock:
                    if self._http_resp is resp:
                        self._http_resp = None
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass
        wait = self._backoff_sec
        self._backoff_sec = min(15.0, self._backoff_sec * 1.8)
        time.sleep(wait)

    def _update_loop(self) -> None:
        next_tick = time.monotonic()
        accum_src_frames = 0.0
        last_wall = time.monotonic()

        while self.running:
            with self.lock:
                gen = self._gen
                paused = self.paused
                is_http = self.is_http_stream
                is_file = self.is_file_source
                src_val = self.src
                cap = self.cap
                target_fps = self.target_fps

            if paused:
                with self.lock:
                    self.online = False
                    if self.cap is not None:
                        self.cap.release()
                        self.cap = None
                    if self._http_resp is not None:
                        try:
                            self._http_resp.close()
                        except Exception:
                            pass
                        self._http_resp = None
                time.sleep(0.15)
                last_wall = time.monotonic()
                next_tick = last_wall
                continue

            if is_http:
                self._run_http_mjpeg(str(src_val), gen)
                last_wall = time.monotonic()
                continue

            if cap is None or not cap.isOpened():
                with self.lock:
                    self.online = False
                    self.reconnect_count += 1
                    if self.cap is not None:
                        self.cap.release()
                        self.cap = None
                    new_cap = self._open_capture(src_val)
                    if gen == self._gen:
                        self.cap = new_cap
                wait = self._backoff_sec
                self._backoff_sec = min(15.0, self._backoff_sec * 1.8)
                time.sleep(min(0.5 if is_file else wait, wait))
                last_wall = time.monotonic()
                next_tick = last_wall
                continue

            if is_file:
                native_fps = cap.get(cv2.CAP_PROP_FPS)
                if not native_fps or native_fps < 5.0 or native_fps > 120.0:
                    native_fps = 30.0
                out_fps = min(native_fps, target_fps)
                step_sec = 1.0 / max(1.0, out_fps)
                now = time.monotonic()
                if now < next_tick:
                    time.sleep(min(0.05, next_tick - now))
                    continue

                elapsed = max(step_sec, min(1.0, now - last_wall))
                last_wall = now
                next_tick = now + step_sec

                accum_src_frames += elapsed * native_fps
                advance = max(1, int(accum_src_frames))
                accum_src_frames -= advance

                grabbed_ok = True
                for _ in range(advance - 1):
                    if not cap.grab():
                        grabbed_ok = False
                        break

                if not grabbed_ok:
                    if self.loop:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        accum_src_frames = 0.0
                        continue
                    time.sleep(0.1)
                    continue

                ret, frame = cap.read()
                if not ret or frame is None:
                    if self.loop:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        accum_src_frames = 0.0
                        time.sleep(0.01)
                    else:
                        time.sleep(0.1)
                    continue
                self._publish_frame(frame, gen)
            else:
                # RTSP / live capture: drain buffer and pace retrieval
                ret, frame = cap.read()
                if not ret or frame is None:
                    with self.lock:
                        self.online = False
                        self.reconnect_count += 1
                        if self.cap is not None:
                            self.cap.release()
                            self.cap = None
                    wait = self._backoff_sec
                    self._backoff_sec = min(15.0, self._backoff_sec * 1.8)
                    time.sleep(wait)
                    continue
                self._publish_frame(frame, gen)
                time.sleep(max(0.005, 1.0 / max(1.0, target_fps) * 0.5))

    def set_paused(self, paused: bool) -> None:
        with self.lock:
            if self.paused == bool(paused):
                return
            self.paused = bool(paused)
            if not self.paused and not self.is_http_stream and self.cap is None:
                self.cap = self._open_capture(self.src)

    def set_max_width(self, max_width: int) -> None:
        with self.lock:
            self.max_width = int(max_width)

    def set_target_fps(self, target_fps: float) -> None:
        with self.lock:
            self.target_fps = float(max(1.0, target_fps))

    def get_frame(self) -> Optional[np.ndarray]:
        with self.lock:
            return self.frame.copy() if self.frame is not None else None

    def get_frame_with_seq(self) -> Tuple[Optional[np.ndarray], int]:
        with self.lock:
            if self.frame is None:
                return None, self.frame_seq
            return self.frame.copy(), self.frame_seq

    def get_health(self) -> Dict[str, Any]:
        with self.lock:
            age = (time.monotonic() - self.last_frame_ts) if self.last_frame_ts > 0 else None
            is_live = bool(self.online and not self.paused and age is not None and age < 5.0)
            return {
                "camera_id": self.camera_id,
                "source_id": self.source_id,
                "online": is_live,
                "paused": self.paused,
                "capture_fps": round(self.capture_fps, 1),
                "width": self.frame_size[0],
                "height": self.frame_size[1],
                "reconnects": self.reconnect_count,
                "last_frame_age_sec": round(age, 2) if age is not None else None,
            }

    def set_source(
        self,
        new_src: Union[str, Path],
        source_id: Optional[str] = None,
        loop: Optional[bool] = None,
    ) -> None:
        with self.lock:
            new_sid = source_id or (new_src.name if isinstance(new_src, Path) else str(new_src))
            self._gen += 1
            self.src = new_src
            self.source_id = new_sid
            if loop is not None:
                self.loop = bool(loop)
            if self._http_resp is not None:
                try:
                    self._http_resp.close()
                except Exception:
                    pass
                self._http_resp = None
            if self.cap is not None:
                self.cap.release()
                self.cap = None
            if not self.paused and not self.is_http_stream:
                self.cap = self._open_capture(new_src)
            self.frame = None
            self.online = False
            self.capture_fps = 0.0
            self.frame_seq += 1

    def stop(self) -> None:
        self.running = False
        with self.lock:
            self._gen += 1
            if self._http_resp is not None:
                try:
                    self._http_resp.close()
                except Exception:
                    pass
                self._http_resp = None
            if self.cap is not None:
                self.cap.release()
                self.cap = None


class CameraManager:
    '''Manages one or more named camera/video sources with single/multi mode awareness.'''

    def __init__(
        self,
        default_src: Union[str, Path] = "videos/test_video.mp4",
        start_immediately: bool = True,
        max_width: int = 1280,
    ) -> None:
        self._lock = threading.RLock()
        self._sources: Dict[str, VideoSourceStream] = {}
        self._meta: Dict[str, Dict[str, Any]] = {}
        self.active_name = "default"
        self.operation_mode = "single"
        self.max_width = int(max_width)
        self._start_immediately = bool(start_immediately)
        self._pending_src: Union[str, Path] = default_src

        if start_immediately:
            self._sources["default"] = VideoSourceStream(
                default_src,
                camera_id="default",
                max_width=self.max_width,
                target_fps=24.0,
            )

    def _ensure_default(self) -> VideoSourceStream:
        with self._lock:
            if self.active_name not in self._sources:
                if "default" in self._sources:
                    return self._sources["default"]
                self._sources[self.active_name] = VideoSourceStream(
                    self._pending_src,
                    camera_id=self.active_name,
                    max_width=self.max_width,
                    target_fps=24.0,
                )
            return self._sources[self.active_name]

    def sync_cameras(
        self,
        cameras: List[Dict[str, Any]],
        operation_mode: str = "single",
        active_camera_id: str = "default",
        start_immediately: Optional[bool] = None,
    ) -> None:
        with self._lock:
            self.operation_mode = "multi" if operation_mode == "multi" else "single"
            if start_immediately is not None:
                self._start_immediately = bool(start_immediately)

            valid_ids = [c["id"] for c in cameras if c.get("id")]
            if active_camera_id in valid_ids:
                self.active_name = active_camera_id
            elif valid_ids:
                self.active_name = valid_ids[0]

            new_meta: Dict[str, Dict[str, Any]] = {}
            for c in cameras:
                cid = c["id"]
                new_meta[cid] = dict(c)
                if not self._start_immediately:
                    continue

                resolved_src = resolve_camera_source(c.get("source", "test_video.mp4"))
                is_focused = cid == self.active_name
                enabled = bool(c.get("enabled", True))
                should_pause = (not enabled) or (self.operation_mode == "single" and not is_focused)
                target_fps = 24.0 if (self.operation_mode == "single" or is_focused) else 8.0
                cam_max_w = int(c.get("max_width") or self.max_width)
                src_label = c.get("source", "")
                if "://" not in str(src_label):
                    src_label = Path(str(src_label)).name

                if cid in self._sources:
                    stream = self._sources[cid]
                    stream.set_max_width(cam_max_w)
                    stream.set_target_fps(target_fps)
                    if str(stream.src) != str(resolved_src):
                        stream.set_source(resolved_src, source_id=src_label, loop=bool(c.get("loop", True)))
                    stream.set_paused(should_pause)
                else:
                    self._sources[cid] = VideoSourceStream(
                        resolved_src,
                        source_id=src_label,
                        camera_id=cid,
                        loop=bool(c.get("loop", True)),
                        max_width=cam_max_w,
                        target_fps=target_fps,
                        paused=should_pause,
                    )

            for cid in list(self._sources.keys()):
                if cid not in new_meta and cameras:
                    self._sources[cid].stop()
                    del self._sources[cid]

            self._meta = new_meta

    def add_source(self, name: str, src: Union[str, Path]) -> None:
        with self._lock:
            if name in self._sources:
                self._sources[name].set_source(src)
            else:
                self._sources[name] = VideoSourceStream(src, camera_id=name, max_width=self.max_width)

    def set_active(self, name: str) -> bool:
        with self._lock:
            if name in self._sources or name in self._meta:
                self.active_name = name
                if self._meta:
                    self.sync_cameras(list(self._meta.values()), self.operation_mode, self.active_name)
                return True
            return False

    def set_max_width(self, max_width: int) -> None:
        with self._lock:
            self.max_width = int(max_width)
            for stream in self._sources.values():
                stream.set_max_width(self.max_width)

    def get_camera_ids(self, enabled_only: bool = True) -> List[str]:
        with self._lock:
            if self._meta:
                if enabled_only:
                    return [cid for cid, m in self._meta.items() if m.get("enabled", True)]
                return list(self._meta.keys())
            return list(self._sources.keys()) or [self.active_name]

    def get_all_health(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            health: Dict[str, Dict[str, Any]] = {}
            ids = list(self._meta.keys()) or list(self._sources.keys())
            for cid in ids:
                meta = self._meta.get(cid, {})
                stream = self._sources.get(cid)
                h = stream.get_health() if stream is not None else {
                    "camera_id": cid,
                    "source_id": meta.get("source", ""),
                    "online": False,
                    "paused": True,
                    "capture_fps": 0.0,
                    "width": 0,
                    "height": 0,
                    "reconnects": 0,
                    "last_frame_age_sec": None,
                }
                h["name"] = meta.get("name", cid)
                h["station"] = meta.get("station", "Main Hall")
                h["enabled"] = bool(meta.get("enabled", True))
                health[cid] = h
            return health

    @property
    def src(self) -> Union[str, Path]:
        return self._ensure_default().src

    @property
    def source_id(self) -> str:
        return self._ensure_default().source_id

    def get_frame(self, name: Optional[str] = None) -> Optional[np.ndarray]:
        with self._lock:
            stream = self._sources.get(name or self.active_name)
            if stream is None and name is None:
                stream = self._ensure_default()
        return stream.get_frame() if stream is not None else None

    def get_frame_with_seq(self, name: Optional[str] = None) -> Tuple[Optional[np.ndarray], int]:
        with self._lock:
            stream = self._sources.get(name or self.active_name)
            if stream is None and name is None:
                stream = self._ensure_default()
        if stream is None:
            return None, -1
        return stream.get_frame_with_seq()

    def grab_one_frame(self, name: Optional[str] = None) -> Optional[np.ndarray]:
        '''On-demand single-frame grab for paused cameras (e.g. Calibration snapshot in single mode).'''
        target = name or self.active_name
        with self._lock:
            stream = self._sources.get(target)
            meta = self._meta.get(target, {})
            src = stream.src if stream is not None else resolve_camera_source(meta.get("source", "test_video.mp4"))
            max_w = stream.max_width if stream is not None else int(meta.get("max_width") or self.max_width)

        if stream is not None:
            cached = stream.get_frame()
            if cached is not None:
                return cached

        src_str = str(src)
        if src_str.lower().startswith(("http://", "https://")):
            return None

        cap = cv2.VideoCapture(src_str)
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if not cap.isOpened():
                return None
            ret, frame = cap.read()
            if not ret or frame is None:
                return None
            if max_w > 0 and frame.shape[1] > max_w:
                scale = max_w / float(frame.shape[1])
                nh = max(2, int(round(frame.shape[0] * scale)))
                frame = cv2.resize(frame, (max_w, nh), interpolation=cv2.INTER_AREA)
            return frame
        finally:
            cap.release()

    def set_source(self, new_src: Union[str, Path], name: Optional[str] = None, source_id: Optional[str] = None) -> None:
        with self._lock:
            target = name or self.active_name
            if target in self._sources:
                self._sources[target].set_source(new_src, source_id=source_id)
            else:
                self._sources[target] = VideoSourceStream(new_src, source_id=source_id, camera_id=target, max_width=self.max_width)
            if target in self._meta:
                self._meta[target]["source"] = str(new_src if "://" in str(new_src) else Path(str(new_src)).name)

    def stop_all(self) -> None:
        with self._lock:
            for stream in self._sources.values():
                stream.stop()
            self._sources.clear()
