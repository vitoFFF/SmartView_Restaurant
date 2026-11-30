from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.deps import AppContainer, get_container
from backend.config import PERFORMANCE_PRESETS, settings_manager
from backend.core.gpu_monitor import get_gpu_telemetry

router = APIRouter(tags=["gpu"])


@router.get("/api/gpu")
def get_gpu_status(c: AppContainer = Depends(get_container)):
    telem = get_gpu_telemetry()
    s = settings_manager.get_all()
    telem.update(
        {
            "operation_mode": c.worker.operation_mode,
            "performance_preset": s.get("performance_preset", "balanced"),
            "precision_mode": s.get("precision_mode", "auto"),
            "effective_precision": c.vision.effective_precision_label(),
            "inference_imgsz": c.vision.inference_imgsz,
            "max_batch_size": c.worker.max_batch_size,
            "last_batch_ms": round(c.worker.last_batch_ms, 1),
            "last_batch_size": c.worker.last_batch_size,
            "active_model": c.vision.current_model_name,
            "presets": PERFORMANCE_PRESETS,
        }
    )
    return telem


@router.post("/api/gpu/benchmark")
def run_gpu_benchmark(c: AppContainer = Depends(get_container)):
    batch_sz = min(4, max(1, int(c.worker.max_batch_size)))
    return c.vision.benchmark_precision(batch_size=batch_sz)


@router.post("/api/gpu/export_tensorrt")
def export_tensorrt(c: AppContainer = Depends(get_container)):
    return c.vision.export_tensorrt_engine()
