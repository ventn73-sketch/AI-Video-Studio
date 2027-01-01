"""Local video editing projects; original media remains immutable."""
from __future__ import annotations
import json
import math
import shutil
import subprocess
import uuid
from pathlib import Path

from . import media
from .settings import atomic_json, on_g

MODES = {"wardrobe": "Примерка одежды", "actor": "Замена персонажа", "night": "День → ночь"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _asset(store, item, field, asset, allowed):
    if not isinstance(asset, dict) or Path(str(asset.get("name", ""))).suffix.lower() not in allowed:
        raise ValueError("Неверный формат: " + field)
    return store.upload("edits", item, asset["name"], asset["data"])


def create(store, body):
    mode = body.get("mode")
    if mode not in MODES:
        raise ValueError("Неизвестный режим")
    if body.get("authorized") is not True:
        raise ValueError("Подтвердите права и согласие на использование материалов")
    if mode == "actor" and body.get("fictional") is not True:
        raise ValueError("Для замены используйте вымышленного взрослого персонажа")
    ident = uuid.uuid4().hex
    folder = store.directory("edits", ident)
    try:
        source = _asset(store, ident, "видео", body.get("video"), VIDEO_EXTS)
        ref = ""
        if mode in {"wardrobe", "actor"}:
            ref = _asset(store, ident, "референс одежды или персонажа", body.get("reference"), IMAGE_EXTS)
        info = media.probe(store.settings, folder / source)
        stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
        if not stream:
            raise ValueError("В файле нет видео")
        seconds = float(info["format"]["duration"])
        if not math.isfinite(seconds) or not 2 <= seconds <= 120:
            raise ValueError("Допустим исходный ролик от 2 до 120 секунд, до 30 МиБ")
        segment = body.get("segment")
        clip = source
        if segment is not None:
            if not isinstance(segment, dict):
                raise ValueError("Выберите фрагмент")
            start, length = segment.get("start"), segment.get("length")
            if (type(start) not in (int,float) or type(length) not in (int,float)
                    or not math.isfinite(start) or not math.isfinite(length)
                    or start < 0 or not 2 <= length <= 5 or start + length > seconds + .04):
                raise ValueError("Длительность фрагмента 2–5 секунд; он должен помещаться в исходнике")
            clip = uuid.uuid4().hex + ".mp4"
            # Transcode to make the cut frame-accurate, preserve optional audio.
            media.run(store.settings, "-ss", start, "-i", folder / source, "-t", length,
                      "-map", "0:v:0", "-map", "0:a:0?", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                      "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
                      "-c:a", "aac", "-movflags", "+faststart", folder / clip)
            measured = media.duration(store.settings, folder / clip)
            if abs(measured - length) > .25:
                raise ValueError("Не удалось подготовить фрагмент требуемой длительности")
            seconds = length
        elif seconds > 5.25:
            raise ValueError("Выберите фрагмент от 2 до 5 секунд")
        item = {"id": ident, "mode": mode, "title": MODES[mode], "source": source, "clip": clip,
                "reference": ref, "seconds": seconds, "portrait": stream["height"] > stream["width"], "state": "new",
                "private": body.get("private") is True, "results": [], "error": ""}
        if segment is not None:
            item["segment"] = {"start": start, "length": length}
        return store.save("edits", item)
    except BaseException:
        if folder.exists():
            shutil.rmtree(folder)
        raise


def config(settings):
    data = settings.data["wangp"]
    root = on_g(Path(data["root"]))
    python = on_g(Path(data["python"]))
    if not root.is_dir() or not (root / "wgp.py").is_file() or not (root / "shared" / "api.py").is_file():
        raise FileNotFoundError("Укажите отдельную установку WanGP на G: в настройках")
    if not python.is_file():
        raise FileNotFoundError("Укажите Python из отдельного окружения WanGP")
    if python.parent.parent != root and root not in python.parents:
        raise ValueError("Python WanGP должен находиться внутри его отдельной установки")
    return root, python


def render(pipeline, ident):
    store, settings = pipeline.store, pipeline.settings
    item = store.get("edits", ident)
    folder = store.directory("edits", ident)
    record = None
    try:
        root, python = config(settings)
        # Stop only services started by this Studio; do not touch users' own processes.
        pipeline.services.stop_except()
        token = uuid.uuid4().hex
        work = folder / token
        work.mkdir()
        # A separate worker has its own Python/Torch environment.
        from . import wangp_worker
        worker = Path(wangp_worker.__file__).with_suffix(".py")
        if not worker.is_file():
            raise FileNotFoundError("Отсутствует внешний worker WanGP")
        source = store.asset("edits", ident, item.get("clip") or item["source"])
        reference = store.asset("edits", ident, item["reference"]) if item["reference"] else None
        request = work / "request.json"
        response = work / "result.json"
        log = work / "worker.log"
        atomic_json(request, {"mode": item["mode"], "source": str(source),
                              "reference": str(reference) if reference else "",
                              "seconds": item["seconds"], "portrait": item.get("portrait", False), "root": str(root), "output": str(work)})
        item.update(state="rendering", error="")
        store.save("edits", item)
        env = settings.env()
        env.update(PYTHONDONTWRITEBYTECODE="1")
        with log.open("wb") as out:
            result = subprocess.run([str(python), "-I", str(worker), str(request), str(response)],
                                    cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=subprocess.STDOUT, timeout=7200,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        record = json.loads(response.read_text(encoding="utf-8")) if response.is_file() else {}
        if result.returncode or not record.get("ok"):
            raise RuntimeError(str(record.get("error") or "WanGP не завершил задачу")[:1500] + "; журнал: " + str(log))
        generated = Path(record["file"]).resolve()
        if not generated.is_relative_to(work.resolve()) or generated.suffix.lower() not in VIDEO_EXTS:
            raise RuntimeError("WanGP вернул недопустимый путь")
        actual = media.duration(settings, generated)
        if actual < item["seconds"] - 0.25:
            raise RuntimeError("Результат короче оригинала; исходник сохранён")
        target = folder / (token + ".mp4")
        # Keep the user's original soundtrack, not newly synthesized speech.
        media.run(settings, "-i", generated, "-i", source, "-map", "0:v:0", "-map", "1:a:0?",
                  "-t", item["seconds"], "-c:v", "libx264", "-pix_fmt", "yuv420p",
                  "-c:a", "aac", "-metadata", "comment=AI-edited video, AI Video Studio / WanGP", target)
        info = media.probe(settings, target)
        video = next(s for s in info["streams"] if s.get("codec_type") == "video")
        item["results"].append({"file": target.name, "width": video["width"], "height": video["height"],
                                "seconds": float(info["format"]["duration"]),
                                "engine": record["model"], "seed": record["seed"],
                                "visual_review": "required"})
        item.update(state="completed", error="")
    except Exception as exc:
        item.update(state="failed", error=str(exc)[:2000])
        raise
    finally:
        store.save("edits", item)
