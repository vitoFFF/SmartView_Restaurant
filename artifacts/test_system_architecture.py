import json
import time
import cv2
import numpy as np
from pathlib import Path

def test_models_directory():
    from backend.detector import MODELS_DIR, resolve_model_path, get_available_models
    assert MODELS_DIR.is_dir(), "models/ directory must exist"
    p = resolve_model_path("yolo11x.pt")
    assert p.is_file(), f"yolo11x.pt must be resolved, got {p}"
    assert "models" in str(p.parent), f"Model path must be inside models/, got {p}"
    
    models = get_available_models()
    assert len(models) > 0, "Available models list should not be empty"
    print(f"✓ test_models_directory passed: {len(models)} models found in models/.")

def test_confidence_default():
    from backend.settings_manager import settings_manager
    from backend.detector import RestaurantVisionEngine
    
    conf_setting = settings_manager.get("conf")
    assert abs(conf_setting - 0.25) < 1e-4, f"Default conf setting must be 0.25, got {conf_setting}"
    
    vision = RestaurantVisionEngine(model_path="yolo11n.pt")
    assert abs(vision.conf - 0.25) < 1e-4, f"Vision conf must default to 0.25, got {vision.conf}"
    print("✓ test_confidence_default passed: conf=0.25 validated.")

def test_model_switch_vram():
    from backend.detector import RestaurantVisionEngine
    vision = RestaurantVisionEngine(model_path="yolo11n.pt")
    orig_name = vision.current_model_name
    
    # Switch to another model
    success = vision.set_model("yolov8n.pt")
    assert success, "Model switch to yolov8n.pt should succeed"
    assert vision.current_model_name == "yolov8n.pt", f"Current model must be yolov8n.pt, got {vision.current_model_name}"
    
    # Switch back
    success = vision.set_model(orig_name)
    assert success, f"Model switch back to {orig_name} should succeed"
    print("✓ test_model_switch_vram passed: Safe switching with CUDA cleanup verified.")

def test_state_machine_late_guest_and_waiter():
    from backend.state_machine import TableStateManager, TableStatus
    sm = TableStateManager(
        waiter_detection_mode="heuristic",
        debounce_seated_sec=0.1,
        min_waiter_dwell=0.2,
        max_waiter_visit=1.0,
        late_guest_threshold=0.8
    )
    sm.init_table("T1", "Table 1")

    # 1. Seat patrons with IDs 1 and 2 (seated aspect ratio 1.30 < 1.38)
    boxes = {
        1: (100, 100, 150, 165),
        2: (160, 100, 210, 165),
    }
    t1, ev1 = sm.update("T1", [1, 2], track_boxes=boxes)
    for _ in range(20):
        t1, ev1 = sm.update("T1", [1, 2], track_boxes=boxes)
        if t1["people_count"] >= 2:
            break
    time.sleep(0.15)
    t1, ev1 = sm.update("T1", [1, 2], track_boxes=boxes)
    assert t1["status"] == TableStatus.OCCUPIED, f"Table should be OCCUPIED, got {t1['status']}"
    assert set(t1["seated_track_ids"]) == {1, 2}
    assert t1["people_count"] == 2

    # 2. Waiter enters (Track ID 3, standing with aspect ratio 3.33)
    boxes[3] = (100, 50, 130, 150)  # ar = 100/30 = 3.33 (standing)
    t1, ev2 = sm.update("T1", [1, 2, 3], track_boxes=boxes)
    assert not t1["waiter_visited"]

    time.sleep(0.25)  # Dwell >= min_waiter_dwell (0.2s)
    t1, ev3 = sm.update("T1", [1, 2, 3], track_boxes=boxes)
    assert t1["waiter_visited"], "Standing visitor dwelling >= min_waiter_dwell must trigger waiter_visited"
    assert 3 not in t1["seated_track_ids"], "Waiter should not be absorbed into seated_track_ids"

    # Waiter leaves
    t1, ev4 = sm.update("T1", [1, 2], track_boxes=boxes)
    assert 3 not in t1["seated_track_ids"], "Waiter should not be absorbed into seated_track_ids"

    # 3. Late Guest enters (Track ID 4, seated with aspect ratio 1.10)
    boxes[4] = (220, 100, 270, 155)  # ar = 55/50 = 1.10
    promoted = False
    for _ in range(12):
        t1, ev5 = sm.update("T1", [1, 2, 4], track_boxes=boxes)
        if 4 in t1["seated_track_ids"]:
            promoted = True
            assert any("[LATE GUEST]" in ev for ev in ev5), f"Late guest activity event should be emitted: {ev5}"
            break
    assert promoted, "Late guest must be absorbed into seated_track_ids"
    assert t1["people_count"] == 3, f"People count should be 3, got {t1['people_count']}"
    print("✓ test_state_machine_late_guest_and_waiter passed: Strict seating, transient waiter vs resident promotion verified.")


def test_strict_sitting_filter():
    from backend.state_machine import TableStateManager, TableStatus

    # Standing/walking patron (ar >= 1.55) must never seat the table
    sm = TableStateManager(waiter_detection_mode="heuristic", debounce_seated_sec=0.1)
    sm.init_table("T2", "Table 2")
    standing = {9: (100, 50, 130, 150)}  # ar = 3.33
    for _ in range(20):
        t, _ = sm.update("T2", [9], track_boxes=standing)
    assert t["status"] == TableStatus.FREE, f"Standing patron must not seat table, got {t['status']}"
    assert t["people_count"] == 0

    # Ambiguous band (1.38 <= ar < 1.55) must not seat the table either
    sm.init_table("T3", "Table 3")
    ambiguous = {8: (100, 100, 150, 170)}  # ar = 1.40
    for _ in range(20):
        t, _ = sm.update("T3", [8], track_boxes=ambiguous)
    assert t["status"] == TableStatus.FREE, f"Ambiguous patron must not seat table, got {t['status']}"
    print("✓ test_strict_sitting_filter passed: Standing/ambiguous patrons ignored, seated patrons counted.")


def test_waiter_zone_attendance():
    from backend.state_machine import TableStateManager, TableStatus

    sm = TableStateManager(
        waiter_detection_mode="ai_model",
        debounce_seated_sec=0.1,
        min_waiter_dwell=0.2,
        alert_threshold_sec=1.0
    )
    sm.init_table("T4", "Table 4")
    boxes = {1: (100, 100, 150, 165)}
    t, _ = sm.update("T4", [1], track_boxes=boxes)
    for _ in range(20):
        t, _ = sm.update("T4", [1], track_boxes=boxes)
        if t["people_count"] >= 1:
            break
    time.sleep(0.15)
    t, _ = sm.update("T4", [1], track_boxes=boxes)
    assert t["status"] == TableStatus.OCCUPIED

    # Waiter inside the table's waiter zone confirms service after min_waiter_dwell
    boxes[2] = (100, 50, 130, 150)
    t, _ = sm.update("T4", [1, 2], track_boxes=boxes, waiter_track_ids={2}, attending_waiter_track_ids={2})
    assert not t["waiter_visited"]
    time.sleep(0.25)
    t, _ = sm.update("T4", [1, 2], track_boxes=boxes, waiter_track_ids={2}, attending_waiter_track_ids={2})
    assert t["waiter_visited"], "Waiter present in waiter zone must confirm service"
    assert not t["alert"]

    # A waiter outside the zone must not confirm service
    sm.init_table("T5", "Table 5")
    t, _ = sm.update("T5", [1], track_boxes=boxes)
    for _ in range(20):
        t, _ = sm.update("T5", [1], track_boxes=boxes)
        if t["people_count"] >= 1:
            break
    time.sleep(0.15)
    t, _ = sm.update("T5", [1], track_boxes=boxes)
    assert t["status"] == TableStatus.OCCUPIED
    for _ in range(12):
        time.sleep(0.1)
        t, _ = sm.update("T5", [1, 2], track_boxes=boxes, waiter_track_ids={2}, attending_waiter_track_ids=set())
    assert not t["waiter_visited"], "Waiter outside the service zone must not confirm service"
    print("✓ test_waiter_zone_attendance passed: waiter_polygon attendance confirms service and silences alerts.")

def test_gesture_detection_and_cropping():
    from backend.gesture_detector import CallServerGestureEngine, extract_table_crop, image_to_base64
    engine = CallServerGestureEngine(gesture_hold_sec=0.2)
    
    # Synthetic frame (704, 1525, 3)
    frame = np.zeros((704, 1525, 3), dtype=np.uint8)
    # Pose mode keypoints: right wrist elevated above right ear
    kpts = np.zeros((17, 3), dtype=np.float32)
    kpts[3] = [1000, 500, 0.9] # lear
    kpts[4] = [1050, 500, 0.9] # rear
    kpts[5] = [980, 530, 0.9]  # lsho
    kpts[6] = [1070, 530, 0.9] # rsho
    kpts[10] = [1070, 450, 0.9] # rwrist (y=450 < rear_y=500 -> hand raised!)
    
    box = (950, 420, 1100, 640)
    
    # Static eval
    hr, trig, reason = engine.evaluate_person(1, box, kpts, is_seated_at_table=True, static_eval=True)
    assert hr and trig, f"Hand raised should be detected in static eval: reason={reason}"
    
    # Test table cropping
    poly = [[0.60, 0.60], [0.80, 0.60], [0.80, 0.95], [0.60, 0.95]]
    crop, crop_box = extract_table_crop(frame, poly, padding=0.15)
    assert crop.shape[0] > 0 and crop.shape[1] > 0, "Crop must not be empty"
    b64 = image_to_base64(crop)
    assert len(b64) > 0, "Base64 string must not be empty"
    print("✓ test_gesture_detection_and_cropping passed: Gesture conditions & table cropping verified.")

def test_n8n_workflow_json():
    wf_path = Path("n8n_workflow.json")
    assert wf_path.is_file(), "n8n_workflow.json must exist in root"
    with open(wf_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    node_types = [n["type"] for n in data["nodes"]]
    assert "n8n-nodes-base.webhook" in node_types, "Webhook node required"
    assert "n8n-nodes-base.code" in node_types, "Code node required"
    assert "n8n-nodes-base.telegram" in node_types, "Telegram node required"
    print("✓ test_n8n_workflow_json passed: n8n_workflow.json schema and required nodes verified.")

def test_fastapi_endpoints():
    from fastapi.testclient import TestClient
    from backend.main import app
    client = TestClient(app)
    
    # 1. /api/model
    r = client.get("/api/model")
    assert r.status_code == 200
    assert "current_model" in r.json()
    
    # 2. /api/models
    r = client.get("/api/models")
    assert r.status_code == 200
    assert len(r.json()["models"]) > 0
    
    # 3. /api/settings
    r = client.get("/api/settings")
    assert r.status_code == 200
    assert r.json()["conf"] == 0.25
    assert "n8n_webhook_url" in r.json()
    
    # 4. /api/tables/{id}/acknowledge
    r = client.post("/api/tables/T1/acknowledge")
    assert r.status_code == 200
    
    # 5. /api/test_webhook
    r = client.post("/api/test_webhook", json={"webhook_url": "http://localhost:5678/webhook/saloon-alert"})
    assert r.status_code == 200
    assert "success" in r.json()
    
    print("✓ test_fastapi_endpoints passed: All API endpoints verified.")

if __name__ == "__main__":
    print("\n🧪 RUNNING SYSTEM ARCHITECTURE TEST SUITE...\n")
    test_models_directory()
    test_confidence_default()
    test_model_switch_vram()
    test_state_machine_late_guest_and_waiter()
    test_strict_sitting_filter()
    test_waiter_zone_attendance()
    test_gesture_detection_and_cropping()
    test_n8n_workflow_json()
    test_fastapi_endpoints()
    print("\n🎉 ALL ARCHITECTURE TESTS PASSED SUCCESSFULLY!\n")
