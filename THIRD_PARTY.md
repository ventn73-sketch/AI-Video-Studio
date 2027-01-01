# Provenance and dependencies

The maintainer confirmed ownership of the studio code and exported graph. The original directory had no Git history or project license. This snapshot includes the launcher, CLI, studio modules, project template, voice profiles, narration wrapper and sanitized graph. The original graph template lineage could not be independently established. The export omits metadata, original prompts, private image references and credentials. MIT covers the project's own contributions.

No external implementations, model weights, media, environments or private character records are bundled.

- [Python](https://docs.python.org/3/license.html) uses the PSF license. Tcl/Tk has separate permissive terms. SQLite is public domain.
- [ComfyUI](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE) is GPL-3.0 and runs as a separate HTTP service.
- [VoxCPM](https://github.com/OpenBMB/VoxCPM/blob/main/LICENSE) is Apache-2.0, confirmed in the installed package.
- PyTorch and SoundFile declare BSD-3-Clause in the installed metadata.
- [FFmpeg](https://ffmpeg.org/legal.html) terms depend on the build. libx264 can require GPL terms.
- LM Studio, extensions and model weights have separate terms. Check the exact versions before use.

This review covers direct integrations. Transitive dependencies and individual weight licenses require separate review.

## Desktop window and portable packaging

The optional native Windows frontend uses [pywebview](https://github.com/r0x0r/pywebview) (BSD-3-Clause) and the installed Microsoft Edge WebView2 Runtime. Portable CI packaging uses [PyInstaller](https://pyinstaller.org/) (GPL with bootloader exception). The app continues to run all inference via the separately installed local engines. No proprietary models are bundled.
