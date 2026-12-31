"""Temporary local Qwen session for Director stage, using installed LM Studio CLI."""
from __future__ import annotations

import json, os
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LMS = Path(os.getenv("STUDIO_LMS", Path.home() / ".lmstudio/bin/lms.exe"))


def _models(url: str) -> list[dict]:
    req = urllib.request.Request(url.replace("/chat/completions", "/models"))
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=8) as r:
        return json.loads(r.read().decode("utf-8")).get("data", [])


@contextmanager
def director_session(url: str, model: str):
    """Load only an already installed local model if needed; unload only our own load."""
    loaded_here = False
    try:
        models = _models(url)
        if not models:
            if not LMS.is_file():
                raise FileNotFoundError(f"LM Studio CLI missing: {LMS}")
            command = [str(LMS), "load", model, "--gpu", "0.35", "--context-length", "8192", "--yes"]
            proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
            if proc.returncode:
                raise RuntimeError(f"LM Studio failed to load installed model {model}: {proc.stderr[-2500:]} {proc.stdout[-1000:]}")
            loaded_here = True
            deadline = time.time() + 90
            while time.time() < deadline:
                try:
                    models = _models(url)
                    if models:
                        break
                except Exception:
                    pass
                time.sleep(2)
            if not models:
                raise RuntimeError("LM Studio CLI reported load success, but /v1/models remains empty")
        if not any(str(item.get("id", "")).casefold() == model.casefold() for item in models):
            available = ", ".join(str(item.get("id")) for item in models)
            raise RuntimeError(f"LM Studio has another model loaded; required {model}, available: {available}")
        yield {"model": model, "loaded_here": loaded_here, "gpu_offload": "35%", "context": 8192}
    finally:
        if loaded_here:
            subprocess.run([str(LMS), "unload", model], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90)
