from __future__ import annotations

import base64
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from .settings import atomic_json

ID = re.compile(r"^[0-9a-f]{32}$")
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".wav", ".mp3", ".flac", ".m4a", ".mp4", ".mov", ".mkv", ".webm"}


def ident(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Неверный идентификатор")
    return value


class Store:
    def __init__(self, settings):
        self.settings = settings
        self.root = settings.home
        self.db = self.root / "queue.sqlite3"
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, project TEXT NOT NULL, action TEXT NOT NULL,
                state TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            if "scene" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
                db.execute("ALTER TABLE jobs ADD COLUMN scene TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE jobs SET state='interrupted' WHERE state='running'")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def directory(self, group, id):
        if group not in ("characters", "projects", "photos", "edits", "h3", "gallery"):
            raise ValueError("Неверная папка")
        return self.root / group / ident(id)

    def get(self, group, id):
        return json.loads((self.directory(group, id) / "data.json").read_text(encoding="utf-8"))

    def save(self, group, item):
        atomic_json(self.directory(group, item["id"]) / "data.json", item)
        return item

    def list(self, group):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(
            (self.root/group).glob("*/data.json"), key=lambda p: p.stat().st_mtime, reverse=True)]

    def upload(self, group, id, name, encoded):
        ext = Path(name).suffix.lower()
        if ext not in MEDIA_EXT or (ext in {".mp4", ".mov", ".mkv", ".webm"} and group != "edits"):
            raise ValueError("Неподдерживаемый формат медиа")
        data = base64.b64decode(encoded, validate=True)
        if not data or len(data) > 30 * 1024 * 1024:
            raise ValueError("Максимум 30 МиБ")
        folder = self.directory(group, id)
        folder.mkdir(parents=True, exist_ok=True)
        filename = uuid.uuid4().hex + ext
        (folder / filename).write_bytes(data)
        return filename

    def asset(self, group, id, filename):
        if not filename or Path(filename).name != filename or "/" in filename or "\\" in filename:
            raise ValueError("Неверный файл")
        folder = self.directory(group, id).resolve()
        path = (folder / filename).resolve()
        if path.parent != folder or path.name == "data.json" or not path.is_file():
            raise FileNotFoundError(filename)
        return path

    def character(self, body):
        if body.get("id") and self.active(body["id"]):
            raise ValueError("Дождитесь окончания задачи персонажа")
        old = self.get("characters", body["id"]) if body.get("id") else {"id": uuid.uuid4().hex}
        name = str(body.get("name", "")).strip()[:100]
        desc = str(body.get("description", "")).strip()[:5000]
        if not name or not desc:
            raise ValueError("Укажите имя и описание внешности")
        # Keep legacy photo as the primary reference for existing projects.
        if (body.get("angle") or body.get("profile")) and not (body.get("photo") or old.get("photo")):
            raise ValueError("Сначала добавьте основное фото")
        for key in ("angle", "profile"):
            if body.get("clear_" + key) or body.get("photo"):
                old.pop(key, None)
        for field in ("photo", "angle", "profile", "voice"):
            if body.get(field):
                if field == "voice" and not body.get("voice_consent"):
                    raise ValueError("Для образца голоса подтвердите согласие владельца")
                asset = body[field]
                ext = Path(asset["name"]).suffix.lower()
                allowed = {".jpg", ".jpeg", ".png", ".webp"} if field != "voice" else {".wav", ".mp3", ".flac", ".m4a"}
                if ext not in allowed:
                    raise ValueError("Неверный формат " + field)
                old[field] = self.upload("characters", old["id"], asset["name"], asset["data"])
                old.pop("portrait" if field!="voice" else "voice_preview",None)
        if old.get("voice_description") != str(body.get("voice_description", "естественный голос"))[:1000]:
            old.pop("voice_preview",None)
        old.update(name=name, description=desc, voice_description=str(body.get("voice_description", "естественный голос"))[:1000])
        return self.save("characters", old)

    def project(self, body):
        idea = str(body.get("idea", "")).strip()
        if not idea or len(idea) > 10000:
            raise ValueError("Введите идею (до 10 000 символов)")
        duration = int(body.get("duration", 15))
        if not 4 <= duration <= 60:
            raise ValueError("Длительность от 4 до 60 секунд")
        chars = [self.get("characters", id) for id in body.get("characters", [])]
        if len({c["id"] for c in chars}) != len(chars):
            raise ValueError("Персонаж выбран дважды")
        if len(chars) > 8:
            raise ValueError("Не более восьми персонажей")
        engine = body.get("engine", "ltx")
        if engine not in ("ltx", "wan"):
            raise ValueError("Неизвестный движок")
        aspect=body.get("aspect","portrait")
        if aspect not in ("portrait","landscape"):
            raise ValueError("Неизвестное соотношение сторон")
        item = {"id": uuid.uuid4().hex, "idea": idea, "duration": duration,
                "engine": engine, "characters": chars, "scenes": [], "state": "new",
                "aspect":aspect,"cinema":bool(body.get("cinema",False)),
                "narration": bool(body.get("narration", True)), "music": bool(body.get("music", False)),
                "native_audio": bool(body.get("native_audio", True)),
                "voice_description": str(body.get("voice_description", "Тёплый естественный мужской русский голос"))[:1000],
                "foley": "", "final": "", "error": ""}
        if item["cinema"]:
            item["continuity"] = str(body.get("continuity") or "").strip()[:1500]
            if body.get("set_photo"):
                asset = body["set_photo"]
                if Path(asset["name"]).suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
                    raise ValueError("Нужна фотография локации")
                item["set_photo"] = self.upload("projects", item["id"], asset["name"], asset["data"])
        for field in ("foley", "music_file"):
            if body.get(field):
                value = body[field]
                item[field] = self.upload("projects", item["id"], value["name"], value["data"])
        return self.save("projects", item)

    def enqueue(self, project, action, scene=""):
        ident(project)
        if action not in {"plan", "render", "auto", "export", "portrait", "voice_preview", "frame", "take", "photo_render", "video_edit", "h3_render"}:
            raise ValueError("Неизвестная задача")
        data = self.get("h3" if action=="h3_render" else "edits" if action=="video_edit" else "photos" if action=="photo_render" else "characters" if action in ("portrait","voice_preview") else "projects", project)
        if action in {"frame", "take"}:
            from .continuity import find_scene
            shot = find_scene(data, scene)
            if not data.get("cinema") or (action == "take" and not shot.get("keyframe")):
                raise ValueError("Для видеодубля нужен первый кадр в кинорежиме")
        else:
            scene = ""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM jobs WHERE project=? AND state IN ('queued','running')", (project,)).fetchone():
                raise ValueError("Задача уже в очереди")
            job = uuid.uuid4().hex
            db.execute("INSERT INTO jobs(id,project,action,state,scene) VALUES (?,?,?,'queued',?)", (job,project,action,scene))
        return job

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET state='running' WHERE id=?", (row["id"],))
                return dict(row)

    def finish(self, job, state, error=""):
        with self.connect() as db:
            db.execute("UPDATE jobs SET state=?, error=? WHERE id=?", (state, error, job))

    def jobs(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY rowid DESC LIMIT 100")]

    def active(self, project):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM jobs WHERE project=? AND state IN ('queued','running')",(project,)).fetchone() is not None

    def cancel(self,job):
        with self.connect() as db:
            result=db.execute("UPDATE jobs SET state='cancelled' WHERE id=? AND state='queued'",(ident(job),))
            if result.rowcount != 1:
                raise ValueError("Можем отменить только ожидающую задачу")
