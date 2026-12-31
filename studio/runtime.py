"""Local module registry and sequential GPU admission for AI Video Studio."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "studio" / "studio_config.json"
_gpu_lock = threading.Lock()


def config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _cuda_memory() -> tuple[int, int] | None:
    try:
        text = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            text=True, timeout=5, encoding="utf-8", errors="replace")
        used, total = map(int, text.splitlines()[0].split(","))
        return used, total
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def module_status() -> dict:
    cfg = config()
    status = {}
    for name, item in cfg["modules"].items():
        exe = Path(item["python"]) if item.get("python") else None
        repo = Path(item["repo"]) if item.get("repo") else None
        exists = bool(exe and exe.is_file() and repo and repo.exists())
        model = Path(item["model_dir"]) if item.get("model_dir") else None
        required = item.get("required_files", [])
        if required:
            has_model = all(Path(p).is_file() and Path(p).stat().st_size > 0 for p in required)
        else:
            has_model = bool(model and model.exists() and any(model.iterdir()))
        status[name] = {
            "installed": exists and has_model,
            "runtime_present": exists,
            "weights_present": has_model,
            "python": str(exe) if exe else None,
            "repo": str(repo) if repo else None,
            "model_dir": item.get("model_dir"),
            "reason": "" if exists and has_model else item.get("reason", "runtime или локальные веса отсутствуют"),
        }
    return status


def local_json(url: str, payload: dict | None = None, timeout: int = 5):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    # Never route localhost through the Windows user proxy.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


@contextmanager
def gpu_stage(name: str, minimum_free_mb: int = 9000):
    """Serialize heavy stages and ask ComfyUI to release cached models first."""
    with _gpu_lock:
        cfg = config()
        comfy = os.getenv("STUDIO_COMFY_URL", cfg["comfyui_url"])
        try:
            try:
                local_json(comfy + "/free", {"unload_models": True, "free_memory": 1}, timeout=10)
            except Exception:
                pass
            mem = _cuda_memory()
            if mem and (mem[1] - mem[0]) < minimum_free_mb:
                raise RuntimeError(f"Недостаточно свободной VRAM для {name}: {mem[1]-mem[0]} MiB; нужно {minimum_free_mb} MiB")
            yield
        finally:
            try:
                local_json(comfy + "/free", {"unload_models": True, "free_memory": 1}, timeout=10)
            except Exception:
                pass
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass


def synthesize_voxcpm(text: str, profile: str, output: Path) -> Path:
    cfg = config()
    profiles = json.loads((ROOT / "studio" / "voice_profiles.json").read_text(encoding="utf-8"))
    if profile not in profiles:
        raise ValueError(f"Неизвестный VoxCPM2 voice profile: {profile}")
    item = cfg["modules"]["voxcpm2"]
    py, runner = Path(item["python"]), Path(item["runner"])
    if not py.is_file() or not runner.is_file():
        raise FileNotFoundError("VoxCPM2 окружение или runner не найден")
    (ROOT / "cache/tmp-voxcpm2").mkdir(parents=True, exist_ok=True)
    request = output.with_suffix(".request.json")
    request.parent.mkdir(parents=True, exist_ok=True)
    request.write_text(json.dumps({"text": text, **profiles[profile]}, ensure_ascii=False), encoding="utf-8")
    env = os.environ.copy()
    env.update({"VOXCPM_MODEL": item["model_dir"], "HF_HOME": str(ROOT / "cache" / "huggingface-voxcpm2"),
                "TEMP": str(ROOT / "cache" / "tmp-voxcpm2"), "TMP": str(ROOT / "cache" / "tmp-voxcpm2")})
    with gpu_stage("VoxCPM2", 8500):
        p = subprocess.run([str(py), str(runner), str(request), str(output)], env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if p.returncode or not output.is_file() or output.stat().st_size <= 44:
        raise RuntimeError(f"VoxCPM2 synthesis failed: {p.stderr[-3000:]}\n{p.stdout[-1000:]}")
    return output


def run_optional_audio(name: str, request: dict, output: Path) -> Path:
    """Explicit adapter; reports unavailable modules instead of fabricating audio."""
    cfg = config()["modules"].get(name)
    status = module_status().get(name, {})
    if not cfg or not status.get("installed"):
        reason = status.get("reason", "модуль не установлен")
        raise RuntimeError(f"{name}: {reason}")
    # Adapters are enabled only after their official local CLI/API is installed and configured.
    raise NotImplementedError(f"{name}: адаптер зарегистрирован; команда запуска не подтверждена для установленной ревизии")
