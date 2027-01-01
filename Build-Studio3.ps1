# CI/development Windows machine. Build only. No user model downloads.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
  python -m pip install --disable-pip-version-check -r requirements-desktop.txt pyinstaller==6.22.3
  if ($LASTEXITCODE -ne 0) { throw 'Build dependencies failed.' }
  python -m PyInstaller --noconfirm --clean --onedir --windowed --name AI-Video-Studio-3 --collect-all webview --collect-all pythonnet --hidden-import clr --add-data 'studio3/web;studio3/web' --add-data 'studio3/wangp_worker.py;studio3' --add-data 'studio3/h3_worker.py;studio3' --add-data 'LTX25_FAST_API.json;.' --add-data 'tools/voxcpm2/synthesize.py;tools/voxcpm2' DesktopEntry3.py
  if ($LASTEXITCODE -ne 0) { throw 'Studio 3 build failed.' }
  Copy-Item STUDIO3.md,LICENSE,Install-Studio3.ps1 -Destination 'dist\AI-Video-Studio-3'
} finally { Pop-Location }
