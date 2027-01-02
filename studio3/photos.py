"""Local image workspace. Explicit imports, non-destructive outputs."""
from __future__ import annotations

import base64
import secrets
import uuid
from pathlib import Path

from . import engines, keyframes, lora, sdphoto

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
    engine=body.get("engine","flux2")
    if aspect not in ASPECTS or engine not in {"flux2","sdxl"}:
        raise ValueError("Неизвестный формат или движок фото")
    refs = body.get("refs",[])
    if not isinstance(refs,list) or len(refs)>4:
        raise ValueError("До четырёх референсов")
    # Only explicit selections from the studio's own library. Never scan disks.
    character_id = body.get("character_id")
    character_refs = []
    if character_id:
        if body.get("reference_authorized") is not True:
            raise ValueError("Подтвердите право на использование референсов персонажа")
        character = store.get("characters", character_id)
        names = [character.get(k) for k in ("photo", "angle", "profile")]
        if not names[0]:
            raise ValueError("Добавьте основное фото персонажа в библиотеке")
        for name in filter(None, names):
            ref = store.asset("characters", character_id, name)
            if ref.suffix.lower() not in IMAGE_EXTS or ref.stat().st_size > 30 * 1024 * 1024:
                raise ValueError("Неверный файл референса персонажа")
            character_refs.append(ref)
        if len(character_refs) + len(refs) > 4:
            raise ValueError("Не более четырёх референсов вместе с ракурсами персонажа")
    checkpoint=body.get("checkpoint") or ""
    adapter=body.get("lora") or ""
    strength=body.get("lora_strength",.75)
    lora.validate_selection(engine,checkpoint,adapter,strength)
    if engine=="sdxl" and (refs or character_id):
        raise ValueError("SDXL пока только текст → фото; для референсов выберите FLUX.2")
    seed = body.get("seed")
    if seed is None:
        seed = secrets.randbits(32)
    if type(seed) is not int or not 0<=seed<2**32:
        raise ValueError("Seed от 0 до 4294967295")
    pid = uuid.uuid4().hex
    item = dict(id=pid, prompt=prompt, aspect=aspect, engine=engine, seed=seed,
                private=bool(body.get("private")), refs=[], results=[], state="new",error="")
    if engine=="sdxl":
        item.update(checkpoint=checkpoint,lora=adapter,lora_strength=strength)
    # Snapshot the chosen references so later library edits cannot change a job.
    item["refs"] = [
        input_image(store,"photos",pid,dict(name=r.name,data=base64.b64encode(r.read_bytes()).decode("ascii")))
        for r in character_refs
    ]
    item["refs"].extend(input_image(store,"photos",pid,r) for r in refs)
    if character_id:
        item["character_id"] = character_id
    return store.save("photos",item)


def wardrobe(store, body):
    """Ordinary virtual try-on: a source portrait and a separate garment reference."""
    if body.get("authorized") is not True:
        raise ValueError("Подтвердите право на использование обоих изображений")
    if body.get("category") not in ("jacket", "shirt", "dress", "suit", "trousers"):
        raise ValueError("Выберите вид одежды")
    labels = {"jacket":"jacket or coat", "shirt":"shirt or blouse", "dress":"dress",
              "suit":"complete suit", "trousers":"trousers"}
    refs = [body.get("person"), body.get("garment")]
    if any(not isinstance(ref, dict) or Path(str(ref.get("name",""))).suffix.lower() not in IMAGE_EXTS for ref in refs):
        raise ValueError("Нужны исходный портрет и фото предмета одежды")
    prompt = ("Photorealistic virtual clothing try-on. Image 1 is the fully clothed person; "
              "Image 2 shows the replacement " + labels[body["category"]] + ". "
              "Dress the person in the garment shown in Image 2. Preserve the face, identity, pose, "
              "body proportions, background and lighting. Keep the person fully clothed. "
              "Respect garment fabric, seams and fit. Natural fashion photography.")
    return create(store, {"prompt":prompt, "refs":refs, "aspect":body.get("aspect","portrait")})


def render(pipeline,pid):
    store=pipeline.store
    p=store.get("photos",pid)
    try:
        p.update(state="rendering",error="")
        store.save("photos",p)
        refs=[store.asset("photos",pid,x) for x in p["refs"]]
        seed=p["seed"] if not p["results"] else secrets.randbits(32)
        name=uuid.uuid4().hex+".png"
        dest=store.directory("photos",pid)/name
        if p.get("engine")=="sdxl":
            pipeline.services.stop_except()
            sdphoto.generate(pipeline.settings,p["prompt"],dest,p["checkpoint"],p["lora"],p["lora_strength"],ASPECTS[p["aspect"]],seed)
        else:
            pipeline.services.ensure("ltx")
            if not keyframes.available(pipeline.settings):
                raise RuntimeError("FLUX.2: отсутствуют локальные модели или необходимые узлы")
            keyframes.generate(pipeline.settings,p["prompt"],dest,refs,ASPECTS[p["aspect"]],seed=seed)
        if not dest.is_file():
            raise RuntimeError("Движок не вернул изображение")
        p["results"].append({"file":name,"seed":seed})
        p["state"]="completed"
        store.save("photos",p)
        if p.get("engine")!="sdxl":engines.release_comfy(pipeline.settings)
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
