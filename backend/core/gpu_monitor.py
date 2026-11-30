from __future__ import annotations

import importlib.util
import subprocess
import threading
import time
from typing import Any, Dict

import torch

_lock = threading.Lock()
_cached_smi: Dict[str, Any] = {}
_last_smi_poll: float = 0.0
_SMI_POLL_INTERVAL_SEC = 2.5


def is_tensorrt_available() -> bool:
    return importlib.util.find_spec("tensorrt") is not None


def _poll_nvidia_smi() -> Dict[str, Any]:
    global _cached_smi, _last_smi_poll
    now = time.monotonic()
    with _lock:
        if _cached_smi and (now - _last_smi_poll) < _SMI_POLL_INTERVAL_SEC:
            return dict(_cached_smi)

    data: Dict[str, Any] = {}
    try:
        import pynvml  # type: ignore

        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        util = pynvml.nvmlDeviceGetUtilizationRates(handle)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
        data = {
            "gpu_util_pct": int(util.gpu),
            "gpu_temp_c": int(temp),
            "vram_used_mb": round(mem.used / (1024 * 1024)),
            "vram_total_mb": round(mem.total / (1024 * 1024)),
        }
    except Exception:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                timeout=1.5,
                creationflags=flags,
                text=True,
            ).strip()
            if out:
                first_line = out.splitlines()[0]
                parts = [p.strip() for p in first_line.split(",")]
                if len(parts) >= 4:
                    data = {
                        "gpu_util_pct": int(float(parts[0])),
                        "gpu_temp_c": int(float(parts[1])),
                        "vram_used_mb": int(float(parts[2])),
                        "vram_total_mb": int(float(parts[3])),
                    }
        except Exception:
            data = {}

    with _lock:
        _cached_smi = data
        _last_smi_poll = now
        return dict(_cached_smi)


def get_gpu_telemetry() -> Dict[str, Any]:
    cuda_ok = torch.cuda.is_available()
    if not cuda_ok:
        return {
            "cuda_available": False,
            "device_name": "CPU",
            "vram_allocated_mb": 0,
            "vram_reserved_mb": 0,
            "vram_used_mb": 0,
            "vram_total_mb": 0,
            "gpu_util_pct": None,
            "gpu_temp_c": None,
            "tensorrt_available": is_tensorrt_available(),
        }

    props = torch.cuda.get_device_properties(0)
    total_mb = round(props.total_memory / (1024 * 1024))
    alloc_mb = round(torch.cuda.memory_allocated(0) / (1024 * 1024))
    reserved_mb = round(torch.cuda.memory_reserved(0) / (1024 * 1024))
    smi = _poll_nvidia_smi()

    return {
        "cuda_available": True,
        "device_name": torch.cuda.get_device_name(0),
        "vram_allocated_mb": alloc_mb,
        "vram_reserved_mb": reserved_mb,
        "vram_used_mb": smi.get("vram_used_mb", reserved_mb),
        "vram_total_mb": smi.get("vram_total_mb", total_mb),
        "gpu_util_pct": smi.get("gpu_util_pct"),
        "gpu_temp_c": smi.get("gpu_temp_c"),
        "tensorrt_available": is_tensorrt_available(),
    }
