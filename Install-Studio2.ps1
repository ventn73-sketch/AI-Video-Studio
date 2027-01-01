# AI Video Studio 2.0: offline setup for existing dependencies. Run manually on Windows.
param([string]$Target = 'G:\AI-Video-Studio-2')
$ErrorActionPreference = 'Stop'
$Target = [IO.Path]::GetFullPath($Target)
if ([IO.Path]::GetPathRoot($Target) -ne 'G:\') { throw 'Target must be on G:.' }
if (!(Test-Path 'G:\')) { throw 'G: is not available.' }
$source = $PSScriptRoot
if (!(Test-Path (Join-Path $source 'studio2\app.py'))) { throw 'Extract the full repository first.' }
New-Item -ItemType Directory -Path $Target -Force | Out-Null
foreach ($relative in @('cache','temp','output','runtime','cache\pip','cache\python','cache\hf','cache\torch','cache\uv','cache\cuda','cache\triton')) {
    New-Item -ItemType Directory -Path (Join-Path $Target $relative) -Force | Out-Null
}
$env:TEMP = Join-Path $Target 'temp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PIP_CACHE_DIR = Join-Path $Target 'cache\pip'
$env:HF_HOME = Join-Path $Target 'cache\hf'
$env:TORCH_HOME = Join-Path $Target 'cache\torch'
$env:UV_CACHE_DIR = Join-Path $Target 'cache\uv'
$env:CUDA_CACHE_PATH = Join-Path $Target 'cache\cuda'
$env:TRITON_CACHE_DIR = Join-Path $Target 'cache\triton'
$env:PYTHONPYCACHEPREFIX = Join-Path $Target 'cache\python'
$env:PYTHONUTF8 = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:STUDIO2_HOME = $Target
# Never overwrite the original workspace or local settings/projects.
if ([IO.Path]::GetFullPath($source).TrimEnd('\') -ne $Target.TrimEnd('\')) {
    foreach ($name in @('studio2','tools','LTX25_FAST_API.json','START-STUDIO2.cmd','Install-Studio2.ps1','STUDIO2.md','LICENSE')) {
        Copy-Item -Path (Join-Path $source $name) -Destination $Target -Recurse -Force
    }
}
$venv = Join-Path $Target 'runtime\venv'
$python = Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path $python)) {
    if (!(Get-Command py -ErrorAction SilentlyContinue)) { throw 'Existing Python 3.12 launcher is required. No automatic download.' }
    & py -3.12 -m venv --without-pip $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create local venv.' }
}
Push-Location $Target
try {
    & $python -c "from studio2.settings import Settings; Settings()"
    if ($LASTEXITCODE -ne 0) { throw 'Settings initialization failed.' }
    & $python -m studio2.app --help
    if ($LASTEXITCODE -ne 0) { throw 'Application import failed.' }
} finally { Pop-Location }
Write-Host "Installed: $Target. Run START-STUDIO2.cmd. Configure existing local services in the settings screen."
