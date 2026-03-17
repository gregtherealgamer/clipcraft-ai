@echo off
echo.
echo  ClipCraft GPU Diagnostic
echo  ========================
echo.

for %%P in (python python3) do (
    %%P --version >nul 2>&1 && set PY=%%P && goto :found
)
:found

%PY% -c "
import sys
print(f'Python: {sys.version}')
print()

# 1. PyTorch + CUDA
try:
    import torch
    print(f'PyTorch: {torch.__version__}')
    print(f'CUDA available: {torch.cuda.is_available()}')
    if torch.cuda.is_available():
        print(f'GPU name:  {torch.cuda.get_device_name(0)}')
        print(f'VRAM:      {torch.cuda.get_device_properties(0).total_memory / 1e9:.1f} GB')
        print(f'CUDA ver:  {torch.version.cuda}')
        print()
        print('STATUS: GPU READY - transcription will be ~15x faster than CPU')
    else:
        print()
        if '+cpu' in torch.__version__:
            print('STATUS: CPU-only PyTorch installed!')
            print('FIX:    Delete .deps_ok and re-run run.bat')
        else:
            print('STATUS: CUDA not available')
            print('FIX:    Update NVIDIA drivers: nvidia.com/drivers')
except ImportError:
    print('PyTorch: NOT INSTALLED')
    print('FIX: Delete .deps_ok and re-run run.bat')

print()

# 2. faster-whisper
try:
    import faster_whisper
    print(f'faster-whisper: {faster_whisper.__version__}')
except ImportError:
    print('faster-whisper: NOT INSTALLED')

# 3. ctranslate2
try:
    import ctranslate2
    print(f'ctranslate2: {ctranslate2.__version__}')
    devs = ctranslate2.get_supported_compute_types('cuda') if hasattr(ctranslate2,'get_supported_compute_types') else 'check above'
    print(f'  CUDA compute types: {devs}')
except Exception as e:
    print(f'ctranslate2: {e}')

# 4. FFmpeg NVENC
import subprocess
try:
    r = subprocess.run(['ffmpeg','-hide_banner','-encoders'], capture_output=True, text=True, timeout=5)
    has_nvenc = 'h264_nvenc' in r.stdout
    print()
    print(f'FFmpeg NVENC: {\"AVAILABLE\" if has_nvenc else \"NOT AVAILABLE - update FFmpeg\"}')
except:
    print('FFmpeg: not found')
"
echo.
pause
