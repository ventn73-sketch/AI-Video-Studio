"""Executable bridge for a separate, user-installed WanGP runtime.

No WanGP source or weights are bundled. The installed upstream template files
are read, not modified, and its documented Python API is invoked.
"""
from __future__ import annotations
import json
import math
import secrets
import sys
from pathlib import Path

RECIPES = {
    "wardrobe": ("edit_video/WearAct 480p 5B.json", "wearact",
                 "Dress the person in the reference garment. Preserve their identity, movement, face and background."),
    "actor": ("swap_video/Viggle-Animate 3 Steps.json", "viggle_animate", ""),
    "night": ("edit_video/Kiwi Edit Instruct-Only 5B.json", "kiwi_edit_instruct_only",
              "Change daylight to natural night lighting. Preserve the people, clothing, action, camera and scene."),
}


def task_settings(root, request, session, seed):
    mode = request["mode"]
    rel, model, prompt = RECIPES[mode]
    template = root / "shared" / "deepy" / "settings" / rel
    data = json.loads(template.read_text(encoding="utf-8"))
    if data.get("model_type") != model:
        raise ValueError("Версия шаблонов WanGP несовместима")
    # Only known supported template modes are exposed, no raw user settings.
    meta = (session.get_model_schema(model) or {}).get("metadata") or {}
    fps = float(meta.get("fps") or (24 if mode == "actor" else 16))
    if not math.isfinite(fps) or not 1 <= fps <= 60:
        raise ValueError("Неизвестная частота кадров модели")
    step = int(meta.get("frames_steps") or 4)
    minimum = int(meta.get("frames_minimum") or 1)
    maximum = int(meta.get("frames_maximum") or 1000)
    if not 1 <= step <= 60 or not 1 <= minimum <= maximum:
        raise ValueError("Неизвестный диапазон кадров модели")
    frames = minimum + max(0, math.ceil((float(request["seconds"]) * fps + 1 - minimum) / step)) * step
    if frames > maximum:
        raise ValueError("Клип длиннее максимума модели")
    data.update(prompt=prompt, video_guide=request["source"], video_length=frames, seed=seed,
                prompt_enhancer="")
    if mode != "night":
        data["image_refs"] = [request["reference"]]
    data["resolution"] = "480x832" if request.get("portrait") else "832x480"
    data.pop("type", None)
    return model, data


def run(request, init):
    root = Path(request["root"]).resolve()
    output = Path(request["output"]).resolve()
    if not output.is_dir():
        raise ValueError("Нет рабочей папки")
    for name in ("source", "reference"):
        if name == "reference" and request["mode"] == "night":
            continue
        p = Path(request[name]).resolve()
        if not p.is_file() or p.parent != output.parent:
            raise ValueError("Входные файлы должны принадлежать проекту")
    session = init(root=root, output_dir=output, console_isatty=False)
    try:
        seed = secrets.randbelow(2**32)
        model, data = task_settings(root, request, session, seed)
        if session.get_model_availability(model).get("available") is not True:
            raise RuntimeError("Модель не установлена полностью. Подготовьте её в WanGP вручную.")
        job = session.submit_task(data)
        result = job.result()
        if not result.success:
            raise RuntimeError("; ".join(str(e.message) for e in result.errors) or "Ошибка WanGP")
        candidates = []
        for name in result.generated_files:
            p = Path(name).resolve()
            if p.is_relative_to(output) and p.is_file() and p.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}:
                candidates.append(p)
        if len(candidates) != 1:
            raise RuntimeError("Ожидался ровно один видеофайл WanGP")
        return {"ok": True, "file": str(candidates[0]), "model": model, "seed": seed}
    finally:
        session.close()


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    response = Path(sys.argv[2])
    try:
        sys.path.insert(0, str(Path(request["root"]).resolve()))
        from shared.api import init
        result = run(request, init)
    except Exception as exc:
        result = {"ok": False, "error": str(exc)[:2000]}
    response.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
