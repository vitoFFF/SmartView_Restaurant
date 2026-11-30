from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Dict, Optional, Tuple, Union
from urllib.parse import urlsplit, urlunsplit

import cv2
import numpy as np
import requests
import urllib3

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
    """Background capture stream supporting MP4 files, RTSP, and HTTP/HTTPS MJPEG (Android IP Camera)."""

    def __init__(self, src: Union[str, Path], source_id: Optional[str] = None) -> None:
        self.src: Union[str, Path] = src
        self.source_id: str = source_id or (src.name if isinstance(src, Path) else str(src))
        self.running = True
        self.frame: Optional[np.ndarray] = None
        self.frame_seq: int = 0
        self._gen: int = 0
        self.lock = threading.Lock()
        self.cap: Optional[cv2.VideoCapture] = None
        self._http_resp: Optional[requests.Response] = None

        if not self.is_http_stream:
            self.cap = cv2.VideoCapture(str(src))

        self.thread = threading.Thread(target=self._update_loop, daemon=True, name="CameraCaptureThread")
        self.thread.start()

    @property
    def is_http_stream(self) -> bool:
        return isinstance(self.src, str) and self.src.lower().startswith(("http://", "https://"))

    @property
    def is_file_source(self) -> bool:
        return isinstance(self.src, Path) or (
            isinstance(self.src, str) and not self.src.lower().startswith(("rtsp://", "rtsps://", "http://", "https://"))
        )

    def _run_http_mjpeg(self, url: str, gen: int) -> None:
        candidates = [normalize_stream_url(url)]
        parts = urlsplit(candidates[0])
        if parts.path == "/video/mjpeg":
            candidates.append(urlunsplit(parts._replace(path="/stream")))

        for target in candidates:
            if not self.running or gen != self._gen:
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
                    if not self.running or gen != self._gen:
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
                            with self.lock:
                                self.frame = frame
                                self.frame_seq += 1
                return
            except Exception as exc:
                if gen == self._gen:
                    print(f"⚠️ [CameraStream] MJPEG connection retry ({target}): {exc.__class__.__name__}")
            finally:
                with self.lock:
                    if self._http_resp is resp:
                        self._http_resp = None
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass
        time.sleep(1.5)

    def _update_loop(self) -> None:
        while self.running:
            with self.lock:
                gen = self._gen
                is_http = self.is_http_stream
                src_val = str(self.src)
                cap = self.cap

            if is_http:
                self._run_http_mjpeg(src_val, gen)
                continue

            if cap is None or not cap.isOpened():
                time.sleep(0.1)
                continue

            ret, frame = cap.read()
            if not ret:
                if self.is_file_source:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    time.sleep(0.01)
                else:
                    time.sleep(0.05)
                continue

            with self.lock:
                if gen == self._gen:
                    self.frame = frame
                    self.frame_seq += 1
            time.sleep(0.033)

    def get_frame(self) -> Optional[np.ndarray]:
        with self.lock:
            return self.frame.copy() if self.frame is not None else None

    def get_frame_with_seq(self) -> Tuple[Optional[np.ndarray], int]:
        with self.lock:
            if self.frame is None:
                return None, self.frame_seq
            return self.frame.copy(), self.frame_seq

    def set_source(self, new_src: Union[str, Path], source_id: Optional[str] = None) -> None:
        with self.lock:
            self._gen += 1
            self.src = new_src
            self.source_id = source_id or (new_src.name if isinstance(new_src, Path) else str(new_src))
            if self._http_resp is not None:
                try:
                    self._http_resp.close()
                except Exception:
                    pass
                self._http_resp = None
            if self.cap is not None:
                self.cap.release()
                self.cap = None
            if not self.is_http_stream:
                self.cap = cv2.VideoCapture(str(new_src))
            self.frame = None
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
    """Manages one or more named camera/video sources with an active default source."""

    def __init__(self, default_src: Union[str, Path], start_immediately: bool = True) -> None:
        self._lock = threading.RLock()
        self._sources: Dict[str, VideoSourceStream] = {}
        self.active_name = "default"
        if start_immediately:
            self._sources["default"] = VideoSourceStream(default_src)
        else:
            self._pending_src: Union[str, Path] = default_src

    def _ensure_default(self) -> VideoSourceStream:
        with self._lock:
            if self.active_name not in self._sources:
                self._sources[self.active_name] = VideoSourceStream(getattr(self, "_pending_src", "videos/test_video.mp4"))
            return self._sources[self.active_name]

    def add_source(self, name: str, src: Union[str, Path]) -> None:
        with self._lock:
            if name in self._sources:
                self._sources[name].set_source(src)
            else:
                self._sources[name] = VideoSourceStream(src)

    def set_active(self, name: str) -> bool:
        with self._lock:
            if name in self._sources:
                self.active_name = name
                return True
            return False

    @property
    def src(self) -> Union[str, Path]:
        return self._ensure_default().src

    @property
    def source_id(self) -> str:
        return self._ensure_default().source_id

    def get_frame(self, name: Optional[str] = None) -> Optional[np.ndarray]:
        with self._lock:
            stream = self._sources.get(name or self.active_name) or self._ensure_default()
        return stream.get_frame()

    def get_frame_with_seq(self, name: Optional[str] = None) -> Tuple[Optional[np.ndarray], int]:
        with self._lock:
            stream = self._sources.get(name or self.active_name) or self._ensure_default()
        return stream.get_frame_with_seq()

    def set_source(self, new_src: Union[str, Path], name: Optional[str] = None, source_id: Optional[str] = None) -> None:
        with self._lock:
            target = name or self.active_name
            if target in self._sources:
                self._sources[target].set_source(new_src, source_id=source_id)
            else:
                self._sources[target] = VideoSourceStream(new_src, source_id=source_id)

    def stop_all(self) -> None:
        with self._lock:
            for stream in self._sources.values():
                stream.stop()
            self._sources.clear()
