from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = Path(r"G:\AI-Video-Studio-3") if os.name == "nt" else ROOT / "output" / "v3"


def on_g(path: Path) -> Path:
    p = path.resolve()
    if os.name == "nt" and p.drive.upper() != "G:":
        raise ValueError(f"Разрешён только диск G: {p}")
    return p


def local(url: str) -> str:
    u = urlsplit(url)
    if u.scheme != "http" or u.hostname not in {"127.0.0.1", "localhost", "::1"} or u.username or u.password or u.query or u.fragment:
        raise ValueError("Разрешены только локальные HTTP-сервисы")
    return url.rstrip("/")


def comfy_directories(root: Path):
    # The standalone ComfyUI layout and portable nested ComfyUI layout both exist.
    # Require a matching input/output pair; do not silently mix two installs.
    candidates = (root / "ComfyUI", root)
    return next((base for base in candidates
                 if (base / "input").is_dir() and (base / "output").is_dir()), candidates[0])


def first_existing(paths):
    return next((path for path in paths if path.is_file()), paths[0])


def defaults():
    ltx = comfy_directories(Path(r"G:\ComfyUI_Sonder_Test"))
    wan = comfy_directories(Path(r"G:\ComfyUI_Wan"))
    vox = Path(r"G:\автовидео\tools\voxcpm2")
    interpreter=first_existing((vox/"venv"/"Scripts"/"python.exe",vox/"Scripts"/"python.exe"))
    return {
        "managed_services": False,
        "wangp": {"root": r"G:\AI-Video-Studio-Engines\WanGP", "python": r"G:\AI-Video-Studio-Engines\WanGP\.venv\Scripts\python.exe"},
        "qwen_url": "http://127.0.0.1:1235/v1",
        "qwen_model": "",
        "ace_url": "http://127.0.0.1:8001",
        "ffmpeg": "ffmpeg", "ffprobe": "ffprobe",
        "voxcpm_python": str(interpreter),
        "voxcpm_model": r"G:\автовидео\models\VoxCPM2",
        "engines": {
            "ltx": {"url": "http://127.0.0.1:8190", "input": str(ltx/"input"),
                    "output": str(ltx/"output")},
            "wan": {"url": "http://127.0.0.1:8188", "input": str(wan/"input"),
                    "output": str(wan/"output"), "high": "", "low": "", "clip": "", "vae": "",
                    "steps": 8, "switch": 4, "cfg": 1.0, "shift": 5.0}
        }
    }


def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


class Settings:
    def __init__(self, home=None):
        self.home = on_g(Path(home or os.getenv("STUDIO3_HOME", DEFAULT_ROOT)))
        if os.name == "nt":
            on_g(ROOT)
        self.home.mkdir(parents=True, exist_ok=True)
        self.file = self.home / "settings.json"
        self.data = defaults()
        if self.file.is_file():
            self.data.update(json.loads(self.file.read_text(encoding="utf-8")))
        self.validate(self.data)
        for folder in ("characters", "projects", "photos", "edits", "h3", "gallery", "cache", "logs", "temp"):
            (self.home / folder).mkdir(exist_ok=True)
        if not self.file.exists():
            atomic_json(self.file, self.data)

    @staticmethod
    def validate(data):
        if type(data.get('managed_services',False)) is not bool:
            raise ValueError('Автозапуск: ожидается логический параметр')
        for name in ("root", "python"):
            on_g(Path(data["wangp"][name]))
        local(data["qwen_url"])
        local(data["ace_url"])
        for engine in data["engines"].values():
            local(engine["url"])
            on_g(Path(engine["input"]))
            on_g(Path(engine["output"]))
        for name in ("voxcpm_model", "voxcpm_python"):
            on_g(Path(data[name]))
        return data

    def save(self, data):
        self.validate(data)
        atomic_json(self.file, data)
        self.data = data

    def env(self):
        env = os.environ.copy()
        folders = {"HF_HOME": "hf", "HUGGINGFACE_HUB_CACHE": "hf/hub",
                   "TORCH_HOME": "torch", "PIP_CACHE_DIR": "pip", "UV_CACHE_DIR": "uv",
                   "XDG_CACHE_HOME": "xdg", "TRITON_CACHE_DIR": "triton",
                   "CUDA_CACHE_PATH": "cuda", "PYTHONPYCACHEPREFIX": "pycache"}
        for key, name in folders.items():
            p = self.home / "cache" / name
            p.mkdir(parents=True, exist_ok=True)
            env[key] = str(p)
        env.update({"TEMP": str(self.home / "temp"), "TMP": str(self.home / "temp"),
                    "TMPDIR": str(self.home / "temp"), "HF_HUB_OFFLINE": "1",
                    "TRANSFORMERS_OFFLINE": "1", "PYTHONUTF8": "1",
                    "NO_PROXY": "localhost,127.0.0.1,::1"})
        return env

    def executable(self, name):
        raw = self.data[name]
        found = shutil.which(raw)
        if not found:
            raise FileNotFoundError(f"Не найден {name}: {raw}")
        return found
