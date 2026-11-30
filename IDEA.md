# Saloon AI — Restaurant Spatial Vision & Waiter Intelligence Platform

## Project Overview
An intelligent real-time restaurant monitoring platform powered by Computer Vision, FastAPI, and Ultralytics YOLO. It detects table occupancy, tracks patron dining SLAs, identifies customer summon gestures, recognizes waiters, and routes real-time dispatches to staff via WebSockets, Telegram, and a dedicated mobile WebApp.

## Core Tech Stack
- **Backend**: Python 3.12, FastAPI, Uvicorn, WebSockets, Shapely (polygons), OpenCV
- **Vision Models**: Ultralytics YOLO (custom `yolo11m-waiter.pt` for Waiter & Person, YOLO11-pose for gesture keypoints)
- **Tracking**: ByteTrack / BoT-SORT
- **Automation & Integrations**: n8n workflows, Telegram Bot API, Webhooks
- **Frontend**: Vanilla JS, HTML5, Tailwind CSS, Google Fonts (`Noto Sans Georgian`)

## Key Architecture & Immediate Refactoring Tasks

1. **3-Step Zone Calibration Wizard**:
   - Upgrade table configuration from 2 steps to 3 steps: 
     1) Seating Area (`detection_polygon`), 
     2) Tabletop Surface (`surface_polygon`), 
     3) Waiter Service Zone (`waiter_polygon`).
   - Maintain strict backward compatibility with existing saved zones in `backend/tables_config.json`.

2. **Seating Detection & Aspect-Ratio Guard (Fix False Seating)**:
   - Differentiate standing/walking people from seated guests using Bounding Box Aspect Ratio:
     * Seated patron: `height / width < 1.38` (consecutive frames required).
     * Walking / standing: `height / width >= 1.55` (never increments guest count or triggers seating).
   - Set seating debounce to `10.0s`.
   - Add a 30.0s minimum meal duration guard before a table can transition to `NEEDS_CLEANING`.

3. **Waiter Recognition Engine & Timing**:
   - Default waiter interaction dwell time: `3.0s`.
   - Dual-engine switch in settings:
     * `ai_model`: Uses custom `yolo11m-waiter.pt` (Class 1 = waiter).
     * `heuristic`: Uses geometric rules (aspect ratio >= 1.65, 3s standing, 15s absence window).

4. **Patron Gesture Summoning Safeguards (Fix False Alarms)**:
   - Preserve both Pose Keypoints and Dynamic BBox Expansion algorithms.
   - Raise gesture hold duration to `2.2s`.
   - Add Tabletop Reach Suppression: Inward horizontal movement toward the tabletop center indicates eating/reaching and is rejected. Valid hand summons must extend into open vertical space.

5. **Georgian Localization & Settings Panel Redesign**:
   - Apply `Noto Sans Georgian` typography across all interfaces.
   - Fully localize dashboard and cards into clean Georgian.
   - Expose clean mathematical controls in the settings modal.

6. **Mobile-First Waiter Companion App (`/waiter`)**:
   - Serve standalone `frontend/waiter_app.html` via FastAPI at `/waiter`.
   - Real-time WebSocket synchronization (`ws://${location.host}/ws`).
   - Hardware haptic vibration (`navigator.vibrate`) and Web Audio API chime on new alerts.
   - Interactive table claiming ("⚡ მივდივარ!") and table clearing ("მზადაა ✓").

7. **Multimodal n8n AI Vision Integration**:
   - Enrich table crop alerts with an LLM Vision agent (GPT-4o / Claude 3.5 Sonnet) to detect payment intent, empty drink levels, and forgotten items.
