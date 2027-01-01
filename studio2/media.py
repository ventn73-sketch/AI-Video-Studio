"""FFmpeg rendering and measured QC; scene timing is independent of voice length."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


def run(settings, *args):
    command=[settings.executable("ffmpeg"),"-nostdin","-hide_banner","-loglevel","error","-y",*map(str,args)]
    result=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=1200,env=settings.env())
    if result.returncode:
        raise RuntimeError("FFmpeg: "+result.stderr[-3000:])


def probe(settings, path):
    r=subprocess.run([settings.executable("ffprobe"),"-v","error","-show_streams","-show_format","-of","json",str(path)],
                     check=True,capture_output=True,text=True,encoding="utf-8",timeout=30,env=settings.env())
    return json.loads(r.stdout)


def duration(settings, path):
    return float(probe(settings,path)["format"]["duration"])


def preview(settings, video, dest):
    run(settings,"-i",video,"-frames:v",1,"-vf","scale=288:-2",dest)


def clip_normalize(settings,source,seconds,dest,size=(576,1024)):
    actual=duration(settings,source)
    if actual < seconds-0.75:
        raise RuntimeError(f"Клип слишком короткий: {actual:.2f} вместо {seconds} с")
    w,h=size
    run(settings,"-i",source,"-an","-vf",f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,tpad=stop_mode=clone:stop_duration=0.75",
        "-t",seconds,"-c:v","libx264","-preset","fast","-pix_fmt","yuv420p",dest)


def silence(settings,seconds,dest):
    run(settings,"-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t",seconds,"-c:a","pcm_s16le",dest)


def voice_normalize(settings,source,seconds,dest):
    if not source:
        silence(settings,seconds,dest)
        return
    actual=duration(settings,source)
    ratio=max(1,actual/max(.1,seconds-.10))
    if ratio>1.35:
        raise RuntimeError(f"Озвучка не помещается в сцену ({actual:.1f} с на {seconds} с); сократите текст")
    run(settings,"-i",source,"-af",f"atempo={ratio:.5f},apad","-t",seconds,"-ar",48000,"-ac",2,"-c:a","pcm_s16le",dest)


def export(settings,project,folder):
    total=sum(x["seconds"] for x in project["scenes"])
    size=(1024,576) if project.get("aspect")=="landscape" else (576,1024)
    video_parts=[]
    voice_parts=[]
    ambient_parts=[]
    for i,scene in enumerate(project["scenes"]):
        vp=folder/f"edit_{i:02d}.mp4"
        ap=folder/f"edit_{i:02d}.wav"
        clip_normalize(settings,folder/scene["clip"],scene["seconds"],vp,size)
        voice_normalize(settings,folder/scene["voice_file"] if scene.get("voice_file") else None,scene["seconds"],ap)
        video_parts.append(vp)
        voice_parts.append(ap)
        ambient=folder/f"ambient_{i:02d}.wav"
        source=folder/scene["clip"]
        if project.get("native_audio",False) and any(x["codec_type"]=="audio" for x in probe(settings,source)["streams"]):
            run(settings,"-i",source,"-vn","-af","apad","-t",scene["seconds"],"-ar",48000,"-ac",2,"-c:a","pcm_s16le",ambient)
        else:
            silence(settings,scene["seconds"],ambient)
        ambient_parts.append(ambient)
    def concat(parts, name):
        listing=folder/f"{name}.txt"
        # Only generated simple relative paths; no shell quoting or user-controlled directives.
        listing.write_text("".join(f"file '{p.name}'\n" for p in parts),encoding="utf-8")
        return listing
    video=folder/"timeline.mp4"
    voice=folder/"timeline.wav"
    run(settings,"-f","concat","-safe",1,"-i",concat(video_parts,"videos"),"-c","copy",video)
    run(settings,"-f","concat","-safe",1,"-i",concat(voice_parts,"voices"),"-c","copy",voice)
    args=["-i",video,"-i",voice]
    tracks=[]
    if project.get("native_audio",False):
        ambient=folder/"timeline_ambient.wav"
        run(settings,"-f","concat","-safe",1,"-i",concat(ambient_parts,"ambient"),"-c","copy",ambient)
        tracks.append((ambient,.20))
    for name,volume in (("music_file",.20),("foley",.35)):
        if project.get(name):
            tracks.append((folder/project[name],volume))
    for path,_ in tracks:
        args += ["-i",path]
    labels=["[1:a]aresample=48000,volume=1.0[v]"]
    mix=["[v]"]
    for i,(_,vol) in enumerate(tracks,2):
        labels.append(f"[{i}:a]aresample=48000,volume={vol},apad[b{i}]")
        mix.append(f"[b{i}]")
    filtergraph=";".join(labels+["".join(mix)+f"amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95[out]"])
    out=folder/"final.pending.mp4"
    run(settings,*args,"-filter_complex",filtergraph,"-map","0:v:0","-map","[out]","-t",total,
        "-c:v","copy","-c:a","aac","-b:a","192k","-movflags","+faststart",out)
    report=quality(settings,out,total,size)
    final=folder/"final.mp4"
    out.replace(final)
    report["file"]=final.name
    return final,report


def quality(settings,path,expected,size=(576,1024)):
    info=probe(settings,path)
    videos=[s for s in info["streams"] if s["codec_type"]=="video"]
    audio=[s for s in info["streams"] if s["codec_type"]=="audio"]
    if not videos or not audio:
        raise RuntimeError("QC: отсутствует видео или аудио")
    v=videos[0]
    sec=float(info["format"]["duration"])
    if (v["width"],v["height"])!=size or abs(sec-expected)>.3 or v["codec_name"]!="h264":
        raise RuntimeError(f"QC: неверный формат или длительность ({sec:.2f} с)")
    # Decode while measuring long black/frozen/silent intervals. These can be
    # deliberate artistic choices, so expose them as review flags, not failures.
    result=subprocess.run([settings.executable("ffmpeg"),"-nostdin","-hide_banner","-v","info","-xerror",
        "-i",str(path),"-vf","blackdetect=d=0.4:pix_th=0.10,freezedetect=n=0.003:d=0.75",
        "-af","silencedetect=n=-55dB:d=0.75","-f","null","-"],
        capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=1200,env=settings.env())
    if result.returncode:
        raise RuntimeError("QC: ошибка декодирования "+result.stderr[-2000:])
    flags=[]
    for code,pattern in (("black_seconds",r"black_duration:([0-9.]+)"),
                         ("freeze_seconds",r"freeze_duration: ([0-9.]+)"),
                         ("silence_seconds",r"silence_duration: ([0-9.]+)")):
        durations=[round(float(x),3) for x in re.findall(pattern,result.stderr)]
        if durations:
            flags.append({"type":code,"segments":durations})
    return {"duration_seconds":sec,"video_codec":v["codec_name"],"width":v["width"],"height":v["height"],
            "fps":v["avg_frame_rate"],"audio_codec":audio[0]["codec_name"],"bytes":path.stat().st_size,
            "full_decode":"passed","review_flags":flags,"visual_identity":"manual_review_required"}
