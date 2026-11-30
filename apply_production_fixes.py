from __future__ import annotations

import argparse
import ast
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Tuple


ROOT = Path(__file__).resolve().parent


def read_text_preserve_eol(path: Path) -> Tuple[str, str, bool]:
    raw = path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    if has_bom:
        raw = raw[3:]
    eol = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8").replace("\r\n", "\n")
    return text, eol, has_bom


def write_text_preserve_eol(path: Path, text: str, eol: str, has_bom: bool) -> None:
    normalized = text.replace("\r\n", "\n")
    if eol == "\r\n":
        normalized = normalized.replace("\n", "\r\n")
    data = normalized.encode("utf-8")
    if has_bom:
        data = b"\xef\xbb\xbf" + data
    path.write_bytes(data)


def validate_python_text(text: str, rel_path: str) -> None:
    try:
        ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        raise RuntimeError(f"AST validation failed for {rel_path}: {exc}") from exc


def validate_html_inline_scripts(text: str, rel_path: str) -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        return
    scripts = re.findall(
        r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    for idx, code in enumerate(scripts):
        if not code.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(code)
            tmp_path = Path(tf.name)
        try:
            proc = subprocess.run(
                [node_bin, "--check", str(tmp_path)],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"JS syntax check failed in {rel_path} (script #{idx + 1}):\n{proc.stderr.strip()}"
                )
        finally:
            tmp_path.unlink(missing_ok=True)


def patch_state_machine(text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    updated = text

    # 1. Fix people_count smoothing overwrite at the end of OCCUPIED branch
    smooth_pattern = re.compile(
        r'(?P<ind>[ \t]+)t\["people_count"\] = len\(t\["seated_track_ids"\]\)\n'
        r'(?P=ind)t\["max_guests_recorded"\] = max\(t\["max_guests_recorded"\], t\["people_count"\]\)\n'
        r'(?=\n[ \t]+else:\n[ \t]+t\["first_seen_seated"\] = None)'
    )
    smooth_matches = list(smooth_pattern.finditer(updated))
    if len(smooth_matches) == 1:
        updated = smooth_pattern.sub(
            r'\g<ind>t["people_count"] = int(t.get("displayed_people_count", 0))\n'
            r'\g<ind>t["max_guests_recorded"] = max(t["max_guests_recorded"], t["people_count"])\n',
            updated,
            count=1,
        )
        notes.append("Fixed people_count smoothing overwrite in OCCUPIED state")
    elif 'int(t.get("displayed_people_count", 0))' in updated:
        notes.append("SKIP smoothing fix (already applied)")
    else:
        raise RuntimeError("Could not locate OCCUPIED people_count overwrite block in state_machine.py")

    # 2. Offload SQLite writes to a FIFO single-thread queue outside self.lock
    if "_enqueue_db" not in updated:
        if "import queue\n" not in updated:
            target_imp = "import threading\nimport time\n"
            if target_imp not in updated:
                raise RuntimeError("Expected imports not found in state_machine.py")
            updated = updated.replace(target_imp, "import queue\nimport threading\nimport time\n", 1)

        init_target = (
            "        self.event_bus = event_bus\n"
            "        self.db = db if db is not None else history_db\n"
            "        self.tables: Dict[str, Dict[str, Any]] = {}\n"
            "        self.events_queue: deque = deque(maxlen=200)\n"
        )
        if init_target not in updated:
            raise RuntimeError("Expected __init__ tail not found in state_machine.py")
        init_replacement = (
            init_target
            + "        self._db_queue: queue.Queue = queue.Queue()\n"
            + "        self._db_thread = threading.Thread(\n"
            + '            target=self._db_worker_loop,\n'
            + '            name="saloon_db_writer",\n'
            + "            daemon=True,\n"
            + "        )\n"
            + "        self._db_thread.start()\n"
        )
        updated = updated.replace(init_target, init_replacement, 1)

        emit_target = "    def _emit(self, event: Any) -> None:\n"
        if emit_target not in updated:
            raise RuntimeError("Expected _emit method not found in state_machine.py")
        db_methods = (
            "    def _db_worker_loop(self) -> None:\n"
            "        while True:\n"
            "            item = self._db_queue.get()\n"
            "            if item is None:\n"
            "                self._db_queue.task_done()\n"
            "                break\n"
            "            fn, args = item\n"
            "            try:\n"
            "                fn(*args)\n"
            "            except Exception as e:\n"
            '                print(f"⚠️ [TableStateManager DB] Async write failed: {e}")\n'
            "            finally:\n"
            "                self._db_queue.task_done()\n\n"
            "    def _enqueue_db(self, fn: Any, *args: Any) -> None:\n"
            "        if self.db is None:\n"
            "            return\n"
            "        self._db_queue.put((fn, args))\n\n"
            "    def flush_db(self, timeout: Optional[float] = None) -> None:\n"
            "        if timeout is None:\n"
            "            self._db_queue.join()\n"
            "            return\n"
            "        deadline = time.monotonic() + max(0.0, timeout)\n"
            "        while self._db_queue.unfinished_tasks > 0 and time.monotonic() < deadline:\n"
            "            time.sleep(0.01)\n\n"
        )
        updated = updated.replace(emit_target, db_methods + emit_target, 1)

        reset_delay_call = "self.db.update_reset_delay(table_id, reset_delay)"
        if updated.count(reset_delay_call) != 2:
            raise RuntimeError("Expected 2 update_reset_delay calls in state_machine.py")
        updated = updated.replace(
            reset_delay_call,
            "self._enqueue_db(self.db.update_reset_delay, table_id, reset_delay)",
        )

        log_pattern = re.compile(r"(?P<ind1>[ \t]+)self\.db\.log_session\(\n(?P<ind2>[ \t]+)\{")
        if len(list(log_pattern.finditer(updated))) != 1:
            raise RuntimeError("Expected 1 log_session call in state_machine.py")
        updated = log_pattern.sub(
            r"\g<ind1>self._enqueue_db(\n\g<ind2>self.db.log_session,\n\g<ind2>{",
            updated,
            count=1,
        )
        notes.append("Moved SQLite writes to non-blocking FIFO queue outside lock")
    else:
        notes.append("SKIP async DB queue (already applied)")

    return updated, notes


def patch_config(text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    updated = text

    old_paths = (
        'MODELS_DIR = Path("models")\n'
        'VIDEOS_DIR = Path("videos")\n'
        'HISTORY_DIR = Path("history")\n'
    )
    new_paths = (
        'MODELS_DIR = ROOT_DIR / "models"\n'
        'VIDEOS_DIR = ROOT_DIR / "videos"\n'
        'HISTORY_DIR = ROOT_DIR / "history"\n'
    )

    if old_paths in updated:
        updated = updated.replace(old_paths, new_paths, 1)
        notes.append("Anchored MODELS_DIR, VIDEOS_DIR, HISTORY_DIR to ROOT_DIR")
    elif new_paths in updated:
        notes.append("SKIP ROOT_DIR paths (already applied)")
    else:
        raise RuntimeError("Expected directory constants not found in backend/config.py")

    return updated, notes


def patch_n8n_listener(text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    updated = text

    old_clean = (
        '    def _on_table_needs_cleaning(self, event: TableNeedsCleaning) -> None:\n'
        '        tbl = self._find_table(event.table_id) or {}\n'
        '        self.dispatch_alert_async(\n'
        '            event="NEEDS_CLEANING",\n'
        '            table_id=event.table_id,\n'
        '            table_name=event.table_name,\n'
        '            message=f"🧹 {event.table_name}: Guests vacated. Table needs busboy reset.",\n'
        '            elapsed_seconds=0,\n'
        '            people_count=0,\n'
        '            camera_id=str(tbl.get("camera_id") or "default"),\n'
        '            station=str(tbl.get("station") or "Main Hall"),\n'
        '        )\n'
    )
    new_clean = (
        '    def _on_table_needs_cleaning(self, event: TableNeedsCleaning) -> None:\n'
        '        full_b64, crop_b64, cid, station = self._capture_snapshots(event.table_id)\n'
        '        self.dispatch_alert_async(\n'
        '            event="NEEDS_CLEANING",\n'
        '            table_id=event.table_id,\n'
        '            table_name=event.table_name,\n'
        '            message=f"🧹 {event.table_name}: Guests vacated. Table needs busboy reset.",\n'
        '            elapsed_seconds=0,\n'
        '            people_count=0,\n'
        '            full_image_base64=full_b64,\n'
        '            crop_image_base64=crop_b64,\n'
        '            camera_id=cid,\n'
        '            station=station,\n'
        '        )\n'
    )

    if old_clean in updated:
        updated = updated.replace(old_clean, new_clean, 1)
        notes.append("Added table snapshot crop capture to _on_table_needs_cleaning")
    elif "full_b64, crop_b64, cid, station = self._capture_snapshots(event.table_id)" in updated and "NEEDS_CLEANING" in updated:
        notes.append("SKIP cleaning snapshot capture (already applied)")
    else:
        raise RuntimeError("Expected _on_table_needs_cleaning block not found in n8n_listener.py")

    old_prune = (
        "            self._last_dispatch[cooldown_key] = now\n"
        "            current_url = self.webhook_url\n"
    )
    new_prune = (
        "            self._last_dispatch[cooldown_key] = now\n"
        "            if len(self._last_dispatch) > 512:\n"
        "                cutoff = now - max(self.cooldown_sec * 4.0, 300.0)\n"
        "                self._last_dispatch = {k: v for k, v in self._last_dispatch.items() if v >= cutoff}\n"
        "            current_url = self.webhook_url\n"
    )
    if "len(self._last_dispatch) > 512" in updated:
        notes.append("SKIP dispatch cache pruning (already applied)")
    elif old_prune in updated:
        updated = updated.replace(old_prune, new_prune, 1)
        notes.append("Added bounded pruning for _last_dispatch cooldown cache")
    else:
        raise RuntimeError("Expected _last_dispatch block not found in n8n_listener.py")

    return updated, notes


def patch_waiter_app(text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    updated = text

    old_enrich = (
        "    function enrichedTables() {\n"
        "      return state.tables.map(function (tbl) {\n"
        "        var meta = state.metaById[tbl.id] || {};\n"
        "        return Object.assign({}, tbl, {\n"
        "          station: meta.station || 'Main Hall',\n"
        "          capacity: Number(meta.capacity) || 4\n"
        "        });\n"
        "      }).filter(function (tbl) {"
    )
    new_enrich = (
        "    function enrichedTables() {\n"
        "      return state.tables.map(function (tbl) {\n"
        "        var meta = state.metaById[tbl.id] || {};\n"
        "        return Object.assign({}, tbl, {\n"
        "          camera_id: tbl.camera_id || meta.camera_id || 'default',\n"
        "          station: meta.station || tbl.station || 'Main Hall',\n"
        "          capacity: Number(meta.capacity) || 4\n"
        "        });\n"
        "      }).filter(function (tbl) {"
    )
    if "camera_id: tbl.camera_id || meta.camera_id || 'default'" in updated:
        notes.append("SKIP enrichedTables camera_id (already applied)")
    elif old_enrich in updated:
        updated = updated.replace(old_enrich, new_enrich, 1)
        notes.append("Preserved camera_id in waiter_app enrichedTables()")
    else:
        raise RuntimeError("Expected enrichedTables block not found in waiter_app.html")

    old_snap = """<img src="/api/snapshot?t=' + Date.now() + '" """
    new_snap = """<img src="/api/snapshot?camera_id=' + encodeURIComponent(tbl.camera_id || 'default') + '&t=' + Date.now() + '" """
    if "encodeURIComponent(tbl.camera_id || 'default')" in updated:
        notes.append("SKIP snapshot camera_id param (already applied)")
    elif old_snap in updated:
        updated = updated.replace(old_snap, new_snap, 1)
        notes.append("Scoped waiter snapshot preview to table camera_id")
    else:
        raise RuntimeError("Expected snapshot <img> not found in waiter_app.html")

    old_ws_meta = (
        "        if (data.overlay && Array.isArray(data.overlay.table_polygons)) {\n"
        "          data.overlay.table_polygons.forEach(function (t) { state.metaById[t.id] = t; });\n"
        "          renderStationFilter();\n"
        "        }"
    )
    new_ws_meta = (
        "        var metaUpdated = false;\n"
        "        if (data.overlay && Array.isArray(data.overlay.table_polygons)) {\n"
        "          data.overlay.table_polygons.forEach(function (t) { state.metaById[t.id] = t; });\n"
        "          metaUpdated = true;\n"
        "        }\n"
        "        if (data.overlays_by_camera) {\n"
        "          Object.keys(data.overlays_by_camera).forEach(function (cid) {\n"
        "            var ov = data.overlays_by_camera[cid];\n"
        "            if (ov && Array.isArray(ov.table_polygons)) {\n"
        "              ov.table_polygons.forEach(function (t) { state.metaById[t.id] = t; });\n"
        "              metaUpdated = true;\n"
        "            }\n"
        "          });\n"
        "        }\n"
        "        if (metaUpdated) renderStationFilter();"
    )
    if "data.overlays_by_camera" in updated:
        notes.append("SKIP multi-cam overlay sync (already applied)")
    elif old_ws_meta in updated:
        updated = updated.replace(old_ws_meta, new_ws_meta, 1)
        notes.append("Added overlays_by_camera metadata sync in waiter_app.html")
    else:
        raise RuntimeError("Expected WS overlay block not found in waiter_app.html")

    return updated, notes


def patch_index_html(text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    updated = text

    if "overlayAnimUntil" in updated:
        notes.append("SKIP overlay loop throttle (already applied)")
        return updated, notes

    old_var = "    var animLoopStarted = false;\n"
    new_var = "    var animLoopStarted = false;\n    var overlayAnimUntil = 0;\n"
    if old_var not in updated:
        raise RuntimeError("Expected animLoopStarted declaration not found in index.html")
    updated = updated.replace(old_var, new_var, 1)

    old_loop = (
        "    function startOverlayLoop() {\n"
        "      if (animLoopStarted) return;\n"
        "      animLoopStarted = true;\n"
        "      (function tick() {\n"
        "        if (state.tab === 'dashboard' && state.floorView === 'live' && state.showTrackers && !state.annotatedStream) {\n"
        "          drawLiveOverlay();\n"
        "        }\n"
        "        requestAnimationFrame(tick);\n"
        "      })();\n"
        "    }"
    )
    new_loop = (
        "    function startOverlayLoop() {\n"
        "      if (animLoopStarted) return;\n"
        "      animLoopStarted = true;\n"
        "      var lastDrawTs = 0;\n"
        "      (function tick(now) {\n"
        "        var ts = now || performance.now();\n"
        "        if (\n"
        "          !document.hidden &&\n"
        "          state.tab === 'dashboard' &&\n"
        "          state.floorView === 'live' &&\n"
        "          state.showTrackers &&\n"
        "          !state.annotatedStream &&\n"
        "          ts <= overlayAnimUntil &&\n"
        "          (ts - lastDrawTs) >= 32\n"
        "        ) {\n"
        "          lastDrawTs = ts;\n"
        "          drawLiveOverlay();\n"
        "        }\n"
        "        requestAnimationFrame(tick);\n"
        "      })();\n"
        "    }"
    )
    if old_loop not in updated:
        raise RuntimeError("Expected startOverlayLoop() not found in index.html")
    updated = updated.replace(old_loop, new_loop, 1)

    old_toggle = (
        "    window.toggleTrackers = function () {\n"
        "      state.showTrackers = !state.showTrackers;\n"
        "      localStorage.setItem('saloon_trackers', state.showTrackers ? 'true' : 'false');\n"
        "      syncTrackersUi();\n"
        "      drawLiveOverlay();\n"
        "    };"
    )
    new_toggle = (
        "    window.toggleTrackers = function () {\n"
        "      state.showTrackers = !state.showTrackers;\n"
        "      localStorage.setItem('saloon_trackers', state.showTrackers ? 'true' : 'false');\n"
        "      overlayAnimUntil = performance.now() + 260;\n"
        "      syncTrackersUi();\n"
        "      drawLiveOverlay();\n"
        "    };"
    )
    if old_toggle not in updated:
        raise RuntimeError("Expected toggleTrackers() not found in index.html")
    updated = updated.replace(old_toggle, new_toggle, 1)

    ws_pat = re.compile(
        r"(S\.connectWS\(function\s*\(data\)\s*\{\s*\n(?P<ind>[ \t]+)state\.tables\s*=\s*data\.tables\s*\|\|\s*\[\];[ \t]*\n)"
    )
    if len(list(ws_pat.finditer(updated))) != 1:
        raise RuntimeError("Expected S.connectWS block not found in index.html")
    updated = ws_pat.sub(
        r"\g<1>\g<ind>overlayAnimUntil = performance.now() + 260;\n",
        updated,
        count=1,
    )

    notes.append("Throttled idle/hidden Canvas redraws in startOverlayLoop()")
    return updated, notes


def main() -> int:
    parser = argparse.ArgumentParser(description="Safe auto-patcher for Smart View (R_AI)")
    parser.add_argument("--dry-run", action="store_true", help="Validate patches without writing files")
    args = parser.parse_args()

    targets: List[Tuple[str, Callable[[str], Tuple[str, List[str]]], str]] = [
        ("backend/domain/state_machine.py", patch_state_machine, "py"),
        ("backend/config.py", patch_config, "py"),
        ("backend/integrations/n8n_listener.py", patch_n8n_listener, "py"),
        ("frontend/waiter_app.html", patch_waiter_app, "html"),
        ("frontend/index.html", patch_index_html, "html"),
    ]

    prepared = []
    for rel, patcher, kind in targets:
        path = ROOT / rel
        if not path.is_file():
            raise FileNotFoundError(f"Missing target file: {path}")
        orig_text, eol, has_bom = read_text_preserve_eol(path)
        new_text, notes = patcher(orig_text)
        if kind == "py":
            validate_python_text(new_text, rel)
        else:
            validate_html_inline_scripts(new_text, rel)
        prepared.append((rel, path, orig_text, new_text, eol, has_bom, kind, notes))

    if args.dry_run:
        print("DRY RUN — all patches validated cleanly:\n")
        for rel, _, orig_text, new_text, _, _, _, notes in prepared:
            changed = orig_text != new_text
            print(f"[{'MODIFY' if changed else 'UNCHANGED'}] {rel}")
            for n in notes:
                print(f"   - {n}")
        return 0

    backup_root = ROOT / ".patch_backups" / datetime.now().strftime("%Y%m%d_%H%M%S")
    written: List[Tuple[Path, Path]] = []

    try:
        for rel, path, orig_text, new_text, eol, has_bom, kind, notes in prepared:
            if orig_text == new_text:
                print(f"[OK] {rel}")
                for n in notes:
                    print(f"   - {n}")
                continue

            bak_path = backup_root / rel
            bak_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, bak_path)
            written.append((path, bak_path))

            write_text_preserve_eol(path, new_text, eol, has_bom)
            if kind == "py":
                py_compile.compile(str(path), doraise=True)

            print(f"[PATCHED] {rel}")
            for n in notes:
                print(f"   - {n}")

        if written:
            print(f"\nDone! Backups saved to: {backup_root}")
        else:
            print("\nEverything was already up to date — no files modified.")
        return 0

    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        for path, bak_path in written:
            if bak_path.exists():
                shutil.copy2(bak_path, path)
                print(f"Rolled back: {path}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())