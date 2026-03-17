@echo off
setlocal enabledelayedexpansion
title ClipCraft AI v2
color 0A

cd /d "%~dp0"

:: ── Environment ─────────────────────────────────────────────────────────────
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
set PYTHONUNBUFFERED=1

:: Force GPU visibility for CUDA
set CUDA_VISIBLE_DEVICES=0
set TOKENIZERS_PARALLELISM=false

echo.
echo  ========================================
echo    ClipCraft AI v2  ^|  GPU-Accelerated
echo  ========================================
echo.

:: ── Find Python ─────────────────────────────────────────────────────────────
set PY=
for %%P in (python python3 py) do (
    if not defined PY (
        %%P --version >nul 2>&1 && set "PY=%%P"
    )
)

if not defined PY (
    for %%L in (
        "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
        "%LOCALAPPDATA%\Python\pythoncore-3.13-64\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "C:\Python314\python.exe"
        "C:\Python313\python.exe"
        "C:\Python312\python.exe"
    ) do (
        if not defined PY if exist "%%~L" set "PY=%%~L"
    )
)

if not defined PY (
    echo  [ERROR] Python not found. Install from python.org
    pause & exit /b 1
)
echo  [OK] Python: %PY%

:: ── Find pythonw ─────────────────────────────────────────────────────────────
set PYW=
set "_pyw=%PY:python.exe=pythonw.exe%"
if exist "!_pyw!" set "PYW=!_pyw!"

:: ── FFmpeg ───────────────────────────────────────────────────────────────────
ffmpeg -version >nul 2>&1
if errorlevel 1 (
    echo  [WARN] FFmpeg not found - install from ffmpeg.org and add to PATH
) else (
    echo  [OK] FFmpeg found
)

:: ── GPU CUDA check ────────────────────────────────────────────────────────────
echo.
echo  Checking GPU / CUDA status...

%PY% -c "
import subprocess, sys

def check_cuda():
    try:
        import torch
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            vram = torch.cuda.get_device_properties(0).total_memory / 1e9
            version = torch.version.cuda
            print(f'CUDA_OK:{name}:{vram:.1f}:{version}')
        else:
            print('CUDA_MISSING')
    except ImportError:
        print('TORCH_MISSING')
    except Exception as e:
        print(f'CUDA_ERROR:{e}')

check_cuda()
" > .gpu_check.tmp 2>nul

set /p GPU_STATUS=<.gpu_check.tmp
del .gpu_check.tmp >nul 2>&1

if "!GPU_STATUS:~0,7!"=="CUDA_OK" (
    echo  [GPU] CUDA is working — RTX 4070 will be used for all AI tasks
    goto :deps_check
)

if "!GPU_STATUS!"=="CUDA_MISSING" (
    echo  [FIX] PyTorch installed but CUDA not available. Reinstalling with CUDA...
    goto :install_cuda
)

if "!GPU_STATUS!"=="TORCH_MISSING" (
    echo  [FIX] PyTorch not installed. Installing with CUDA support...
    goto :install_cuda
)

:: Unknown error — try reinstalling
echo  [FIX] GPU check failed (%GPU_STATUS%). Reinstalling with CUDA...
goto :install_cuda

:install_cuda
:: Delete deps flag to force full reinstall
del .deps_ok >nul 2>&1

echo  [>>] Installing PyTorch with CUDA 12.1 (for RTX 4070)...
echo       This downloads ~2GB — please wait...
echo.

%PY% -m pip install --upgrade pip --quiet

:: Install torch with CUDA 12.1 — works with RTX 4070 (Ada Lovelace)
%PY% -m pip install torch torchvision torchaudio ^
    --index-url https://download.pytorch.org/whl/cu121 ^
    --quiet --no-warn-script-location

if errorlevel 1 (
    echo  [WARN] CUDA 12.1 failed, trying CUDA 11.8...
    %PY% -m pip install torch torchvision torchaudio ^
        --index-url https://download.pytorch.org/whl/cu118 ^
        --quiet --no-warn-script-location
)

:: Install faster-whisper and ctranslate2 with CUDA support
%PY% -m pip install faster-whisper --quiet --no-warn-script-location

:: Install ctranslate2 CUDA wheel if needed
%PY% -c "import ctranslate2; print(ctranslate2.__version__)" >nul 2>&1
if errorlevel 1 (
    %PY% -m pip install ctranslate2 --quiet --no-warn-script-location
)

:: Verify CUDA now works
%PY% -c "
import torch
if torch.cuda.is_available():
    name = torch.cuda.get_device_name(0)
    vram = torch.cuda.get_device_properties(0).total_memory / 1e9
    print(f'  [SUCCESS] GPU ready: {name} ({vram:.1f}GB VRAM)')
    print(f'  CUDA version: {torch.version.cuda}')
else:
    print('  [WARN] CUDA still not available - check your NVIDIA drivers')
    print('  Download latest drivers: https://www.nvidia.com/drivers')
" 2>nul

goto :deps_check

:deps_check
:: ── Install remaining dependencies ──────────────────────────────────────────
if not exist ".deps_ok" (
    echo.
    echo  [>>] Installing dependencies...
    %PY% -m pip install -r requirements.txt --quiet --no-warn-script-location

    :: Try to install WhisperX (Opus's transcription backend)
    :: Needs CUDA PyTorch to be installed first
    echo  [>>] Installing WhisperX (Opus-grade transcription)...
    %PY% -m pip install whisperx --quiet --no-warn-script-location 2>nul
    if errorlevel 1 (
        echo  [--] WhisperX not available - using faster-whisper instead
    ) else (
        echo  [OK] WhisperX installed - word-level timestamps + speaker detection enabled
    )

    echo  1 > .deps_ok
    echo  [OK] Dependencies installed
)

:: ── Final GPU status ─────────────────────────────────────────────────────────
echo.
%PY% -c "
try:
    import torch
    if torch.cuda.is_available():
        name  = torch.cuda.get_device_name(0)
        vram  = torch.cuda.get_device_properties(0).total_memory / 1e9
        cuda  = torch.version.cuda
        print(f'  GPU:   {name}')
        print(f'  VRAM:  {vram:.1f} GB')
        print(f'  CUDA:  {cuda}')
        print()
        print('  Transcription: ~10-15x faster than CPU')
        print('  Video export:  NVENC hardware encoding')
    else:
        print('  [WARN] CUDA not available — running on CPU')
        print('  To fix: update NVIDIA drivers from nvidia.com/drivers')
except Exception as e:
    print(f'  [ERROR] {e}')
"

echo.
echo  [>>] Launching ClipCraft AI v2...
echo.

if defined PYW (
    start "" "!PYW!" "%~dp0ClipCraft.pyw"
) else (
    start "" "%PY%" "%~dp0main.py"
)
