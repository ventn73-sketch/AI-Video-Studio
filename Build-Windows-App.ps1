# For a disposable Windows build machine (CI). This packages the GUI only;
# never installs models or changes user's existing runtimes.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -m pip install --disable-pip-version-check -r requirements-desktop.txt pyinstaller==6.22.3
    if ($LASTEXITCODE -ne 0) { throw 'Build dependencies failed.' }
    python -m PyInstaller --noconfirm --clean --onedir --windowed --name AI-Video-Studio-2 --collect-all webview --collect-all pythonnet --hidden-import clr --add-data 'studio2/web;studio2/web' --add-data 'studio2/actor_swap_worker.py;studio2' --add-data 'studio2/actor_tracking.py;studio2' --add-data 'LTX25_FAST_API.json;.' --add-data 'tools/voxcpm2/synthesize.py;tools/voxcpm2' DesktopEntry.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
    $dist = Join-Path $PSScriptRoot 'dist\AI-Video-Studio-2'
    Copy-Item STUDIO2.md,LICENSE,THIRD_PARTY.md -Destination $dist -Force
    @(
       'AI Video Studio 2.0 — Windows x64'
       'Extract this entire folder on G: (do not move the EXE without _internal).'
       'Run AI-Video-Studio-2.exe. No Python or browser tabs needed for the GUI.'
       'System Microsoft Edge WebView2 Runtime is required. Models, FFmpeg and local inference servers are separate and not bundled.'
       'App data: G:\AI-Video-Studio-2. No GPU acceptance has been performed in CI.'
       'See STUDIO2.md for paths and model settings.'
    ) | Set-Content -Encoding UTF8 (Join-Path $dist 'START-HERE.txt')
} finally { Pop-Location }
