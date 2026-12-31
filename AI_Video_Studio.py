# -*- coding: utf-8 -*-
import copy
import argparse
import json
import os, shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT / "LTX25_FAST_API.json"
LM_URL = os.environ.get("STUDIO_LLM_URL", "http://127.0.0.1:1234/v1/chat/completions")
COMFY = os.environ.get("STUDIO_COMFY_URL", "http://127.0.0.1:8190")
COMFY_OUTPUT = Path(os.environ.get("STUDIO_COMFY_OUTPUT", r"ComfyUI/output"))
COMFY_INPUT = Path(os.environ.get("STUDIO_COMFY_INPUT", r"ComfyUI/input"))
MODEL = os.environ.get("STUDIO_LLM_MODEL", "qwen3.5-9b-vlm")
OUTPUT = ROOT / "output"
FFMPEG_PATH = Path(os.getenv("STUDIO_FFMPEG", shutil.which("ffmpeg") or "ffmpeg"))
VOXCPM_PY = ROOT / "tools" / "voxcpm2" / "venv" / "Scripts" / "python.exe"
VOXCPM_RUNNER = ROOT / "tools" / "voxcpm2" / "synthesize.py"
VOXCPM_MODEL = ROOT / "models" / "VoxCPM2"
VOICE_PROFILES = {"male", "male_emotional", "female"}
TTS_DEFAULT_PROFILE = "female"
NEGATIVE = "cartoon, anime, CGI, deformed anatomy, extra limbs, flicker, jitter, morphing, camera shake, text, subtitles, watermark, blurry"
OUTPUT.mkdir(parents=True, exist_ok=True)


def api(url, payload=None, timeout=900):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {detail[:3000]}") from exc


def make_scenes(idea):
    duration = max(2, min(12, int(os.environ.get("STUDIO_SCENE_DURATION_SEC", "4"))))
    system = f"""You are a professional director of cinematic vertical AI videos.
Create exactly 3 consecutive scenes, {duration} seconds each. Write detailed English prompts for LTX-2.5.
Maintain identical character appearance, clothing, location continuity and visual style.
Each prompt must be at least 45 words. Return only JSON: {{"scenes":[{{"prompt":"..."}},{{"prompt":"..."}},{{"prompt":"..."}}]}}"""
    result = api(LM_URL, {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": "Create a cinematic three-scene video from this idea: " + idea}], "temperature": 0.4, "max_tokens": 1800, "reasoning_effort": "none"}, 240)
    content = result["choices"][0]["message"].get("content") or ""
    decoder = json.JSONDecoder()
    data = None
    for pos, char in enumerate(content):
        if char == "{":
            try:
                candidate, _ = decoder.raw_decode(content[pos:])
                if isinstance(candidate, dict) and isinstance(candidate.get("scenes"), list):
                    data = candidate
                    break
            except json.JSONDecodeError:
                pass
    if not data or len(data["scenes"]) != 3:
        raise RuntimeError("Qwen не вернул корректный JSON ровно с тремя сценами.")
    prompts = [s.get("prompt", "").strip() for s in data["scenes"]]
    if any(len(p.split()) < 30 for p in prompts):
        raise RuntimeError("Qwen вернул слишком короткое описание сцены.")
    return prompts


def generate_voiceover_text(scenes):
    system = """Вы — профессиональный сценарист. Напишите естественный русский текст озвучки для трёх последовательных сцен.
Дайте три коротких абзаца, логично связанных между собой. Без заголовков и нумерации. Пишите просто и понятно, как живой рассказ.
Выберите постоянный голосовой профиль VoxCPM2: male (глубокий кинематографичный диктор), male_emotional (эмоциональный мужской персонаж), female (естественный женский персонаж).
Верните только JSON вида {"text":"...","profile":"male|male_emotional|female"}.

Описание сцен:\n""" + "\n".join(f"{i + 1}. {scene}" for i, scene in enumerate(scenes))
    result = api(LM_URL, {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": "Напиши текст озвучки."}], "temperature": 0.7, "max_tokens": 1500, "reasoning_effort": "none"}, 240)
    content = result["choices"][0]["message"].get("content", "").strip()
    parsed = None
    decoder = json.JSONDecoder()
    for pos, char in enumerate(content):
        if char == "{":
            try:
                candidate, _ = decoder.raw_decode(content[pos:])
                if isinstance(candidate, dict) and any(key in candidate for key in ("text", "voiceover", "script")):
                    parsed = candidate
                    break
            except json.JSONDecodeError:
                pass
    if parsed:
        text = str(parsed.get("text") or parsed.get("voiceover") or parsed.get("script") or "").strip()
        profile = str(parsed.get("profile") or parsed.get("voice") or TTS_DEFAULT_PROFILE).strip().lower()
    else:
        lines = [line.strip() for line in content.splitlines() if line.strip() and not line.strip().startswith(("1.", "2.", "3.", "Сцена", "Scene"))]
        text = "\n".join(lines)
        profile = TTS_DEFAULT_PROFILE
    if not text:
        raise RuntimeError("Qwen вернул пустой текст озвучки.")
    if profile not in VOICE_PROFILES:
        print(f"Неизвестный профиль {profile!r}; используется {TTS_DEFAULT_PROFILE}.")
        profile = TTS_DEFAULT_PROFILE
    return text, {"profile": profile}


def call_voxcpm_tts(text, output_path, profile=TTS_DEFAULT_PROFILE):
    output_path = Path(output_path)
    if not VOXCPM_PY.is_file() or not VOXCPM_RUNNER.is_file() or not (VOXCPM_MODEL / "model.safetensors").is_file():
        raise FileNotFoundError("Не найдены отдельное окружение, runner или локальная модель VoxCPM2.")
    profile = str(profile).lower()
    if profile not in VOICE_PROFILES:
        raise ValueError(f"Неизвестный профиль {profile}; доступно: {', '.join(sorted(VOICE_PROFILES))}")
    from studio.runtime import synthesize_voxcpm
    synthesize_voxcpm(text, profile, output_path)
    return output_path


def assemble_video_with_voice(video_files, voice_file, output_path, extra_audio=()):
    video_files = [Path(p) for p in video_files]
    voice_file, output_path = Path(voice_file), Path(output_path)
    if len(video_files) != 3:
        raise ValueError(f"Для сборки требуется ровно 3 клипа, найдено: {len(video_files)}")
    extra_audio = [Path(p) for p in extra_audio if p]
    for path in video_files + [voice_file] + extra_audio:
        if not path.is_file():
            raise FileNotFoundError(f"Не найден файл: {path}")
    if not FFMPEG_PATH.is_file():
        raise FileNotFoundError(f"Не найден FFmpeg: {FFMPEG_PATH}")
    concat_list = OUTPUT / f"concat_{output_path.stem}.txt"
    merged = OUTPUT / f"{output_path.stem}_video_only.mp4"
    concat_list.write_text("".join("file '" + str(p.resolve()).replace("\\", "/").replace("'", "'\\''") + "'\n" for p in video_files), encoding="utf-8")
    common = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": 600}
    try:
        subprocess.run([str(FFMPEG_PATH), "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(merged)], check=True, **common)
        inputs = [str(FFMPEG_PATH), "-y", "-i", str(merged), "-i", str(voice_file)]
        for track in extra_audio:
            inputs += ["-i", str(track)]
        if extra_audio:
            labels = ["[1:a]volume=1.0[voice]"]
            for index in range(2, 2 + len(extra_audio)):
                labels.append(f"[{index}:a]volume=0.22[bed{index}]")
            mix = "".join(labels) + "[voice]" + "".join(f"[bed{i}]" for i in range(2, 2 + len(extra_audio))) + f"amix=inputs={1 + len(extra_audio)}:duration=first:dropout_transition=2[aout]"
            inputs += ["-filter_complex", mix, "-map", "0:v:0", "-map", "[aout]"]
        else:
            inputs += ["-map", "0:v:0", "-map", "1:a:0"]
        inputs += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(output_path)]
        subprocess.run(inputs, check=True, **common)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"FFmpeg: {exc.stderr}") from exc
    finally:
        if merged.exists():
            merged.unlink()
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("FFmpeg не создал итоговый MP4.")
    from studio.qc import inspect
    report = inspect(output_path)
    if report["width"] < 576 or report["height"] < report["width"]:
        raise RuntimeError(f"Итог не вертикальный или ниже минимального размера: {report}")
    (OUTPUT / f"{output_path.stem}_qc.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def wait_video(prompt_id, timeout_minutes=30):
    from studio.sonder_adapter import outputs_to_path
    deadline = time.time() + timeout_minutes * 60
    while time.time() < deadline:
        history = api(f"{COMFY}/history/{prompt_id}", timeout=15)
        entry = history.get(prompt_id)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError("Ошибка ComfyUI: " + json.dumps(status.get("messages", []), ensure_ascii=False))
            if status.get("completed") or status.get("status_str") == "success":
                path = outputs_to_path(entry.get("outputs", {}), COMFY_OUTPUT)
                if path and path.is_file() and path.stat().st_size > 0:
                    return path
                if path:
                    raise RuntimeError(f"ComfyUI reported success but file is absent/empty: {path}")
                raise RuntimeError("ComfyUI завершил задачу, но не вернул файл.")
        time.sleep(3)
    raise TimeoutError(f"Истекло время ожидания LTX: {prompt_id}")


def generate(base, prompt, number, stamp, duration_sec=4, project_name=None):
    from studio.sonder_adapter import build_graph
    project_name = project_name or f"AI_Video_Studio_{stamp}"
    if "2004" in base and base["2004"].get("class_type") == "LoadImage":
        image = str(base["2004"].get("inputs", {}).get("image", ""))
        if not (COMFY_INPUT / image).is_file():
            alternate = COMFY_INPUT / "sonder_ltx_smoke.jpg"
            if not alternate.is_file():
                raise FileNotFoundError(f"Sonder input image unavailable: {COMFY_INPUT / image}")
            base = copy.deepcopy(base)
            base["2004"]["inputs"]["image"] = alternate.name
    graph = build_graph(base, prompt, NEGATIVE, stamp, number, duration_sec,
                        project_name, create_project=(number == 1))
    response = api(COMFY + "/prompt", {"prompt": graph}, 60)
    if not response.get("prompt_id"):
        raise RuntimeError(f"ComfyUI не вернул prompt_id: {response}")
    return wait_video(response["prompt_id"])


def assemble_only(stamp, voice_path=None):
    videos = sorted(COMFY_OUTPUT.glob(f"Studio_{stamp}_scene_*.mp4"))
    voice = Path(voice_path) if voice_path else OUTPUT / f"voiceover_{stamp}.wav"
    if len(videos) != 3:
        raise FileNotFoundError(f"Для {stamp} нужно 3 клипа в {COMFY_OUTPUT}; найдено {len(videos)}")
    if not voice.exists():
        raise FileNotFoundError(f"Не найдена озвучка {voice}; укажите WAV аргументом --voice")
    return assemble_video_with_voice(videos, voice, OUTPUT / f"final_{stamp}.mp4")


def main():
    parser = argparse.ArgumentParser(description="Локальная AI Video Studio")
    parser.add_argument("--idea", help="Идея ролика; без аргумента будет запрошена интерактивно")
    parser.add_argument("--profile", choices=sorted(VOICE_PROFILES), help="Фиксированный профиль VoxCPM2")
    parser.add_argument("--character", default="", help="Закреплённое описание персонажей для визуальной непрерывности")
    parser.add_argument("--music", help="Локальный WAV с музыкой для сведения")
    parser.add_argument("--foley", help="Локальный WAV со звуковыми эффектами для сведения")
    parser.add_argument("--scene-seconds", type=int, choices=range(2, 9), default=None)
    parser.add_argument("--yes", action="store_true", help="Запустить генерацию без дополнительного подтверждения")
    parser.add_argument("--assemble-only", metavar="STAMP")
    parser.add_argument("--voice", help="WAV озвучки для режима --assemble-only")
    args = parser.parse_args()
    if args.scene_seconds is not None:
        os.environ["STUDIO_SCENE_DURATION_SEC"] = str(args.scene_seconds)
    if args.assemble_only:
        print(assemble_only(args.assemble_only, args.voice))
        return
    idea = (args.idea or input("Опиши идею ролика: ")).strip()
    if args.character.strip():
        idea += "\n\nПостоянная библия персонажей (сохранять без изменений во всех сценах):\n" + args.character.strip()
    if not idea:
        return
    if not WORKFLOW.is_file():
        raise FileNotFoundError(f"Не найден workflow: {WORKFLOW}")
    api(COMFY + "/system_stats", timeout=10)
    from studio.local_llm import director_session
    with director_session(LM_URL, MODEL) as llm_session:
        print(f"Director model: {llm_session['model']} (GPU offload {llm_session['gpu_offload']})")
        scenes = make_scenes(idea)
        for i, scene in enumerate(scenes, 1):
            print(f"\nСцена {i}: {scene}")
        voice_text, voice_settings = generate_voiceover_text(scenes)
    if args.profile:
        voice_settings["profile"] = args.profile
    print("\nТекст озвучки:\n" + voice_text)
    print(f"Голосовой профиль VoxCPM2: {voice_settings['profile']}")
    if not args.yes and input("Запустить генерацию трёх сцен? Enter — да, N — отмена: ").strip().lower() in ("n", "н", "нет"):
        print("Отменено.")
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    scene_seconds = max(2, min(8, int(os.environ.get("STUDIO_SCENE_DURATION_SEC", "4"))))
    base = json.loads(WORKFLOW.read_text(encoding="utf-8-sig"))
    project_name = f"AI_Video_Studio_{stamp}"
    project_dir = OUTPUT / "jobs" / "projects" / stamp
    project_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"schema_version": 1, "project_id": stamp, "idea": idea,
                "format": {"width": 576, "height": 1024, "fps": 16, "duration_seconds": scene_seconds * 3},
                "characters": [], "scenes": [{"index": i, "duration_seconds": scene_seconds, "prompt": p,
                                               "video_path": None, "voice_profile": voice_settings["profile"]}
                                              for i, p in enumerate(scenes, 1)],
                "audio": {"voice_wav": None, "foley_wav": None, "music_wav": None},
                "stages": {"director": "completed", "video": "running", "voice": "pending",
                           "foley": "unavailable", "music": "unavailable", "edit": "pending", "qc": "pending"},
                "final_mp4": None}
    manifest_path = project_dir / "project.json"
    def save_manifest():
        temporary = manifest_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(manifest_path)
    save_manifest()
    from studio.runtime import gpu_stage
    videos = []
    try:
        with gpu_stage("LTX 2.5 + Sonder", minimum_free_mb=6500):
            for i, scene in enumerate(scenes, 1):
                video = generate(base, scene, i, stamp, scene_seconds, project_name)
                videos.append(video)
                manifest["scenes"][i - 1]["video_path"] = str(video)
                manifest["scenes"][i - 1]["status"] = "completed"
                save_manifest()
    except Exception as exc:
        manifest["stages"]["video"] = "failed"
        manifest["error"] = f"LTX/Sonder: {exc}"
        save_manifest()
        raise
    manifest["stages"]["video"] = "completed"
    manifest["stages"]["voice"] = "running"
    save_manifest()
    try:
        voice = call_voxcpm_tts(voice_text, OUTPUT / f"voiceover_{stamp}.wav", **voice_settings)
    except Exception as exc:
        manifest["stages"]["voice"] = "failed"
        manifest["error"] = f"VoxCPM2: {exc}"
        save_manifest()
        raise
    manifest["audio"]["voice_wav"] = str(voice)
    manifest["stages"]["voice"] = "completed"
    manifest["stages"]["edit"] = "running"
    save_manifest()
    extra_audio = [p for p in (args.foley, args.music) if p]
    if args.foley:
        manifest["audio"]["foley_wav"] = str(Path(args.foley).resolve())
        manifest["stages"]["foley"] = "provided"
    if args.music:
        manifest["audio"]["music_wav"] = str(Path(args.music).resolve())
        manifest["stages"]["music"] = "provided"
    final = assemble_video_with_voice(videos, voice, OUTPUT / f"final_{stamp}.mp4", extra_audio)
    manifest["final_mp4"] = str(final)
    manifest["stages"].update({"edit": "completed", "qc": "completed"})
    save_manifest()
    print(f"Готово: {final}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        sys.exit(1)
