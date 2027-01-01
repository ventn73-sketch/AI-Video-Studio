"""Local service adapters. No remote inference, no automatic model download."""
from __future__ import annotations

import copy
import json
import random
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .settings import ROOT, local, on_g

NEG = "deformed anatomy, extra limbs, flicker, inconsistent identity, text, watermark, blurry"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("Переадресации локального API запрещены")


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def req(url, payload=None, timeout=10):
    parts = urllib.parse.urlsplit(url)
    local(urllib.parse.urlunsplit((parts.scheme, parts.netloc, "", "", "")))
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    with OPENER.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def plan(settings, project):
    url = local(settings.data["qwen_url"])
    models = req(url + "/models")["data"]
    available = [m["id"] for m in models]
    model = settings.data["qwen_model"] or next((m for m in available if "qwen4" in m.lower().replace("-", "").replace(" ", "")), "")
    if model not in available:
        raise RuntimeError("Запустите Qwen4 на локальном сервере и проверьте его ID в настройках")
    cinema = project.get("cinema", False)
    count = min(12,max(2,(project["duration"]+2)//3)) if cinema else (project["duration"] + 5) // 6
    q, r = divmod(project["duration"], count)
    durations = [q + (i < r) for i in range(count)]
    cast = [{"id": c["id"], "name": c["name"], "description": c["description"]} for c in project["characters"]]
    prompt = (
        "Ты режиссёр и сценарист. Только строгий JSON: "
        '{"scenes":[{"title":"название на русском","prompt":"detailed English cinematic visual prompt","character_ids":[],"voice":"русские слова или пустая строка","sfx":"описание шумов"}],"music_prompt":"English original instrumental score description"}. '
        f"Ровно {count} сцен, по длительности {durations} секунд. Не вставляй титры. "
        "Сохранить внешность, одежду, непрерывность действий. В каждой сцене не более одного основного действия. "
        "Для персонажей используй только полученные id. Голос должен умещаться в сцену, не более двух слов в секунду. "
        "Музыка только оригинальная, без копирования произведений. "
    )
    if cinema:
        prompt += (" Для каждого видимого персонажа укажи его id ровно один раз в character_ids в порядке слева направо. "
                   "Поле blocking: коротко по-английски укажи имя, место и направление взгляда каждого, состояние реквизита. "
                   "Соблюдай указания continuity во всех планах, сохраняй направление движения. "
                   "КИНОРЕЖИМ: чередуй общий план для места, средний для действия и крупный план для узнаваемого лица. "
                   "Каждая короткая сцена имеет собственную, самостоятельную композицию, одинаковый свет, одежду и персонажей. "
                   "Дополнительно у каждой сцены поле keyframe_prompt: английское описание СТАТИЧЕСКОГО первого кадра, "
                   "кадрирование, фокусное расстояние, свет, положение персонажей ДО движения. "
                   "Поле prompt описывает только движение из этого первого кадра, без резких смен места. "
                   "Поле shot: русский тип плана (общий, средний, крупный, деталь).")
    payload = {"model": model, "messages": [{"role":"system","content":prompt},
               {"role":"user","content":json.dumps({"idea":project["idea"],"cast":cast,"continuity":project.get("continuity","")}, ensure_ascii=False)}],
               "temperature":0.4,"max_tokens":6000,"chat_template_kwargs":{"enable_thinking":False}}
    message = req(url + "/chat/completions", payload, 300)["choices"][0]["message"]["content"]
    decoder = json.JSONDecoder()
    answer = None
    for i,c in enumerate(message or ""):
        if c == "{":
            try:
                value, _ = decoder.raw_decode(message[i:])
                if isinstance(value, dict) and "scenes" in value:
                    answer = value
                    break
            except ValueError:
                pass
    if not answer or not isinstance(answer["scenes"], list) or len(answer["scenes"]) != count:
        raise ValueError("Qwen4 вернул некорректную раскадровку; повторите планирование")
    scenes = []
    for index, shot in enumerate(answer["scenes"]):
        if not isinstance(shot, dict) or not str(shot.get("prompt", "")).strip():
            raise ValueError("Пустая сцена в ответе Qwen4")
        ids = shot.get("character_ids", [])
        if not isinstance(ids, list) or any(i not in {c["id"] for c in cast} for i in ids):
            raise ValueError("Неизвестный персонаж в сценарии")
        ids = list(dict.fromkeys(ids))
        scenes.append({"blocking":str(shot.get("blocking") or "")[:1000] if cinema else "", "id": uuid.uuid4().hex, "title": str(shot.get("title") or f"Сцена {index+1}")[:200],
                       "prompt": str(shot["prompt"])[:6000], "seconds": durations[index],
                       "character_ids": ids, "voice": str(shot.get("voice") or "")[:2000],
                       "sfx": str(shot.get("sfx") or "")[:1000], "clip": "", "preview": "", "voice_file": "",
                       "keyframe": "", "keyframe_prompt":str(shot.get("keyframe_prompt") or shot["prompt"])[:6000],
                       "shot":str(shot.get("shot") or "")[:100]})
    return scenes, str(answer.get("music_prompt") or "Original atmospheric cinematic instrumental")[:1000]


def ltx_graph(prompt, duration, filename, image, reference, seed, size=(576,1024), fps=16):
    graph = json.loads((ROOT / "LTX25_FAST_API.json").read_text(encoding="utf-8"))
    graph["5514:3059"]["inputs"]["width"],graph["5514:3059"]["inputs"]["height"] = size
    graph["5508"]["inputs"]["value"] = prompt
    graph["5509"]["inputs"]["value"] = NEG
    if fps not in (16, 24):
        raise ValueError("Для LTX выберите 16 или 24 кадра/с")
    graph["5511"]["inputs"]["value"] = fps
    graph["5512"]["inputs"]["value"] = int(duration)
    graph["2004"]["inputs"]["image"] = image
    graph["5014:5506"]["inputs"]["value"] = bool(reference)
    graph["5516:4832"]["inputs"]["noise_seed"] = seed
    graph["4852"]["inputs"]["filename_prefix"] = filename
    # Route exclusively to local CLIP encoders; remove paid Gemma API even as inactive branches.
    graph["5014:5558"]["inputs"] = {"switch":False, "on_false":["5014:1241",0], "on_true":["5014:1241",0]}
    graph["5014:5560"]["inputs"] = {"switch":False, "on_false":["5014:1241",1], "on_true":["5014:1241",1]}
    for node in ("5014:5504", "5014:5505", "5014:5557"):
        graph.pop(node, None)
    # Skip the prompt-expander (director already produced the prompt).
    graph["5014:2483"]["inputs"]["text"] = ["5508", 0]
    for node in ("5014:5556","5014:5555","5014:5549","5014:5546","5575:5572"):
        graph.pop(node, None)
    return graph


def wan_graph(config, prompt, duration, filename, image=None, seed=42, size=(576,1024)):
    """Native two-stage WAN 2.2 14B graph. Use installed checkpoint names, never download."""
    if not all(config.get(x) for x in ("high","low","clip","vae")):
        raise ValueError("Выберите имеющиеся high/low WAN, CLIP и VAE в настройках")
    steps = int(config.get("steps", 8))
    switch = int(config.get("switch", 4))
    if not 2 <= steps <= 50 or not 0 < switch < steps:
        raise ValueError("Некорректное разделение шагов WAN")
    graph = {}
    def n(id, cls, **inputs):
        graph[str(id)] = {"class_type": cls, "inputs":inputs}
        return [str(id),0]
    high = n(1,"UNETLoader",unet_name=config["high"],weight_dtype="default")
    low = n(2,"UNETLoader",unet_name=config["low"],weight_dtype="default")
    high = n(3,"ModelSamplingSD3",model=high,shift=float(config.get("shift",5)))
    low = n(4,"ModelSamplingSD3",model=low,shift=float(config.get("shift",5)))
    clip = n(5,"CLIPLoader",clip_name=config["clip"],type="wan",device="default")
    vae = n(6,"VAELoader",vae_name=config["vae"])
    pos = n(7,"CLIPTextEncode",clip=clip,text=prompt)
    neg = n(8,"CLIPTextEncode",clip=clip,text=NEG)
    shape = dict(width=size[0],height=size[1],length=(int(duration)*16//4)*4+1,batch_size=1)
    if image:
        ref=n(9,"LoadImage",image=image)
        n(10,"WanImageToVideo",positive=pos,negative=neg,vae=vae,start_image=ref,**shape)
        pos,neg,latent=["10",0],["10",1],["10",2]
    else:
        latent=n(10,"EmptyHunyuanLatentVideo",**shape)
    params = dict(positive=pos,negative=neg,steps=steps,cfg=float(config.get("cfg",1)),
                  sampler_name="euler",scheduler="simple",noise_seed=seed)
    samples=n(11,"KSamplerAdvanced",model=high,add_noise="enable",latent_image=latent,
              start_at_step=0,end_at_step=switch,return_with_leftover_noise="enable",**params)
    samples=n(12,"KSamplerAdvanced",model=low,add_noise="disable",latent_image=samples,
              start_at_step=switch,end_at_step=steps,return_with_leftover_noise="disable",**params)
    images=n(13,"VAEDecode",samples=samples,vae=vae)
    video=n(14,"CreateVideo",images=images,fps=16)
    n(15,"SaveVideo",video=video,filename_prefix=filename,format="mp4",codec="h264")
    return graph


def output_file(history, directory):
    directory = on_g(Path(directory))
    for node in history.get("outputs", {}).values():
        for key in ("videos","gifs","images","sonder_video"):
            for item in node.get(key, []):
                if not isinstance(item, dict) or item.get("type","output") != "output":
                    continue
                path = (directory / item.get("subfolder","") / item.get("filename","")).resolve()
                if directory not in path.parents:
                    raise ValueError("Выходной файл вне каталога ComfyUI")
                if path.suffix.lower() == ".mp4" and path.is_file() and path.stat().st_size:
                    return path
    raise RuntimeError("ComfyUI не вернул готовый MP4 в output")


def validate_graph(graph, info, *, include_choices=True):
    missing = sorted({v["class_type"] for v in graph.values()} - set(info))
    if missing:
        raise RuntimeError("Отсутствуют узлы ComfyUI: " + ", ".join(missing))
    # Check only model dropdowns; other node inputs are validated by ComfyUI on submission.
    if include_choices:
        for node in graph.values():
            for key, val in node["inputs"].items():
                if key not in {"unet_name","clip_name","vae_name"}:
                    continue
                options = info[node["class_type"]].get("input",{}).get("required",{}).get(key,[])
                if options and isinstance(options[0], list) and val not in options[0]:
                    raise RuntimeError(f"Не найдены локальные веса: {val}")


def release_comfy(settings):
    for engine in settings.data["engines"].values():
        try:
            queue = req(engine["url"] + "/queue")
            if not queue.get("queue_running") and not queue.get("queue_pending"):
                req(engine["url"] + "/free", {"unload_models":True,"free_memory":True})
        except Exception:
            pass


def render(settings, engine_id, prompt, seconds, dest, reference=None, timeout=3600, size=(576,1024), *, fps=16, seed=None):
    if size not in ((576,1024),(1024,576)):
        raise ValueError("Неподдерживаемый формат видео")
    config = settings.data["engines"][engine_id]
    url = local(config["url"])
    folder = on_g(Path(config["input"]))
    if not folder.is_dir():
        raise FileNotFoundError(f"Отсутствует каталог ComfyUI input: {folder}")
    token = uuid.uuid4().hex
    copied = None
    image = None
    try:
        if reference:
            path = Path(reference)
            copied = folder / ("studio2_" + token + path.suffix.lower())
            shutil.copy2(path,copied)
            image = copied.name
        elif engine_id == "ltx":
            # LTX workflow retains a required image loader even in T2V bypass mode.
            copied = folder / ("studio2_" + token + ".png")
            import struct,zlib
            def chunk(tag, data):
                return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)
            copied.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",64,64,8,2,0,0,0))+
                               chunk(b"IDAT",zlib.compress((b"\0"+b"\x80"*192)*64))+chunk(b"IEND",b""))
            image = copied.name
        if seed is None:
            seed = random.SystemRandom().randrange(2**32)
        graph = (ltx_graph(prompt,seconds,"Studio2_"+token,image,bool(reference),seed,size,fps)
                 if engine_id == "ltx" else wan_graph(config,prompt,seconds,"Studio2_"+token,image,seed,size))
        validate_graph(graph,req(url+"/object_info",timeout=30))
        response = req(url+"/prompt",{"prompt":graph},timeout=60)
        id = response.get("prompt_id")
        if not id or response.get("node_errors"):
            raise RuntimeError("ComfyUI отклонил граф: " + str(response)[:2000])
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            history = req(url+"/history/"+urllib.parse.quote(id,safe=""),timeout=30).get(id)
            if history:
                status = history.get("status",{})
                if status.get("status_str") == "error":
                    raise RuntimeError("Ошибка ComfyUI: "+str(status.get("messages"))[-2000:])
                if status.get("completed") or status.get("status_str")=="success":
                    path = output_file(history,config["output"])
                    shutil.copy2(path,dest)
                    return dest
            time.sleep(3)
        raise TimeoutError("Истекло ожидание видеогенерации; проверьте очередь ComfyUI")
    finally:
        if copied and not locals().get("id"):
            copied.unlink(missing_ok=True)
        elif copied and locals().get("history") and locals().get("status",{}).get("completed"):
            copied.unlink(missing_ok=True)


def voice(settings,text,description,dest,reference=None):
    python=on_g(Path(settings.data["voxcpm_python"]))
    model=on_g(Path(settings.data["voxcpm_model"]))
    if not python.is_file() or not model.is_dir():
        raise FileNotFoundError("Укажите существующие Python VoxCPM2 и веса на G:")
    if reference and Path(reference).suffix.lower()!=".wav":
        from . import media
        converted=dest.with_name(dest.stem+"_reference.wav")
        media.run(settings,"-i",reference,"-ac",1,"-ar",48000,converted)
        reference=converted
    request=dest.with_suffix(".json")
    request.write_text(json.dumps({"text":text,"voice_description":description,
         "reference_wav_path":str(reference) if reference else ""},ensure_ascii=False),encoding="utf-8")
    env=settings.env()
    env["VOXCPM_MODEL"]=str(model)
    result=subprocess.run([str(python),str(ROOT/"tools/voxcpm2/synthesize.py"),str(request),str(dest)],
        env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=1200)
    if result.returncode or not dest.exists() or dest.stat().st_size<=44:
        raise RuntimeError("VoxCPM2: "+result.stderr[-3000:])
    return dest


def music(settings, prompt, duration, dest):
    url=local(settings.data["ace_url"])
    result=req(url+"/release_task",{"prompt":prompt,"lyrics":"[Instrumental]","audio_duration":duration,
               "thinking":False,"batch_size":1,"audio_format":"wav","inference_steps":8},60)
    id=result["data"]["task_id"]
    deadline=time.monotonic()+1200
    while time.monotonic()<deadline:
        rows=req(url+"/query_result",{"task_id_list":[id]},30).get("data",[])
        for row in rows:
            status=int(row.get("status",0))
            if status==2:
                raise RuntimeError("ACE-Step: ошибка генерации "+str(row.get("result"))[:1000])
            if status==1:
                data=row.get("result",[])
                if isinstance(data,str):
                    data=json.loads(data)
                file=data[0]["file"]
                # Only same local server, never fetch absolute off-host URLs.
                if not file.startswith("/v1/audio?"):
                    raise ValueError("Неожиданный путь ACE-Step")
                with OPENER.open(url+file,timeout=120) as response, dest.open("wb") as stream:
                    shutil.copyfileobj(response,stream)
                if dest.stat().st_size<=44:
                    raise RuntimeError("ACE-Step вернул пустое аудио")
                return dest
        time.sleep(3)
    raise TimeoutError("ACE-Step: тайм-аут")
