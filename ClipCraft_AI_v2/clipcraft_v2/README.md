<div align="center">

# ⚡ ClipCraft AI v2

**The free, local, GPU-accelerated Opus Pro alternative.**  
Turn any long video into viral short clips — runs 100% on your machine.

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=flat-square&logo=python)](https://python.org)
[![GPU](https://img.shields.io/badge/GPU-RTX%204070%20Ready-76b900?style=flat-square&logo=nvidia)](https://developer.nvidia.com/cuda-downloads)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078d4?style=flat-square&logo=windows)](https://github.com)

</div>

---

## 🎬 What is ClipCraft AI?

ClipCraft AI is a fully local, open-source alternative to [OpusClip](https://opus.pro) that runs entirely on your own hardware. No subscriptions, no cloud uploads, no watermarks — just fast, GPU-accelerated video clipping.

### ✅ Feature Comparison

| Feature | OpusClip Pro ($14.5/mo) | ClipCraft AI (Free) |
|---|:---:|:---:|
| AI viral clip detection | ✅ | ✅ |
| Opus-style animated captions | ✅ | ✅ |
| Word-level timestamps (WhisperX) | ✅ | ✅ |
| Speaker diarization | ✅ | ✅ |
| ClipAnything (visual detection) | ✅ | ✅ |
| Prompt-based clipping | ✅ | ✅ |
| Face tracking / Smart reframe | ✅ | ✅ |
| 9:16 vertical export | ✅ | ✅ |
| Social media publishing | ✅ | ✅ |
| GPU acceleration (NVENC) | ✅ | ✅ |
| Filler word removal | ✅ | ✅ |
| B-roll insertion | ✅ | ✅ |
| XML export (Premiere/DaVinci) | ✅ | ✅ |
| Batch processing / playlists | ✅ | ✅ |
| Cost | **$14.5–29/mo** | **FREE** |
| Runs locally / no cloud | ❌ | ✅ |
| No watermark | ❌ (free tier) | ✅ |

---

## 🚀 Quick Start

### Windows (Recommended)

```
1. Download the latest release ZIP
2. Extract to any folder
3. Double-click run.bat
4. Done — it auto-installs everything including GPU drivers
```

`run.bat` automatically:
- Detects your NVIDIA GPU (RTX 4070, 3000-series, etc.)
- Installs PyTorch with CUDA 12.1 support
- Installs WhisperX, faster-whisper, and all dependencies
- Verifies GPU is working before launch

### Manual Install

```bash
# Clone the repo
git clone https://github.com/YOUR_USERNAME/clipcraft-ai.git
cd clipcraft-ai

# Install CUDA PyTorch (for NVIDIA GPU)
pip install torch --index-url https://download.pytorch.org/whl/cu121

# Install dependencies
pip install -r requirements.txt

# Optional: WhisperX (best transcription quality)
pip install whisperx

# Run
python main.py
```

---

## 🧠 How It Works

### Clip Detection Modes

**🎙 Speech Mode** — Transcription-based (best for podcasts, interviews, vlogs)
- Uses WhisperX / faster-whisper on GPU for ~15x faster transcription
- Scores clips on: Hook strength, Energy, Word density, Sentiment, Pacing
- Detects genre automatically (music, gaming, sports, lecture, etc.)

**👁 Visual / ClipAnything Mode** — Works on ANY video, no speech needed
- Analyzes every frame via FFmpeg frame pipe (no OpenCV required)
- Scores segments by motion energy, scene cut density, visual complexity
- Perfect for: sports highlights, cooking, travel, gaming, nature videos

**⚡ Both Mode** — Combines speech + visual scoring with NMS merging

### Captions
Exact Opus-style animated captions:
- 78px bold ALL CAPS text, 3 words per group
- 🟢 **Lime green** highlights for content words
- 🟡 **Yellow** highlights for high-impact words (amazing, nothing, never...)
- Solo word groups for emphatic moments (YES, RIGHT, WOW)
- Auto emoji injection (📱💥👑🥊🔥)
- Hook title card for first 2.5 seconds

### GPU Acceleration
- **Transcription**: CUDA float16 on RTX 4070 = ~15x faster than CPU
- **Export**: NVENC hardware encoding = ~10x faster, 3 parallel streams
- **Detection**: Parallel window scoring via ThreadPoolExecutor

---

## 📁 Project Structure

```
clipcraft_v2/
├── main.py                    # Main GUI (Tkinter, 5600+ lines)
├── run.bat                    # Windows launcher with auto GPU setup
├── check_gpu.bat              # GPU diagnostic tool
├── requirements.txt
├── core/
│   ├── clip_detector.py       # Virality scoring engine
│   ├── clip_anything.py       # Visual/ClipAnything detection
│   ├── video_processor.py     # FFmpeg, NVENC, captions, export
│   └── transcriber.py         # WhisperX + faster-whisper + GPU
├── gui/
│   └── theme.py               # Dark theme (Linear/Vercel-inspired)
├── utils/
│   ├── downloader.py          # yt-dlp + playlist support
│   ├── settings_manager.py
│   └── project_manager.py
├── social/
│   ├── platforms.py           # YouTube, TikTok, Instagram, Twitter, Facebook
│   └── publisher.py           # Parallel publishing
└── plugins/
    ├── plugin_base.py
    └── plugin_manager.py
```

---

## ⚙️ Requirements

- **OS**: Windows 10/11 (macOS/Linux with minor tweaks)
- **Python**: 3.10+
- **GPU**: NVIDIA RTX (3000/4000 series recommended) for full GPU acceleration
- **FFmpeg**: Must be in PATH — [Download here](https://ffmpeg.org/download.html)
- **RAM**: 8GB minimum, 16GB recommended for large-v3 model

---

## 🔧 Settings

| Setting | Default | Notes |
|---|---|---|
| Whisper model | `tiny` | `large-v3` for best quality (needs GPU) |
| Clip length | `60s` | 15s / 30s / 60s / 90s |
| Caption style | `Opus Bold` | 6 styles available |
| Face tracking | On | Multi-frame EMA tracking |
| GPU export | Auto | NVENC if available |

---

## 🔑 Optional: Speaker Diarization

To enable who-said-what speaker labeling:

1. Get a free token at [huggingface.co](https://huggingface.co)
2. Accept the pyannote model terms
3. Set env variable: `set HUGGINGFACE_TOKEN=your_token_here`
4. Speaker labels (SPEAKER_00, SPEAKER_01) appear in transcript

---

## 📣 Social Publishing

Connect your accounts in the Publish tab:
- YouTube Shorts
- TikTok
- Instagram Reels  
- Twitter/X
- Facebook Reels

Uses OAuth 2.0 — credentials stored locally in `~/.clipcraft_v2_social.json`

---

## 🧩 Plugin System

Drop a `.py` file in `plugins/` to extend ClipCraft:

```python
from plugins.plugin_base import ClipCraftPlugin

class MyPlugin(ClipCraftPlugin):
    name = "My Plugin"
    
    def on_clips_found(self, clips, video_path):
        # Modify clips after detection
        return clips
    
    def on_export_done(self, clip, output_path):
        # Do something after each export
        pass
```

---

## 📄 License

MIT License — free to use, modify, and distribute.

---

<div align="center">
Built as a free alternative to OpusClip.<br>
<b>No cloud. No subscription. No limits.</b>
</div>
