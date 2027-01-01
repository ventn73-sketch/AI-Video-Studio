"""Manual H3 generation jobs with an explicit model profile and offline worker."""
from __future__ import annotations
import json
import os
import subprocess
import uuid
from pathlib import Path

from . import h3_worker, media, photos, video_edits
from .settings import atomic_json

NAMES={"quality":"MiniMax H3 FL2VA 33B (INT8)","fast":"FastH3 Omni 20B (NVFP4)"}


def create(store,body):
    mode=body.get("mode")
    prompt=str(body.get("prompt") or "").strip()
    refs=body.get("refs",[])
    seconds=body.get("seconds",5)
    seed=body.get("seed")
    if mode not in NAMES or not prompt or len(prompt)>6000 or type(seconds) is not int or not 4<=seconds<=8:
        raise ValueError("Выберите H3, описание и длительность 4–8 секунд")
    if seed is not None and (type(seed) is not int or not 0<=seed<=2**32-1):
        raise ValueError("Seed должен быть целым числом от 0 до 4294967295")
    if not isinstance(refs,list) or len(refs)>(2 if mode=="quality" else 3) or (mode=="fast" and not refs):
        raise ValueError("Полная версия: до двух начального/конечного кадров; быстрая: 1–3 референса")
    if refs and body.get("authorized") is not True:
        raise ValueError("Подтвердите права и необходимые согласия на референсы")
    if body.get("synthetic_notice") is not True:
        raise ValueError("Подтвердите использование модели согласно лицензии и маркировку ИИ")
    pid=uuid.uuid4().hex
    item={"id":pid,"mode":mode,"title":NAMES[mode],"prompt":prompt,"seconds":seconds,"seed":seed,
          "portrait":body.get("portrait") is True,"refs":[],"results":[],"state":"new","error":""}
    item["refs"]=[photos.input_image(store,"h3",pid,ref) for ref in refs]
    return store.save("h3",item)


def runtime_env(settings,work):
    env=settings.env()
    runtime=settings.home / "cache" / "wangp-runtime"
    runtime.mkdir(parents=True,exist_ok=True)
    for key,sub in {"LOCALAPPDATA":"localappdata","APPDATA":"appdata","NUMBA_CACHE_DIR":"numba",
                    "GRADIO_TEMP_DIR":"gradio","HOMEPATH":"home","HOME":"home","USERPROFILE":"home"}.items():
        p=runtime/sub
        p.mkdir(exist_ok=True)
        env[key]=str(p)
    env["HF_HUB_OFFLINE"]="1"
    env["TRANSFORMERS_OFFLINE"]="1"
    env["PYTHONDONTWRITEBYTECODE"]="1"
    env["PATH"]=str(Path(settings.executable("ffmpeg")).parent)+os.pathsep+env.get("PATH","")
    return env


def render(pipeline,pid):
    store,settings=pipeline.store,pipeline.settings
    item=store.get("h3",pid)
    folder=store.directory("h3",pid)
    try:
        root,python=video_edits.config(settings)
        missing=h3_worker.missing_files(root,item["mode"])
        if missing:
            raise RuntimeError("Установка H3 ещё не завершена: "+", ".join(missing))
        pipeline.services.stop_except()
        token=uuid.uuid4().hex
        work=folder/token
        work.mkdir()
        req=work/"request.json"
        response=work/"result.json"
        log=work/"worker.log"
        record=dict(root=str(root),output=str(work),mode=item["mode"],prompt=item["prompt"],
                    seconds=item["seconds"],portrait=item["portrait"],seed=item.get("seed"),
                    refs=[str(store.asset("h3",pid,name)) for name in item["refs"]])
        atomic_json(req,record)
        item.update(state="rendering",error="")
        store.save("h3",item)
        worker=Path(h3_worker.__file__).with_suffix(".py")
        with log.open("wb") as handle:
            result=subprocess.run([str(python),"-I",str(worker),str(req),str(response)],cwd=str(root),
                env=runtime_env(settings,work),stdout=handle,stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,timeout=14400,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        report=json.loads(response.read_text(encoding="utf-8")) if response.is_file() else {}
        if result.returncode or not report.get("ok"):
            raise RuntimeError(str(report.get("error") or "WanGP не завершил задачу")[:1500]+"; журнал: "+str(log))
        generated=Path(report["file"]).resolve()
        if not generated.is_relative_to(work.resolve()) or not generated.is_file() or generated.suffix.lower() not in {".mp4",".mov",".mkv",".webm"}:
            raise RuntimeError("Недопустимый результат WanGP")
        info=media.probe(settings,generated)
        if float(info["format"]["duration"])<item["seconds"]-.25 or not any(s["codec_type"]=="audio" for s in info["streams"]):
            raise RuntimeError("Клип H3 слишком короткий или отсутствует звуковая дорожка")
        target=folder/(token+".mp4")
        media.run(settings,"-i",generated,"-map","0:v:0","-map","0:a:0","-c:v","libx264",
                  "-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",
                  "-metadata","comment=AI-generated video and audio / MiniMax H3 via WanGP",target)
        info=media.probe(settings,target)
        video=next(s for s in info["streams"] if s["codec_type"]=="video")
        item["results"].append(dict(file=target.name,model=report["model"],seed=report["seed"],
            width=video["width"],height=video["height"],duration=float(info["format"]["duration"]),visual_review="required"))
        item.update(state="completed",error="")
    except Exception as exc:
        item.update(state="failed",error=str(exc)[:2000])
        raise
    finally:
        store.save("h3",item)
