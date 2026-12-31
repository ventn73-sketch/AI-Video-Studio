"""Offline FFmpeg based media QC; no model or network needed."""
from __future__ import annotations
import json, os, shutil
import subprocess
import re
from pathlib import Path

FFMPEG = Path(os.getenv("STUDIO_FFMPEG", shutil.which("ffmpeg") or "ffmpeg"))

def inspect(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        raise FileNotFoundError(f"MP4 missing or empty: {p}")
    if not FFMPEG.is_file():
        raise FileNotFoundError(f"FFmpeg not found: {FFMPEG}")
    probe = subprocess.run([str(FFMPEG), "-hide_banner", "-i", str(p), "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    details = probe.stderr
    video = re.search(r"Video:\s*([^,\s]+).*?(\d{2,5})x(\d{2,5})", details, re.S)
    audio = re.search(r"Audio:\s*([^,\s]+)", details)
    subtitles = re.search(r"(?m)^\s*Stream[^\r\n]*Subtitle:", details, re.I)
    if not video:
        raise ValueError("No video stream")
    if not audio:
        raise ValueError("No audio stream")
    if subtitles:
        raise ValueError("Subtitle stream detected")
    decoded = subprocess.run([str(FFMPEG), "-v", "error", "-i", str(p), "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if decoded.returncode:
        raise RuntimeError(f"FFmpeg decode failed: {decoded.stderr[-2000:]}")
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", details)
    duration = 0.0 if not duration_match else int(duration_match.group(1)) * 3600 + int(duration_match.group(2)) * 60 + float(duration_match.group(3))
    return {"path": str(p), "bytes": p.stat().st_size, "duration_seconds": duration,
            "width": int(video.group(2)), "height": int(video.group(3)),
            "video_codec": video.group(1), "audio_codec": audio.group(1),
            "has_subtitles": False, "full_decode": "passed"}
