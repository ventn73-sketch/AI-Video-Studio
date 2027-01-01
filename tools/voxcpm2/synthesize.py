from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import soundfile as sf
import torch
from voxcpm import VoxCPM


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: synthesize.py request.json output.wav")
    request_path, output_path = map(Path, sys.argv[1:])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    model_dir = Path(os.environ["VOXCPM_MODEL"])
    description = str(request.get("voice_description", "")).strip()
    text = str(request.get("text", "")).strip()
    if not text or not description:
        raise ValueError("text and voice_description are required")
    model = VoxCPM.from_pretrained(
        str(model_dir), load_denoiser=False, local_files_only=True,
        optimize=False, device="cuda",
    )
    kwargs = {}
    if request.get("reference_wav_path"):
        kwargs["reference_wav_path"] = request["reference_wav_path"]
    audio = model.generate(
        text=f"({description}){text}", cfg_value=float(request.get("cfg_value", 2.0)),
        inference_timesteps=int(request.get("inference_timesteps", 10)),
        normalize=False, denoise=False, retry_badcase=False, **kwargs,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), audio, model.tts_model.sample_rate, subtype="PCM_16")
    if not output_path.is_file() or output_path.stat().st_size <= 44:
        raise RuntimeError("VoxCPM did not produce a non-empty WAV")
    print(json.dumps({"path": str(output_path), "sample_rate": model.tts_model.sample_rate,
                      "samples": len(audio), "duration": len(audio) / model.tts_model.sample_rate}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
