"""Isolated, offline WanGP Python API adapter for ordinary H3 film generation."""
from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

MODELS = {
    "quality": ("minimax_h3_fl2va", "MiniMax-H3-FL2VA_int8_convrot.safetensors", 34038903007),
    "fast": ("minimax_h3_fasth3_omni_nvfp4", "FastH3-Omni-NVFP4-QAD-pruned_rank8_nvfp4.safetensors", 13785188410),
}
COMMON = {
    "Qwen3-VL-32B-Instruct/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors": 15687142551,
    "minimax_h3/minimax_h3_video_vae_qkv_split_int8_convrot.safetensors": 2811065280,
    "MiniMax-H3-audio_vae_fp32.safetensors": 605429308,
    "minimax_h3/minimax_h3_latent_upscaler_3d_bf16.safetensors": 690592992,
    "Qwen3-VL-32B-Instruct/config.json": 1474,
    "Qwen3-VL-32B-Instruct/tokenizer.json": 7032403,
    "Qwen3-VL-32B-Instruct/tokenizer_config.json": 11004,
    "Qwen3-VL-32B-Instruct/preprocessor_config.json": 390,
    "Qwen3-VL-32B-Instruct/vocab.json": 2776833,
}
CONFIG = "text_encoder=nvfp4_awq, video_vae=int8_convrot"


def required_files(root, mode):
    if mode not in MODELS:
        raise ValueError("Неизвестная версия MiniMax")
    _, filename, size = MODELS[mode]
    return [(root/"ckpts"/name, n) for name,n in {**COMMON,filename:size}.items()]


def missing_files(root, mode):
    return [p.name for p,n in required_files(root,mode) if not p.is_file() or p.stat().st_size!=n]


def task_settings(request, session, seed):
    mode=request["mode"]
    model=MODELS[mode][0]
    if type(request["seconds"]) is not int or not 4<=request["seconds"]<=8:
        raise ValueError("Длительность H3: 4–8 секунд")
    settings=session.get_default_settings(model)
    definition=session.get_model_def(model)
    if not isinstance(settings,dict) or not definition:
        raise RuntimeError("Неизвестная версия API WanGP")
    # Verify choices, rather than silently using heavyweight default weights.
    configs={group.get("_id"):group for key in ("system_configs","system_configs2","system_configs3","system_configs4")
             if isinstance((group:=definition.get(key)),dict)}
    if "nvfp4_awq" not in configs.get("text_encoder",{}) or "int8_convrot" not in configs.get("video_vae",{}):
        raise RuntimeError("API модели не поддерживает установленные варианты энкодера/VAE")
    # Factory defaults preserve the quality model's scheduler; FastH3 is distilled.
    settings.update(model_type=model,prompt=request["prompt"],video_length=f'{request["seconds"]}s',
                    resolution="480x832" if request.get("portrait") else "832x480",
                    seed=seed,prompt_enhancer="",config=CONFIG,batch_size=1)
    # Treat a structured multi-line Context-IR prompt as one generation task.
    settings["multi_prompts_gen_type"]="FG"
    settings["image_prompt_type"]=""
    settings["video_prompt_type"]=""
    refs=request["refs"]
    if mode=="quality":
        if len(refs)>2: raise ValueError("H3 FL2VA принимает до двух кадров")
        if refs: settings.update(image_start=refs[0],image_prompt_type="S")
        if len(refs)==2: settings.update(image_end=refs[1],image_prompt_type="SE")
    else:
        if not 1<=len(refs)<=3: raise ValueError("FastH3 требует 1–3 референса")
        settings.update(image_refs=refs, video_prompt_type="I",num_inference_steps=8,guidance_phases=1)
    settings.pop("type",None)
    return model,settings


def run(request,init):
    root,output=Path(request["root"]).resolve(),Path(request["output"]).resolve()
    if not output.is_dir(): raise ValueError("Нет рабочей папки")
    for name in request["refs"]:
        p=Path(name).resolve()
        if not p.is_file() or p.parent!=output.parent or p.suffix.lower() not in {".png",".jpg",".jpeg",".webp"}:
            raise ValueError("Референс должен принадлежать этому проекту")
    missing=missing_files(root,request["mode"])
    if missing: raise RuntimeError("Не завершена установка H3: "+", ".join(missing))
    session=init(root=root,output_dir=output,cli_args=["--offline","--profile","4","--attention","sdpa"],
                 config_path=output/"wgp_config.json",console_isatty=False)
    try:
        seed=request.get("seed")
        if seed is None:
            seed=secrets.randbits(32)
        if type(seed) is not int or not 0<=seed<=2**32-1:
            raise ValueError("Seed должен быть целым числом от 0 до 4294967295")
        model,data=task_settings(request,session,seed)
        result=session.submit_task(data).result()
        if not result.success:
            raise RuntimeError("; ".join(str(e.message) for e in result.errors) or "Ошибка WanGP")
        files=[p for f in result.generated_files if (p:=Path(f).resolve()).is_relative_to(output)
               and p.is_file() and p.suffix.lower() in {".mp4",".mov",".mkv",".webm"}]
        if len(files)!=1: raise RuntimeError("WanGP должен вернуть один видеофайл")
        return {"ok":True,"file":str(files[0]),"model":model,"seed":seed}
    finally:
        session.close()


def main():
    request=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    response=Path(sys.argv[2])
    try:
        sys.path.insert(0,str(Path(request["root"]).resolve()))
        from shared.api import init
        record=run(request,init)
    except Exception as exc:
        record={"ok":False,"error":str(exc)[:2000]}
    response.write_text(json.dumps(record,ensure_ascii=False),encoding="utf-8")
    return 0 if record["ok"] else 1


if __name__=="__main__":
    raise SystemExit(main())
