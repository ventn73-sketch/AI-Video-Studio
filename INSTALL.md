# Windows setup

Run from the project root. Install Python 3.12 with Tkinter. For rendering, use an NVIDIA GPU with compatible CUDA drivers.

1. Install FFmpeg with libx264 and AAC on PATH or set STUDIO_FFMPEG to its executable.
2. Run LM Studio on port 1234 with a local model that returns JSON. Set STUDIO_LLM_MODEL to its exact ID. For automatic loading, set STUDIO_LMS to lms.exe.
3. Run ComfyUI on port 8190. Check the graph's class types against /object_info. Install compatible LTX, Gemma and Sonder nodes, including SonderEditor and SonderSaveVideo. Exact extension revisions are unverified.
4. Supply your own licensed weights. The graph expects ltx-2.5-audio-vae-bf16.safetensors, ltx-2.5-video-vae-bf16.safetensors, ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors and gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors.
5. Put your own JPEG named sonder_ltx_smoke.jpg in the ComfyUI input directory.

```powershell
$env:STUDIO_COMFY_INPUT = 'D:\ComfyUI\input'
$env:STUDIO_COMFY_OUTPUT = 'D:\ComfyUI\output'
$env:STUDIO_LLM_MODEL = 'your-loaded-model-id'
```

To override endpoints use STUDIO_COMFY_URL and STUDIO_LLM_URL. The latter ends in /v1/chat/completions. The GPU stage asks ComfyUI to unload cached models, so use a dedicated instance.

## Narration

The source environment used PyTorch 2.11.0+cu130, VoxCPM 2.0.3 and SoundFile 0.14.0. Select a compatible CUDA build for your hardware.

```powershell
py -3.12 -m venv tools\voxcpm2\venv
$tts = '.\tools\voxcpm2\venv\Scripts\python.exe'
& $tts -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu130
& $tts -m pip install voxcpm==2.0.3 soundfile==0.14.0
& $tts -c "import torch; print(torch.cuda.is_available())"
```

Place the VoxCPM2 model in models/VoxCPM2. Run a short example and review the plan before confirming.

```powershell
py -3.12 AI_Video_Studio.py --idea "A lighthouse at sunrise" --scene-seconds 4 --profile female
```

Check output/ for the project manifest, media and quality report.
