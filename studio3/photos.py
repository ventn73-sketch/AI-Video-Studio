"""Local image workspace. Explicit imports, non-destructive outputs."""
from __future__ import annotations

import secrets
import uuid
from pathlib import Path

from . import engines, keyframes

ASPECTS = {"square":(768,768),"landscape":(1024,576),"portrait":(576,1024)}
IMAGE_EXTS = {".png",".jpg",".jpeg",".webp"}


def input_image(store, group, ident, record):
    if not isinstance(record, dict) or Path(record.get("name", "")).suffix.lower() not in IMAGE_EXTS:
        raise ValueError("Выберите PNG, JPEG или WebP")
    return store.upload(group, ident, record["name"], record["data"])


def create(store, body):
    prompt = str(body.get("prompt") or "").strip()
    if not prompt or len(prompt)>6000:
        raise ValueError("Введите описание изображения")
    aspect = body.get("aspect","square")
    if aspect not in ASPECTS or body.get("engine","flux2")!="flux2":
        raise ValueError("Неизвестный формат или движок фото")
    refs = body.get("refs",[])
    if not isinstance(refs,list) or len(refs)>4:
        raise ValueError("До четырёх референсов")
    seed = body.get("seed")
    if seed is None:
        seed = secrets.randbits(32)
    if type(seed) is not int or not 0<=seed<2**32:
        raise ValueError("Seed от 0 до 4294967295")
    pid = uuid.uuid4().hex
    item = dict(id=pid, prompt=prompt, aspect=aspect, engine="flux2", seed=seed,
                private=bool(body.get("private")), refs=[], results=[], state="new",error="")
    item["refs"] = [input_image(store,"photos",pid,r) for r in refs]
    return store.save("photos",item)


def render(pipeline,pid):
    store=pipeline.store
    p=store.get("photos",pid)
    try:
        p.update(state="rendering",error="")
        store.save("photos",p)
        refs=[store.asset("photos",pid,x) for x in p["refs"]]
        pipeline.services.ensure("ltx")
        if not keyframes.available(pipeline.settings):
            raise RuntimeError("FLUX.2: отсутствуют локальные модели или необходимые узлы")
        seed=p["seed"] if not p["results"] else secrets.randbits(32)
        name=uuid.uuid4().hex+".png"
        dest=store.directory("photos",pid)/name
        keyframes.generate(pipeline.settings,p["prompt"],dest,refs,ASPECTS[p["aspect"]],seed=seed)
        if not dest.is_file():
            raise RuntimeError("Движок не вернул изображение")
        p["results"].append({"file":name,"seed":seed})
        p["state"]="completed"
        store.save("photos",p)
        engines.release_comfy(pipeline.settings)
    except Exception as exc:
        p.update(state="failed",error=str(exc)[:2000])
        store.save("photos",p)
        raise


def manual_video(store,body):
    """A direct render without llama.cpp / Qwen4."""
    prompt=str(body.get("prompt") or "").strip()
    seconds=body.get("duration",4)
    if not prompt or len(prompt)>6000 or type(seconds) is not int or not 2<=seconds<=8:
        raise ValueError("Введите движение и длительность 2–8 секунд")
    p=store.project(dict(idea=prompt,duration=max(4,seconds),engine=body.get("engine","ltx"),
        aspect=body.get("aspect","landscape"),native_audio=True,narration=False,music=False))
    scene=dict(id=uuid.uuid4().hex,title="Ручной план",prompt=prompt,seconds=seconds,
        character_ids=[],voice="",sfx="",voice_file="",clip="",preview="")
    if body.get("reference"):
        ref=input_image(store,"projects",p["id"],body["reference"])
        scene["keyframe"]=ref
        scene["keyframe_prompt"]=prompt
        p["cinema"]=True
    p.update(scenes=[scene],duration=seconds,state="planned",manual=True)
    return store.save("projects",p)
