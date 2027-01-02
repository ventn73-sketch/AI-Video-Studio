"""Read-only references to identified style and video adapters on the user's G: drive."""
from __future__ import annotations
import json, math, struct
from pathlib import Path
from .settings import on_g

PORTABLE=Path(r"G:\ComfyUI_windows_portable")
PHOTO_ROOT=PORTABLE/"ComfyUI"/"models"
WAN_ROOT=Path(r"G:\ComfyUI_Wan\ComfyUI\models")
# Explicit identified adapters; no broad scanning, copying or executing model files.
ADAPTERS={
    "sdxl_amateur": (PHOTO_ROOT/"loras"/"zy_AmateurStyle_v2.safetensors","SDXL","Повседневная фотография","sdxl",.75),
    "krea2_phone": (PHOTO_ROOT/"loras"/"phone_photography_2025_krea2.safetensors","Krea 2","Телефонная фотография","",.8),
    "wan22_light_high": (WAN_ROOT/"loras"/"wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors","WAN 2.2","LightX2V · high noise","",1.0),
    "wan22_light_low": (WAN_ROOT/"loras"/"wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors","WAN 2.2","LightX2V · low noise","",1.0),
    "ltx23_deblur": (WAN_ROOT/"loras"/"ltx-2.3-22b-ic-lora-deblur-0.9.safetensors","LTX-2.3","Deblur · не проверен с LTX-2.5","",.9),
}
CHECKPOINTS={"juggernaut":"juggernautXL_ragnarok.safetensors","cyberrealistic":"cyberrealisticXL_v100.safetensors","realvis":"realvisxlV50_v50LightningBakedvae.safetensors","pony":"ponyRealism_V22.safetensors"}

def header(path):
    """Bounded safetensors header read; never unpickle a checkpoint."""
    with on_g(Path(path)).open("rb") as f:
        lead=f.read(8)
        if len(lead)!=8: raise ValueError("Некорректный safetensors")
        n=struct.unpack("<Q",lead)[0]
        if not 2 <= n <= 16*1024*1024: raise ValueError("Некорректный заголовок")
        h=json.loads(f.read(n))
        if not isinstance(h,dict): raise ValueError("Некорректный заголовок")
        return h

def known_sdxl(path):
    h=header(path)
    m=h.get("__metadata__",{})
    return "sdxl" in str(m.get("ss_base_model_version","")).lower() or "stable-diffusion-xl" in str(m.get("modelspec.architecture","")).lower()

def catalog():
    res=[]
    for key,(path,family,name,engine,strength) in ADAPTERS.items():
        exists=False
        try: exists=on_g(path).is_file()
        except (ValueError,OSError): pass
        res.append(dict(id=key,name=name,family=family,file=path.name,available=exists,
                        usable=bool(engine and exists),engine=engine,strength=strength))
    return res

def checkpoints():
    result=[]
    for key,name in CHECKPOINTS.items():
        try: available=on_g(PHOTO_ROOT/"checkpoints"/name).is_file()
        except (ValueError,OSError): available=False
        result.append(dict(id=key,name=name,available=available))
    return result

def validate_selection(engine, checkpoint, adapter, strength):
    if engine!="sdxl":
        if adapter or checkpoint: raise ValueError("Этот LoRA не совместим с FLUX.2")
        return
    if checkpoint not in CHECKPOINTS: raise ValueError("Выберите SDXL checkpoint")
    if adapter:
        if checkpoint=="pony":raise ValueError("PonyRealism: совместимость этого LoRA с Pony ещё не проверена")
        if adapter not in ADAPTERS or ADAPTERS[adapter][3]!="sdxl":
            raise ValueError("LoRA не совместим с SDXL")
        if type(strength) not in {float,int} or not math.isfinite(strength) or not 0<=strength<=1.5:
            raise ValueError("Сила LoRA от 0 до 1.5")

def resolve_sdxl(checkpoint,adapter):
    cp=on_g(PHOTO_ROOT/"checkpoints"/CHECKPOINTS[checkpoint])
    if not cp.is_file():raise FileNotFoundError("SDXL checkpoint отсутствует на G:")
    if not adapter:return cp.name,None
    path=on_g(ADAPTERS[adapter][0])
    if not path.is_file() or not known_sdxl(path):raise ValueError("Не подтверждена архитектура SDXL LoRA")
    return cp.name,path.name
