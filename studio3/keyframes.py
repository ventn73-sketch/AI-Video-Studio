"""Local FLUX.2 Klein 4B keyframes. No partner nodes or model downloads."""
from __future__ import annotations
import shutil,time,uuid
from pathlib import Path
from . import engines
from .settings import on_g

MODEL="flux-2-klein-base-4b-fp8.safetensors"
CLIP="qwen_3_4b.safetensors"
VAE="flux2-vae.safetensors"

def build_graph(prompt, width, height, references=(), seed=0, prefix="Studio2Key"):
    if (width,height) not in {(1024,576),(576,1024),(768,768)}:
        raise ValueError("Неподдерживаемое разрешение ключевого кадра")
    graph={}
    def n(id,cls,**inputs):
        graph[str(id)]={"class_type":cls,"inputs":inputs}
        return [str(id),0]
    unet=n(1,"UNETLoader",unet_name=MODEL,weight_dtype="default")
    clip=n(2,"CLIPLoader",clip_name=CLIP,type="flux2",device="default")
    vae=n(3,"VAELoader",vae_name=VAE)
    positive=n(4,"CLIPTextEncode",clip=clip,text=prompt)
    negative=n(5,"CLIPTextEncode",clip=clip,text="illustration, cartoon, CGI, waxy plastic skin, distorted anatomy, mismatched face, text, captions, logo, watermark")
    for i,name in enumerate(references[:4]):
        k=20+i*5
        img=n(k,"LoadImage",image=name)
        img=n(k+1,"ImageScaleToTotalPixels",image=img,upscale_method="lanczos",megapixels=.45,resolution_steps=16)
        latent=n(k+2,"VAEEncode",pixels=img,vae=vae)
        positive=n(k+3,"ReferenceLatent",conditioning=positive,latent=latent)
        negative=n(k+4,"ReferenceLatent",conditioning=negative,latent=latent)
    latent=n(6,"EmptyFlux2LatentImage",width=width,height=height,batch_size=1)
    noise=n(7,"RandomNoise",noise_seed=seed)
    sampler=n(8,"KSamplerSelect",sampler_name="euler")
    sigmas=n(9,"Flux2Scheduler",steps=20,width=width,height=height)
    guider=n(10,"CFGGuider",model=unet,positive=positive,negative=negative,cfg=5.0)
    samples=n(11,"SamplerCustomAdvanced",noise=noise,guider=guider,sampler=sampler,sigmas=sigmas,latent_image=latent)
    image=n(12,"VAEDecode",samples=samples,vae=vae)
    n(13,"SaveImage",images=image,filename_prefix=prefix)
    return graph

def available(settings):
    url=settings.data["engines"]["ltx"]["url"]
    try:
        info=engines.req(url+"/object_info",timeout=20)
        engines.validate_graph(build_graph("test",768,768),info)
        return True
    except Exception:
        return False

def generate(settings,prompt,dest,references=(),size=(1024,576),timeout=1200, *, seed=None):
    config=settings.data["engines"]["ltx"]
    url=config["url"]
    folder=on_g(Path(config["input"]))
    output=on_g(Path(config["output"]))
    copied=[]
    token=uuid.uuid4().hex
    job=None
    try:
        for index,ref in enumerate(references[:4]):
            ref=on_g(Path(ref))
            target=folder/f"studio2_key_{token}_{index}{ref.suffix.lower()}"
            # Comfy reference input is limited to a regular local image and unique name.
            if target.suffix not in (".png",".jpg",".jpeg",".webp"):
                raise ValueError("Неизвестный формат фото")
            shutil.copy2(ref,target)
            copied.append(target)
        graph=build_graph(prompt,*size,[p.name for p in copied],seed if seed is not None else uuid.uuid4().int%(2**32),"Studio2Key_"+token)
        engines.validate_graph(graph,engines.req(url+"/object_info",timeout=30))
        response=engines.req(url+"/prompt",{"prompt":graph},60)
        job=response.get("prompt_id")
        if not job or response.get("node_errors"):
            raise RuntimeError("FLUX отклонил граф: "+str(response)[:1500])
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            item=engines.req(url+"/history/"+job,timeout=30).get(job)
            if item:
                status=item.get("status",{})
                if status.get("status_str")=="error":
                    raise RuntimeError("FLUX: "+str(status.get("messages"))[-1500:])
                for node in item.get("outputs",{}).values():
                    for row in node.get("images",[]):
                        if row.get("type","output")!="output":
                            continue
                        file=(output/row.get("subfolder","")/row["filename"]).resolve()
                        if output not in file.parents or file.suffix.lower()!=".png" or not file.is_file():
                            raise RuntimeError("Некорректный файл ключевого кадра")
                        target=on_g(Path(dest))
                        shutil.copy2(file,target)
                        for c in copied:
                            c.unlink(missing_ok=True)
                        return target
            time.sleep(3)
        raise TimeoutError("FLUX: истекло ожидание ключевого кадра")
    finally:
        # Do not delete queued reference files on timeout: Comfy may still need them.
        if job is None:
            for c in copied:
                c.unlink(missing_ok=True)
