@echo off
setlocal
cd /d "%~dp0"
if /I not "%~d0"=="G:" (
  echo Install AI Video Studio 2 on G: first.
  exit /b 1
)
set "STUDIO2_HOME=%~dp0"
set "TEMP=%~dp0temp"
set "TMP=%TEMP%"
set "TMPDIR=%TEMP%"
set "PYTHONUTF8=1"
set "PYTHONPYCACHEPREFIX=%~dp0cache\python"
set "HF_HOME=%~dp0cache\hf"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"
set "TORCH_HOME=%~dp0cache\torch"
set "UV_CACHE_DIR=%~dp0cache\uv"
set "PIP_CACHE_DIR=%~dp0cache\pip"
set "CUDA_CACHE_PATH=%~dp0cache\cuda"
set "TRITON_CACHE_DIR=%~dp0cache\triton"
if not exist "%~dp0runtime\venv\Scripts\python.exe" (
  echo Run Install-Studio2.ps1 first.
  pause
  exit /b 1
)
"%~dp0runtime\venv\Scripts\python.exe" -m studio2.app
if errorlevel 1 pause
