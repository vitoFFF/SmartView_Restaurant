🍷 „Thirst & Empty-Glass Radar“ (ფულის მბეჭდავი AI), 
⌚ „Smartwatch / AirPods Whisper Mode“:
🖤 „Smart View Black Box“ (Hardware Appliance):  
☁️ „CEO Multi-Branch War Room“ (app.smartview.ge):
🤖 „Monday Morning AI CFO“ (ყოველკვირეული ფულის რეჩი):





# Smart View AI — Restaurant Spatial Vision & Waiter Intelligence Platform

> **LLM Context Document:** Keep this file synchronized with `backend/` and `frontend/`. It documents both **implemented architecture & invariants** (do not regress) and **next milestones**.

## Project Overview
An intelligent real-time multi-camera hospitality monitoring platform powered by Computer Vision, FastAPI, SQLite, and Ultralytics YOLO. Designed to run **5–10+ camera channels** smoothly on edge hardware (**NVIDIA GTX 1660 Ti, 6 GB VRAM**), it detects table occupancy, tracks patron dining SLAs, identifies customer summon gestures, confirms waiter service, logs session analytics, and routes real-time dispatches to staff via WebSockets, n8n/Telegram webhooks, and a dedicated mobile WebApp (`/waiter`).

---

## Core Tech Stack
- **Backend:** Python 3.12, FastAPI, Uvicorn, WebSockets, Shapely (`PreparedGeometry`), OpenCV, SQLite (`history/saloon.db`)
- **Vision Models:** Ultralytics YOLO (`models/yolo11m-waiter.pt` for Person & Waiter; optional YOLO11-pose / `.engine` TensorRT support)
- **Tracking:** Isolated per-camera `BOTSORT` / `BYTETracker` instances + `TrackIdNormalizer` (`1..49` compact IDs)
- **Automation & Integrations:** EventBus (`backend/core/event_bus.py`), `N8nListener`, Telegram Bot API / Webhooks
- **Frontend:** Vanilla JS (`frontend/shared.js`, `frontend/index.html`, `frontend/waiter_app.html`), Quiet Luxury CSS (`frontend/luxury.css`), Tailwind CSS, Google Fonts (`Noto Sans Georgian`, `Plus Jakarta Sans`, `JetBrains Mono`)

---

## Implemented Architecture & Domain Rules

### 1. Multi-Camera Pipeline & GTX 1660 Ti (6 GB VRAM) Scaling
- **Camera Registry (`backend/cameras.json` + `/api/cameras` CRUD):** Supports 7+ named cameras (`id`, `name`, `station`, `source` for MP4, RTSP sub-streams, or HTTP/HTTPS MJPEG Android cameras, `enabled`, `loop`, `max_width`).
- **Stream Hardening (`backend/core/camera.py`):** Per-camera `VideoSourceStream` with `CAP_PROP_BUFFERSIZE = 1`, RTSP timeouts, exponential-backoff reconnect, wall-clock MP4 pacing, and `grab_one_frame()` on-demand snapshot grab for paused cameras during Calibration.
- **Single Shared YOLO Model + Isolated Trackers (`backend/vision/engine.py`):**
  - Keeps **ONE** shared YOLO model in VRAM; runs batched `model.predict(..., quantize=16 if use_half else None)`.
  - **CRITICAL:** Never use `model.track(..., persist=True)` across alternating cameras on one `YOLO` instance (corrupts track IDs across rooms), and never pass deprecated `half=` in Ultralytics 8.4+ (use `quantize=16` / `None` / `32`).
  - Compiles per-camera Shapely `PreparedGeometry` zones (`_seating_zones_by_cam`, `_waiter_zones_by_cam`).
- **Dual-Mode GPU Worker (`backend/core/worker.py`):**
  - `single` mode: Dedicated zero-batch fast path on `active_camera_id` (15 FPS Eco/Balanced, 24 FPS Rush); pauses all other streams (`cap.release()`) and calls `torch.cuda.empty_cache()` when transitioning `multi → single`.
  - `multi` mode: Dynamic micro-batching (`max_batch_size`) with focus-boost, eco-idle throttling (`empty_frames_streak >= 10`), optional motion-gate frame skipping, optional table ROI auto-crop, and `PERFORMANCE_PRESETS` (`eco`, `balanced`, `rush`).
  - Server-side face privacy blur (`_apply_privacy_blur`) applied prior to JPEG encoding; annotated OpenCV frame rendering happens lazily only when raw-annotated viewers connect.

### 2. Camera-Scoped 1-Step Smart Zone Calibration
- Evolved from the original 3-step manual wizard into **1-Step Smart Auto-Ring Calibration** (`TablesRepository` + `generate_auto_rings()` in `backend/storage/tables_repo.py`):
  - Operator outlines only the **Tabletop Surface** (`surface_polygon`, min 3 points); Shapely automatically expands clamped `[0, 1]` **Seating Area** (`detection_polygon`) and **Waiter Service Zone** (`waiter_polygon`) via sliders (`seating_pad`, `waiter_pad`), with manual vertex drag & layer override tabs preserved.
  - **Camera Scoping:** Every table has `camera_id` (default `"default"` for backward compatibility with `backend/tables_config.json`), `station`, and `capacity`. Calibration includes `#calibCameraSelect` to snapshot, view, edit, and save only tables belonging to the selected camera without overwriting other rooms.

### 3. Seating Detection, Hysteresis & SLA Guards (`backend/domain/state_machine.py`)
- Differentiates walking/standing passersby from seated guests using aspect ratio + optional COCO hip/knee pose compression + consecutive-frame hysteresis:
  - Seated patron: `height / width < 1.38` (`SEATED_ASPECT_RATIO_MAX`) or pose hip-to-knee span `< 0.22 * box_h` (`SEATED_CONSECUTIVE_FRAMES = 8`, `SEATED_MAX_SCORE = 12`).
  - Walking / standing: `height / width >= 1.55` (`WALKING_ASPECT_RATIO_MIN`) decays score (`-2`) and never triggers false seating.
  - Absence & count smoothing: `SEATED_ABSENCE_GRACE_SEC = 5.0s`, `COUNT_STABILITY_SEC = 2.5s`.
- **Lifecycle:** `FREE → Debouncing (debounce_seated) → OCCUPIED → NEEDS_CLEANING → FREE`.
  - Default `min_dining_sec = 30.0s` prevents short false seatings from entering `NEEDS_CLEANING` or logging fake sessions to SQLite.
  - Venue Profiles (`VENUE_PRESETS` in `backend/config.py`): `fine_dining`, `bistro` (default), `high_turnover`, plus `alert_threshold_sec = 90.0s` greeting SLA timer.

### 4. Waiter Recognition Engine & Stationary Confirmation
- Dual-engine switch in settings (`waiter_detection_mode`):
  - `ai_model`: Uses custom `yolo11m-waiter.pt` (with person-box IoU `>= 0.5` overlap guard) + `waiter_polygon` foot containment (`norm_feet`), requiring `min_waiter_dwell` + stationary feet check (`WAITER_STATIONARY_DISP_MAX = 0.08` over `1.0s`, `WAITER_ZONE_GRACE_SEC = 2.0s`) so a waiter merely walking past doesn't clear the SLA.
  - `heuristic`: Uses geometric rules (`standing_aspect_ratio = 1.65`, `min_standing_ratio = 0.80`, `kitchen_absence_sec = 15.0s`).

### 5. Patron Gesture Summoning Safeguards (`backend/vision/gesture.py`)
- Hybrid Pose Keypoints (`pose_only` / `auto`) + Dynamic BBox Expansion (`bbox_only` / `auto`), isolated per `(camera_id, track_id)` key.
- Sustained hold requirement: `gesture_hold_sec = 2.2s` while seated at an `OCCUPIED` table.
- **Tabletop Reach Suppression:** Inward horizontal movement toward the `surface_polygon` center is treated as eating/reaching and rejected; valid hand summons must rise cleanly above baseline (`>= 0.15 * baseline_h`).

### 6. Quiet Luxury UI, Bilingual Localization & View-Driven Optimization (`frontend/`)
- **Typography & Themes:** `Noto Sans Georgian` (default `ge` / `ka`) + English (`en`), Dark & Light themes via CSS tokens in `frontend/luxury.css` and `window.Saloon` in `frontend/shared.js`.
- **3 View Modes (Bypassing Browser 6-Connection HTTP/1.1 Limit):**
  1. `🌐 მთელი დარბაზი` (**Multi-Cam Matrix**): Zero MJPEG streams; uses preloaded 1.3 FPS `/api/snapshot?camera_id=...&thumb=1` thumbnails, occupancy/FPS pills, and pulsing amber/rose alert borders. Clicking any room card zooms into Live Focus.
  2. `ცოცხალი ხედი` (**Live Focus**): At most **1** `/video_feed?camera_id=...&raw=1` MJPEG stream + HiDPI Canvas vector overlay (`drawLuxuryBrackets` dual-stroke contrast reticles & obsidian ID pills), clickable table popover, and icon-only Trackers & Privacy Blur toggles.
  3. `2D გეგმა` (**2D Floorplan**): Live architectural floorplan powered by `/ws` + active room snapshot backdrop.
- **Smart View-Driven Optimization (`autoSingleInLive`):** Entering `ცოცხალი ხედი` or `2D გეგმა` atomically switches backend `operation_mode` to `single` (pausing unused decoders & freeing VRAM); entering `🌐 მთელი დარბაზი` wakes all channels (`multi`). Configurable in Settings.
- **Scalable Right Panel (`მაგიდები`):** Priority-floats `CALL_SERVER` → `OVERDUE SLA` → `NEEDS_CLEANING` → `Seating` → `Occupied` → `Free`, with `All` / `This Room` / `Attention` / `Station` filter chips and click-to-focus camera switching, plus visual Activity timeline & SQLite Analytics modal.

### 7. Mobile-First Waiter Companion App (`/waiter`)
- Served at `/waiter` (`frontend/waiter_app.html`), synced over `ws://${location.host}/ws`.
- Station filtering across all cameras (`station` metadata preserved on every table), hardware haptic vibration (`navigator.vibrate`), Web Audio API chime, snapshot preview, and interactive actions (`⚡ მივდივარ!` / `acknowledge`, `მზადაა ✓` / `clean`).

---

## Critical Engineering Invariants (For Future Edits)
1. **Never mount multiple `/video_feed` MJPEG tags simultaneously** — keep max 1 in Live Focus and swap `liveStream.src` to a 1×1 blank GIF when entering Matrix/2D Floorplan.
2. **Never cross-contaminate cameras** — keep trackers, `TrackIdNormalizer`, `CallServerGestureEngine` keys, `tables_config.json` filtering, and Canvas overlays strictly scoped by `camera_id`.
3. **Cache-bust & validate frontend changes** — bump `?v=N` on `luxury.css` and `shared.js` in both `index.html` and `waiter_app.html`, and verify inline JS with `node --check`.
4. **Preserve working hospitality UX** — maintain Quiet Luxury styling, Georgian/English i18n parity, Venue Presets, seated hysteresis, and `/waiter` station sync.

---

## Next Milestones (Roadmap)
- **Multimodal n8n AI Vision Enrichment:** Send table crop frames (`extract_table_crop`) from `N8nListener` to a Vision LLM agent (GPT-4o / Claude) to detect payment/check intent, empty drinks, and forgotten items on vacated tables.
- **Production RTSP Deployment & TensorRT Export:** Wire real 720p @ 10–15 FPS RTSP sub-streams into `backend/cameras.json` and export FP16 dynamic-batch TensorRT `.engine` for peak GTX 1660 Ti throughput.
- **Automated Regression Suite:** Add `pytest` tests covering `TableStateManager` hysteresis/SLA transitions, `process_batch` multi-camera tracker isolation, and `TablesRepository` schema compatibility.