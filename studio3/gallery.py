"""Read-only catalogue of published Studio outputs and explicitly imported MP4s."""
from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path
from .settings import on_g
from . import media


def entries(store):
    result = []
    seen = set()

    def add(group, item, file, title, engine, duration=None, width=None, height=None):
        if not isinstance(file, str) or Path(file).suffix.lower() != ".mp4":
            return
        key = (group, item.get("id"), file)
        if key in seen:
            return
        try:
            path = on_g(store.asset(group, item["id"], file))
            if not path.is_relative_to(store.root.resolve()):
                return
            stat = path.stat()
        except (ValueError, OSError, KeyError):
            return
        if not stat.st_size:
            return
        seen.add(key)
        result.append(dict(group=group, id=item["id"], file=file, title=str(title)[:160],
                           engine=str(engine)[:80], duration=duration, width=width, height=height,
                           bytes=stat.st_size, modified=stat.st_mtime))

    for item in store.list("projects"):
        qc = item.get("qc") or {}
        engine = {"ltx":"LTX-2.5", "wan":"WAN 2.2"}.get(item.get("engine"), "Фильм")
        add("projects", item, item.get("final"), item.get("idea") or "Фильм", engine,
            qc.get("duration_seconds", item.get("duration")), qc.get("width"), qc.get("height"))
    for item in store.list("h3"):
        for index, r in enumerate(item.get("results", []), 1):
            engine = "FastH3" if "fast" in str(r.get("model", item.get("mode", ""))).lower() else "MiniMax H3"
            add("h3", item, r.get("file"), f'{item.get("title","MiniMax H3")} · дубль {index}', engine,
                r.get("duration"), r.get("width"), r.get("height"))
    for item in store.list("edits"):
        # Private projects are never surfaced here (even when temporarily unlocked).
        if item.get("private"):
            continue
        for index, r in enumerate(item.get("results", []), 1):
            add("edits", item, r.get("file"), f'{item.get("title","Монтаж")} · дубль {index}',
                "Видеоредактор", r.get("seconds"), r.get("width"), r.get("height"))
    for item in store.list("gallery"):
        add("gallery", item, item.get("file"), item.get("title") or "Импортированный MP4",
            "Импорт", item.get("duration"), item.get("width"), item.get("height"))
    return sorted(result, key=lambda r: r["modified"], reverse=True)


def locate(store, group, project_id, filename):
    if not any((r["group"], r["id"], r["file"]) == (group, project_id, filename) for r in entries(store)):
        raise ValueError("Готовое видео не найдено")
    return store.asset(group, project_id, filename)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def import_file(store, filename, title=None):
    """Import only an explicitly selected, valid local MP4; no disk scanning."""
    source = on_g(Path(filename))
    if source.suffix.lower() != ".mp4" or not source.is_file() or not source.stat().st_size:
        raise ValueError("Выберите готовый MP4 на диске G:")
    checksum = digest(source)
    for item in store.list("gallery"):
        if item.get("sha256") == checksum:
            try:
                store.asset("gallery", item["id"], item["file"])
                return item
            except (OSError, ValueError, KeyError):
                pass
    info = media.probe(store.settings, source)
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    duration = float(info.get("format", {}).get("duration", 0))
    if not video or not 0 < duration < 24*3600:
        raise ValueError("Файл не является корректным видео")
    pid = uuid.uuid4().hex
    folder = store.directory("gallery", pid)
    folder.mkdir(parents=True, exist_ok=False)
    target = folder / "video.mp4"
    try:
        shutil.copyfile(source, target)
        if digest(target) != checksum:
            raise RuntimeError("Файл изменился при копировании")
        return store.save("gallery", dict(id=pid, title=str(title or source.stem)[:160], file=target.name,
            sha256=checksum, duration=duration, width=video.get("width"), height=video.get("height")))
    except Exception:
        if target.exists():
            target.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()
        raise
