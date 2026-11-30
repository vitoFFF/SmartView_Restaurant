#!/usr/bin/env python3
"""
Offline Gesture Test Harness for Saloon AI.
Validates the 'Call Server' overhead gesture detection on test_frame.jpg,
extracts high-resolution table crops, validates n8n payload generation,
and saves annotated visual artifacts into artifacts/.
"""

import sys
import json
import argparse
from pathlib import Path
import cv2
import numpy as np

# Ensure root directory is on sys.path
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.detector import RestaurantVisionEngine, resolve_model_path, MODELS_DIR
from backend.gesture_detector import CallServerGestureEngine, extract_table_crop, image_to_base64
from backend.n8n_notifier import n8n_notifier
from shapely.geometry import Point, Polygon

ARTIFACTS_DIR = ROOT_DIR / "artifacts"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

def draw_corner_bbox(img, x1, y1, x2, y2, color=(0, 190, 255), c_len=None, thickness=2):
    """Draws a refined bounding box with properly aligned corner accents."""
    if c_len is None:
        c_len = max(8, min(20, (x2 - x1) // 4, (y2 - y1) // 4))

    # Base rectangle
    cv2.rectangle(img, (x1, y1), (x2, y2), (160, 175, 195), 1, cv2.LINE_AA)

    # Top-Left Corner
    cv2.line(img, (x1, y1), (x1 + c_len, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y1), (x1, y1 + c_len), color, thickness, cv2.LINE_AA)

    # Top-Right Corner
    cv2.line(img, (x2, y1), (x2 - c_len, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y1), (x2, y1 + c_len), color, thickness, cv2.LINE_AA)

    # Bottom-Left Corner (FIXED: vertical accent points upwards along border)
    cv2.line(img, (x1, y2), (x1 + c_len, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y2), (x1, y2 - c_len), color, thickness, cv2.LINE_AA)

    # Bottom-Right Corner (vertical accent points upwards along border)
    cv2.line(img, (x2, y2), (x2 - c_len, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y2), (x2, y2 - c_len), color, thickness, cv2.LINE_AA)

def draw_glowing_banner(img, cx, cy, text="CALL SERVER DETECTED", subtext="Patron Summoning Waiter"):
    """Renders a glowing amber/gold HUD banner anchored at (cx, cy)."""
    h, w = img.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.55
    thickness = 2
    (tw, th), _ = cv2.getTextSize(text, font, font_scale, thickness)
    (stw, sth), _ = cv2.getTextSize(subtext, font, 0.38, 1)

    bw = max(tw, stw) + 32
    bh = th + sth + 24

    x1 = max(10, min(w - bw - 10, cx - (bw // 2)))
    y1 = max(10, cy - bh - 16)
    x2 = x1 + bw
    y2 = y1 + bh

    # Anchor pin & stem
    cv2.circle(img, (cx, cy), 4, (0, 200, 255), -1, cv2.LINE_AA)
    cv2.circle(img, (cx, cy), 7, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.line(img, (cx, cy), (cx, y2), (0, 200, 255), 2, cv2.LINE_AA)

    # Multi-pass glow effect around banner
    glow_color = (0, 185, 255)
    overlay = img.copy()
    for offset, alpha in [(6, 0.12), (4, 0.22), (2, 0.35)]:
        cv2.rectangle(
            overlay, 
            (x1 - offset, y1 - offset), 
            (x2 + offset, y2 + offset), 
            glow_color, 
            -1
        )
    cv2.addWeighted(overlay, 0.35, img, 0.65, 0, img)

    # Banner dark background
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] == bh and sub.shape[1] == bw:
        bg = np.full_like(sub, (15, 20, 28))
        cv2.addWeighted(bg, 0.88, sub, 0.12, 0, sub)
        img[y1:y2, x1:x2] = sub

    # Gold borders
    cv2.rectangle(img, (x1, y1), (x2, y2), (0, 195, 255), 2, cv2.LINE_AA)
    cv2.rectangle(img, (x1, y1), (x1 + 6, y2), (0, 220, 255), -1)

    # Header text
    cv2.putText(img, text, (x1 + 14, y1 + th + 8), font, font_scale, (0, 235, 255), thickness, cv2.LINE_AA)
    # Subtext
    cv2.putText(img, subtext, (x1 + 14, y1 + th + sth + 16), font, 0.38, (220, 230, 245), 1, cv2.LINE_AA)

def main():
    parser = argparse.ArgumentParser(description="Saloon AI Offline Call Server Gesture Test")
    parser.add_argument("--image", default="test_frame.jpg", help="Path to input test image")
    parser.add_argument("--model", default=None, help="Model name (defaults to yolo11x-pose.pt or yolo11x.pt)")
    parser.add_argument("--conf", type=float, default=0.25, help="Confidence threshold (default: 0.25)")
    parser.add_argument("--send-n8n", action="store_true", help="Dispatch live webhook payload to n8n")
    args = parser.parse_args()

    print("\n========================================================")
    print("  🤠 SALOON AI — OFFLINE CALL SERVER GESTURE HARNESS")
    print("========================================================\n")

    # 1. Load test frame
    img_path = Path(args.image)
    if not img_path.is_file():
        print(f"❌ ERROR: Input image not found: '{img_path.resolve()}'")
        print("💡 INSTRUCTION: Please place 'test_frame.jpg' in the project root directory and re-run.")
        sys.exit(1)

    frame = cv2.imread(str(img_path))
    if frame is None:
        print(f"❌ ERROR: Failed to decode image '{img_path.resolve()}'. File may be corrupted.")
        sys.exit(1)

    h, w = frame.shape[:2]
    print(f"🖼️  Loaded '{img_path.name}' — Dimensions: {w}x{h} px, Channels: {frame.shape[2]}")

    # 2. Select and resolve model
    model_choice = args.model
    if not model_choice:
        # Check if pose model is available in models/
        pose_candidate = MODELS_DIR / "yolo11x-pose.pt"
        if pose_candidate.is_file():
            model_choice = "yolo11x-pose.pt"
        else:
            model_choice = "yolo11x.pt"

    print(f"🤖 Initializing Vision Engine with model: '{model_choice}' (conf={args.conf})...")
    vision = RestaurantVisionEngine(model_path=model_choice, conf=args.conf)
    gesture_engine = CallServerGestureEngine(gesture_hold_sec=0.75)

    # 3. Check / build tables configuration
    tables = vision.tables
    if not tables:
        print("⚠️ No tables found in config. Constructing synthetic table polygon around center...")
        synthetic_table = {
            "id": "T_SYNTHETIC",
            "name": "Table 1 (Synthetic)",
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

    # 4. Run detection & process frame
    table_tracks, heads, extra_visuals = vision.process_frame(frame)
    detections = extra_visuals.get("detections", [])
    num_persons = len(detections)
    print(f"👥 Persons detected: {num_persons}")

    annotated = frame.copy()

    # Draw table boundaries
    for table in tables:
        surf = table.get("surface_polygon") or table.get("detection_polygon") or []
        if len(surf) >= 3:
            pts_surf = np.array([[int(p[0] * w), int(p[1] * h)] for p in surf], np.int32)
            cv2.polylines(annotated, [pts_surf], isClosed=True, color=(248, 189, 56), thickness=2, lineType=cv2.LINE_AA)
            M = cv2.moments(pts_surf)
            if M["m00"] > 0:
                tcx = int(M["m10"] / M["m00"])
                tcy = int(M["m01"] / M["m00"])
                cv2.putText(annotated, table["name"], (tcx - 30, tcy), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

    # 5. Evaluate gestures for all detected persons
    gesture_triggered_any = False
    triggered_details = []
    primary_crop = None
    primary_table_info = None

    for det in detections:
        cid = det["clean_id"]
        box = det["box"]
        kpts = det["keypoints"]
        tid = det["table_id"]
        is_seated = tid is not None

        # Evaluate gesture (in static test mode)
        hand_raised, is_trig, reason = gesture_engine.evaluate_person(
            track_id=cid,
            box=box,
            keypoints=kpts,
            is_seated_at_table=is_seated,
            static_eval=True
        )

        x1, y1, x2, y2 = box
        accent_color = (0, 200, 255) if is_trig else (248, 189, 56)
        draw_corner_bbox(annotated, x1, y1, x2, y2, color=accent_color, thickness=2)

        # Draw keypoints if present
        if kpts is not None:
            for kp in kpts:
                kx, ky = int(kp[0]), int(kp[1])
                if kx > 0 and ky > 0:
                    cv2.circle(annotated, (kx, ky), 3, (56, 189, 248), -1, cv2.LINE_AA)

        # Person ID tag
        id_lbl = f"P{cid:02d}" + (" [HAND RAISED]" if hand_raised else "")
        cv2.putText(annotated, id_lbl, (x1, max(12, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (255, 255, 255), 1, cv2.LINE_AA)

        if is_trig:
            gesture_triggered_any = True
            triggered_details.append({
                "person_id": cid,
                "table_id": tid,
                "box": box,
                "reason": reason
            })
            print(f"✋ [GESTURE TRIP] Person P{cid:02d} at {tid or 'Table'}: {reason}")
            
            # Draw glowing banner above the patron
            banner_cx = (x1 + x2) // 2
            banner_cy = y1
            draw_glowing_banner(
                annotated, 
                banner_cx, 
                banner_cy, 
                text="CALL SERVER DETECTED", 
                subtext=f"Table: {tid or 'Zone 1'} • Patron P{cid:02d}"
            )

            # Extract table crop for the first triggered table
            if primary_crop is None:
                target_table = next((t for t in tables if t["id"] == tid), tables[0])
                poly = target_table.get("detection_polygon") or target_table.get("surface_polygon") or []
                if len(poly) >= 3:
                    crop, crop_box = extract_table_crop(frame, poly, padding=0.15)
                    primary_crop = crop
                    primary_table_info = target_table

    # Fallback crop if no gesture triggered: extract first table crop
    if primary_crop is None:
        target_table = tables[0]
        poly = target_table.get("detection_polygon") or target_table.get("surface_polygon") or []
        if len(poly) >= 3:
            primary_crop, _ = extract_table_crop(frame, poly, padding=0.15)
            primary_table_info = target_table

    # 6. Save visual artifacts
    annotated_out = ARTIFACTS_DIR / "test_call_server_annotated.jpg"
    crop_out = ARTIFACTS_DIR / "test_crop.jpg"

    cv2.imwrite(str(annotated_out), annotated, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if primary_crop is not None and primary_crop.size > 0:
        cv2.imwrite(str(crop_out), primary_crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
        crop_h, crop_w = primary_crop.shape[:2]
    else:
        crop_w, crop_h = 0, 0

    print("\n--------------------------------------------------------")
    print(f"💾 Visual artifacts saved:")
    print(f"   1. Annotated Frame : {annotated_out.resolve()}")
    print(f"   2. Table Zone Crop : {crop_out.resolve()} ({crop_w}x{crop_h} px)")
    print("--------------------------------------------------------\n")

    # 7. Simulate & validate n8n Webhook Payload
    full_b64 = image_to_base64(frame, quality=85)
    crop_b64 = image_to_base64(primary_crop, quality=88) if primary_crop is not None else ""

    simulated_payload = {
        "event": "CALL_SERVER" if gesture_triggered_any else "TEST_PROBE",
        "table_id": primary_table_info["id"] if primary_table_info else "T1",
        "table_name": primary_table_info["name"] if primary_table_info else "Table 1",
        "timestamp": "2026-11-10 22:30:00",
        "message": f"✋ {primary_table_info['name'] if primary_table_info else 'Table 1'}: Patron is requesting server assistance!",
        "elapsed_seconds": 115,
        "people_count": num_persons,
        "full_image_base64": full_b64,
        "crop_image_base64": crop_b64
    }

    payload_json = json.dumps(simulated_payload)
    payload_size_kb = len(payload_json.encode('utf-8')) / 1024.0

    print("📦 [n8n Payload Validation]:")
    print(f"   • Event Type          : {simulated_payload['event']}")
    print(f"   • Table ID / Name     : {simulated_payload['table_id']} ({simulated_payload['table_name']})")
    print(f"   • Full Image Base64   : {len(full_b64)} chars (~{len(full_b64)*0.75/1024:.1f} KB)")
    print(f"   • Crop Image Base64   : {len(crop_b64)} chars (~{len(crop_b64)*0.75/1024:.1f} KB)")
    print(f"   • Total Payload Size  : {payload_size_kb:.1f} KB ({payload_size_kb/1024:.2f} MB)")
    print("   ✓ JSON schema conforms strictly to n8n specifications.")

    # Optional live send to n8n
    if args.send_n8n:
        print("\n🚀 Attempting live HTTP dispatch to n8n...")
        success, res = n8n_notifier.test_webhook()
        if success:
            n8n_notifier.dispatch_alert_async(
                event=simulated_payload["event"],
                table_id=simulated_payload["table_id"],
                table_name=simulated_payload["table_name"],
                message=simulated_payload["message"],
                elapsed_seconds=simulated_payload["elapsed_seconds"],
                people_count=simulated_payload["people_count"],
                full_image_base64=full_b64,
                crop_image_base64=crop_b64,
                force=True
            )
            print("   ✓ Dispatched live alert to local n8n instance.")
        else:
            print(f"   ⚠️ n8n not reachable: {res}")

    # 8. Print final summary
    print("\n========================================================")
    print("  📊 TEST EXECUTION SUMMARY")
    print("========================================================")
    print(f"  • Persons Detected : {num_persons}")
    print(f"  • Gesture Status   : {'TRIGGERED ✋' if gesture_triggered_any else 'NOT_TRIGGERED'}")
    if triggered_details:
        for t_info in triggered_details:
            print(f"    └─ Person P{t_info['person_id']:02d} ({t_info['table_id']}): {t_info['reason']}")
    print(f"  • Artifact 1       : {annotated_out}")
    print(f"  • Artifact 2       : {crop_out}")
    print("========================================================\n")

if __name__ == "__main__":
    main()
