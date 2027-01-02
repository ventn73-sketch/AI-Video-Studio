"""Isolated SDXL text-to-image using the installed ComfyUI Python, with read-only model refs.
The service's input/output/temp/user/cache all live under Studio Data, not ComfyUI.
"""
from __future__ import annotations
import os, shutil, socket, subprocess, time, uuid
from pathlib import Path
from . import engines, lora
from .settings import on_g

PORT=8196
URL=f"http://127.0.0.1:{PORT}"

def build_graph(prompt, checkpoint, adapter, strength, width, height, seed, prefix):
    if checkpoint not in lora.CHECKPOINTS.values():
        raise ValueError("Неизвестный SDXL checkpoint")
    if adapter and adapter != lora.ADAPTERS["sdxl_amateur"][0].name:
        raise ValueError("Неизвестный SDXL LoRA")
    graph={}
    def n(i,cls,**inputs):
        graph[str(i)]={"class_type":cls,"inputs":inputs};return [str(i),0]
    ck=n(1,"CheckpointLoaderSimple",ckpt_name=checkpoint)
    model,clip,vae=ck,["1",1],["1",2]
    if adapter:
        model=n(2,"LoraLoader",model=model,clip=clip,lora_name=adapter,strength_model=strength,strength_clip=strength)
        clip=["2",1]
    positive=n(3,"CLIPTextEncode",clip=clip,text=prompt)
    negative=n(4,"CLIPTextEncode",clip=clip,text=engines.NEG+", plastic skin, oversaturated, overly smooth")
    latent=n(5,"EmptyLatentImage",width=width,height=height,batch_size=1)
    steps=6 if "Lightning" in checkpoint else 25
    cfg=2.0 if "Lightning" in checkpoint else 6.0
    sample=n(6,"KSampler",model=model,positive=positive,negative=negative,latent_image=latent,seed=seed,
             steps=steps,cfg=cfg,sampler_name="dpmpp_2m",scheduler="karras",denoise=1.0)
    decoded=n(7,"VAEDecode",samples=sample,vae=vae)
    n(8,"SaveImage",images=decoded,filename_prefix=prefix)
    return graph

def gpu_check():
    r=subprocess.run(["nvidia-smi","--query-gpu=temperature.gpu,memory.free","--format=csv,noheader,nounits"],
        capture_output=True,text=True,timeout=5,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True)
    return tuple(int(v.strip()) for v in r.stdout.splitlines()[0].split(","))

def generate(settings, prompt, dest, checkpoint, adapter, strength, size, seed, timeout=900):
    lora.validate_selection("sdxl",checkpoint,adapter,strength)
    ckpt,lo=lora.resolve_sdxl(checkpoint,adapter)
    exe=on_g(lora.PORTABLE/"python_embeded"/"python.exe")
    main=on_g(lora.PORTABLE/"ComfyUI"/"main.py")
    if not exe.is_file() or not main.is_file():raise FileNotFoundError("Локальный ComfyUI Portable отсутствует")
    # Never adopt or stop an already running service.
    with socket.socket() as sock:
        sock.settimeout(.5)
        if sock.connect_ex(("127.0.0.1",PORT))==0:raise RuntimeError("Изолированный порт SDXL занят")
    temp,free=gpu_check()
    if temp>=85 or free<5500:raise RuntimeError("Освободите видеопамять для SDXL")
    runtime=on_g(settings.home/"sdxl-runtime")
    paths={k:runtime/k for k in ("input","output","temp","user")}
    for p in paths.values():p.mkdir(parents=True,exist_ok=True)
    config=runtime/"extra_model_paths.yaml"
    config.write_text("studio_sdxl:\n  base_path: "+lora.PHOTO_ROOT.as_posix()+"\n  checkpoints: checkpoints\n  loras: loras\n",encoding="utf-8")
    env=settings.env()
    env.update(PYTHONDONTWRITEBYTECODE="1",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",PYTHONIOENCODING="utf8")
    args=[str(exe),"-s",str(main),"--listen","127.0.0.1","--port",str(PORT),
          "--base-directory",str(runtime),"--input-directory",str(paths["input"]),
          "--output-directory",str(paths["output"]),"--temp-directory",str(paths["temp"]),
          "--user-directory",str(paths["user"]),"--extra-model-paths-config",str(config),
          "--disable-all-custom-nodes","--disable-api-nodes","--disable-auto-launch","--lowvram","--cpu-vae","--cache-none","--preview-method","none"]
    log=runtime/"sdxl.log"
    proc=None
    try:
        with log.open("ab") as out:
            proc=subprocess.Popen(args,cwd=str(runtime),env=env,stdout=out,stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            if proc.poll() is not None:raise RuntimeError("SDXL сервер не запустился: "+str(log))
            try:
                info=engines.req(URL+"/object_info",timeout=4)
                break
            except Exception:time.sleep(2)
        else:raise TimeoutError("SDXL сервер не отвечает")
        token="StudioSDXL_"+uuid.uuid4().hex
        graph=build_graph(prompt,ckpt,lo,strength,*size,seed,token)
        engines.validate_graph(graph,info)
        response=engines.req(URL+"/prompt",{"prompt":graph},60)
        job=response.get("prompt_id")
        if not job or response.get("node_errors"):raise RuntimeError("SDXL отклонил граф")
        deadline=time.monotonic()+timeout;hot=0
        while time.monotonic()<deadline:
            if proc.poll() is not None:raise RuntimeError("SDXL сервер завершился")
            temp,free=gpu_check();hot=hot+1 if temp>=85 else 0
            if hot>=3:raise RuntimeError("SDXL остановлен: температура GPU")
            item=engines.req(URL+"/history/"+job,timeout=15).get(job)
            if item:
                if item.get("status",{}).get("status_str")=="error":raise RuntimeError("SDXL: "+str(item["status"])[:1200])
                for node in item.get("outputs",{}).values():
                    for row in node.get("images",[]):
                        name=row.get("filename","")
                        f=(paths["output"]/row.get("subfolder","")/name).resolve()
                        if row.get("type")!="output" or not name.startswith(token) or not f.is_relative_to(paths["output"].resolve()) or not f.is_file() or f.suffix!=".png":
                            raise ValueError("Неверный результат SDXL")
                        target=on_g(Path(dest));shutil.copy2(f,target);return target
            time.sleep(3)
        raise TimeoutError("SDXL: истекло ожидание")
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=15)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
