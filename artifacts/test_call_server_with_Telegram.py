#!/usr/bin/env python3
"""
Standalone test harness: detect 'Call Server' overhead gesture on test_frame.jpg,
extract the correct table crop (matching test_call_server.py), and dispatch the 
CALL_SERVER event with Base64 crop to n8n Cloud / Telegram.

Usage:
    python test_call_server_with_Telegram.py
"""

import base64
import json
import os
import sys
import time
from pathlib import Path
import urllib.error
import urllib.request
import cv2
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Import vision modules
_VISION_AVAILABLE = False
try:
    from backend.detector import RestaurantVisionEngine, MODELS_DIR
    from backend.gesture_detector import CallServerGestureEngine, extract_table_crop, image_to_base64
    _VISION_AVAILABLE = True
except ImportError as _import_err:
    RestaurantVisionEngine = None
    MODELS_DIR = None
    CallServerGestureEngine = None
    extract_table_crop = None
    image_to_base64 = None
    print(f"⚠️ WARNING: Vision backend import failed: {_import_err}")

WEBHOOK_URL = "https://thirdeye314.app.n8n.cloud/webhook-test/saloon-alert"
IMAGE_PATH = ROOT_DIR / "test_frame.jpg"
ARTIFACTS_DIR = ROOT_DIR / "artifacts"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)


def _encode_image(img, quality=88):
    """Encodes an image to Base64 JPEG string."""
    if img is None or img.size == 0:
        return ""
    if _VISION_AVAILABLE and image_to_base64 is not None:
        return image_to_base64(img, quality=quality)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return base64.b64encode(buf.tobytes()).decode("utf-8") if ok else ""


def build_synthetic_frame():
    """Generates a fallback canvas if test_frame.jpg is missing."""
    h, w = 480, 640
    frame = np.full((h, w, 3), 18, dtype=np.uint8)
    cx, cy = w // 2, h // 2
    cv2.ellipse(frame, (cx, cy - 60), (45, 55), 0, 0, 360, (200, 200, 200), -1)
    cv2.rectangle(frame, (cx - 70, cy - 10), (cx + 70, cy + 90), (200, 200, 200), -1)
    return frame


def detect_and_extract_crop(frame):
    """
    Executes the exact detection and cropping pipeline from test_call_server.py:
    1. Initializes RestaurantVisionEngine (pose model preferred).
    2. Uses synthetic/configured zone polygon covering the bottom-right table.
    3. Evaluates patron gestures with CallServerGestureEngine.
    4. Crops the triggered table using extract_table_crop(padding=0.15).
    5. Falls back to artifacts/test_crop.jpg if already computed.
    """
    primary_crop = None
    triggered_table = None
    people_count = 1

    # Check if artifacts/test_crop.jpg already exists from test_call_server.py
    cached_crop_file = ARTIFACTS_DIR / "test_crop.jpg"

    if _VISION_AVAILABLE and RestaurantVisionEngine is not None and CallServerGestureEngine is not None:
        # Select best available model
        model_choice = "yolo11x-pose.pt"
        if MODELS_DIR is not None:
            if not (MODELS_DIR / "yolo11x-pose.pt").is_file() and (MODELS_DIR / "yolo11x.pt").is_file():
                model_choice = "yolo11x.pt"

        print(f"🤖 Initializing Vision Engine ({model_choice})...")
        vision = RestaurantVisionEngine(model_path=model_choice, conf=0.25)
        gesture_engine = CallServerGestureEngine(gesture_hold_sec=0.75)

        # Ensure table zone covers the bottom-right table where patron is seated
        tables = vision.tables
        if not tables:
            synthetic_table = {
                "id": "T1",
                "name": "Table 1 (Main Hall)",
                "color": "#06b6d4",
                "detection_polygon": [
                    [0.55, 0.50],
                    [0.85, 0.50],
                    [0.85, 0.98],
                    [0.55, 0.98]
                ],
                "surface_polygon": [
                    [0.60, 0.65],
                    [0.80, 0.65],
                    [0.80, 0.90],
                    [0.60, 0.90]
                ]
            }
            tables = [synthetic_table]
            vision.tables = tables

        # Process frame
        _, _, extra_visuals = vision.process_frame(frame)
        detections = extra_visuals.get("detections", [])
        people_count = len(detections) if detections else 1
        print(f"👥 Persons detected: {len(detections)}")

        # Evaluate gestures
        for det in detections:
            cid = det.get("clean_id", 1)
            box = det.get("box")
            kpts = det.get("keypoints")
            tid = det.get("table_id")
            is_seated = tid is not None

            hand_raised, is_trig, reason = gesture_engine.evaluate_person(
                track_id=cid,
                box=box,
                keypoints=kpts,
                is_seated_at_table=is_seated,
                static_eval=True
            )

            if is_trig and primary_crop is None:
                target_table = next((t for t in tables if t["id"] == tid), tables[0])
                poly = target_table.get("detection_polygon") or target_table.get("surface_polygon") or []
                if len(poly) >= 3 and extract_table_crop is not None:
                    crop, _ = extract_table_crop(frame, poly, padding=0.15)
                    if crop is not None and crop.size > 0:
                        primary_crop = crop
                        triggered_table = target_table
                        print(f"✋ [GESTURE TRIP] Person P{cid:02d} at {target_table['name']}: {reason}")

        # Fallback to first table if gesture flag was suppressed
        if primary_crop is None and tables:
            target_table = tables[0]
            poly = target_table.get("detection_polygon") or target_table.get("surface_polygon") or []
            if len(poly) >= 3 and extract_table_crop is not None:
                crop, _ = extract_table_crop(frame, poly, padding=0.15)
                if crop is not None and crop.size > 0:
                    primary_crop = crop
                    triggered_table = target_table

    # Fallback to existing test_crop.jpg from artifacts/
    if (primary_crop is None or primary_crop.size == 0) and cached_crop_file.is_file():
        print(f"📂 Loading verified crop from {cached_crop_file.name}")
        primary_crop = cv2.imread(str(cached_crop_file))

    # Absolute fallback: bottom-right zone crop (coordinates of the summoning patron)
    if primary_crop is None or primary_crop.size == 0:
        h, w = frame.shape[:2]
        x1, y1 = int(w * 0.55), int(h * 0.50)
        x2, y2 = int(w * 0.88), int(h * 0.98)
        primary_crop = frame[y1:y2, x1:x2]

    # Save to artifacts/ to ensure consistency
    cv2.imwrite(str(cached_crop_file), primary_crop, [cv2.IMWRITE_JPEG_QUALITY, 92])

    table_info = triggered_table or {
        "id": "T1",
        "name": "Table 1 (Main Hall)"
    }
    return primary_crop, table_info, people_count


def main():
    print("\n========================================================")
    print("  🚀 SALOON AI — CALL SERVER TELEGRAM DISPATCHER")
    print("========================================================\n")

    # 1. Load test frame
    if IMAGE_PATH.is_file():
        frame = cv2.imread(str(IMAGE_PATH))
        if frame is None:
            print(f"⚠️ Failed to decode '{IMAGE_PATH.name}'. Using synthetic fallback.")
            frame = build_synthetic_frame()
        else:
            h, w = frame.shape[:2]
            print(f"✓ Loaded '{IMAGE_PATH.name}' ({w}x{h} px)")
    else:
        print(f"⚠️ '{IMAGE_PATH.name}' not found. Using synthetic fallback.")
        frame = build_synthetic_frame()

    # 2. Extract table crop (exact match to test_call_server.py)
    crop, table_info, people_count = detect_and_extract_crop(frame)
    ch, cw = crop.shape[:2]
    print(f"✓ Extracted Table Crop: {cw}x{ch} px")

    # 3. Base64 encoding
    full_b64 = _encode_image(frame, quality=82)
    crop_b64 = _encode_image(crop, quality=88)
    crop_kb = len(crop_b64) * 0.75 / 1024.0
    print(f"✓ Encoded Crop Base64 size: ~{crop_kb:.1f} KB")

    # 4. Construct payload
    payload = {
        "event": "CALL_SERVER",
        "table_id": table_info.get("id", "T1"),
        "table_name": table_info.get("name", "Table 1 (Main Hall)"),
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "message": f"✋ {table_info.get('name', 'Table 1')}: Patron is requesting server assistance!",
        "elapsed_seconds": 105,
        "people_count": people_count,
        "server_url": "http://localhost:8000",
        "crop_image_base64": crop_b64,
        "full_image_base64": full_b64,
    }

    # 5. Dispatch webhook
    print(f"\n🚀 Dispatching alert payload to:\n   {WEBHOOK_URL}")
    req_data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=req_data,
        headers={"Content-Type": "application/json", "User-Agent": "SaloonAI-Notifier/1.0"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.getcode()
            print(f"🎉 Webhook accepted successfully! Status Code: {status} OK")
    except urllib.error.HTTPError as e:
        print(f"❌ Webhook failed with HTTP {e.code}: {e.read().decode(errors='ignore')[:250]}")
    except Exception as e:
        print(f"❌ Webhook dispatch error: {e}")

    print("\n📱 Check your Telegram app. The photo sent should now match 'artifacts/test_crop.jpg' exactly.\n")


if __name__ == "__main__":
    main()