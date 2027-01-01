# AI Video Studio

**Development branch 2.0:** [Русская инструкция](STUDIO2.md). Launch via `python -m studio2.app` on a configured local machine. Original launcher remains compatible.

A Windows desktop and command-line tool for planning and producing three-scene vertical videos. The pipeline uses a local language model, ComfyUI, VoxCPM2 narration and FFmpeg. The Russian-language launcher provides a persistent job queue, character descriptions and optional local audio tracks.

## Try it offline

From the project directory in PowerShell with Python 3.12 and Tkinter:

```powershell
py -3.12 -m unittest discover -s tests -v
py -3.12 AI_Video_Studio.py --help
py -3.12 Studio_Launcher.py
```

Follow the [installation guide](INSTALL.md) before submitting a job. The CLI provides a preview before rendering. The launcher starts jobs immediately.

## Scope

The offline tests cover queue recovery, workflow construction, output paths, configuration and missing media. End-to-end rendering in a clean installation remains unverified. Keep local services on trusted interfaces and keep prompts, logs and generated media private.

For contributions, include offline tests and synthetic examples. Report rendering issues with the node versions, hardware and reproduction steps.

[MIT](LICENSE) · [Dependencies and provenance](THIRD_PARTY.md) · [Release notes](CHANGELOG.md)
