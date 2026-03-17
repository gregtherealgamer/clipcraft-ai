"""
ClipCraft AI — Transcription Engine v3
Based on Opus's own tech stack (github.com/opus-pro/whisperX):
  - WhisperX backend: word-level timestamps + speaker diarization
  - faster-whisper CUDA float16 on RTX 4070 (~15x faster than CPU)
  - Speaker diarization: labels each segment SPEAKER_00, SPEAKER_01 etc.
  - VAD filter removes silence before transcription
  - Fallback chain: WhisperX → faster-whisper → openai-whisper
"""

import os
import json
import threading
import subprocess
import tempfile
from typing import Optional, Callable

# ── Model catalogue ──────────────────────────────────────────────────────── #

SUPPORTED_LANGUAGES = {
    "Auto Detect": None, "English": "en", "Spanish": "es", "French": "fr",
    "German": "de", "Portuguese": "pt", "Italian": "it", "Dutch": "nl",
    "Russian": "ru", "Japanese": "ja", "Korean": "ko", "Chinese": "zh",
    "Arabic": "ar", "Hindi": "hi", "Polish": "pl", "Turkish": "tr",
    "Indonesian": "id", "Vietnamese": "vi", "Swedish": "sv",
    "Norwegian": "no", "Danish": "da", "Finnish": "fi", "Ukrainian": "uk",
    "Greek": "el", "Czech": "cs", "Romanian": "ro", "Hungarian": "hu",
}

MODELS = ["tiny", "base", "small", "medium", "large", "large-v2", "large-v3"]

MODEL_INFO = {
    "tiny":     {"size":"~75MB",  "speed":"⚡⚡⚡⚡⚡","accuracy":"★☆☆☆","note":"Fastest — great for clip detection"},
    "base":     {"size":"~145MB", "speed":"⚡⚡⚡⚡", "accuracy":"★★☆☆","note":"Good balance"},
    "small":    {"size":"~465MB", "speed":"⚡⚡⚡",  "accuracy":"★★★☆","note":"Better accuracy"},
    "medium":   {"size":"~1.5GB", "speed":"⚡⚡",   "accuracy":"★★★★","note":"High accuracy"},
    "large":    {"size":"~3GB",   "speed":"⚡",     "accuracy":"★★★★+","note":"Best quality"},
    "large-v2": {"size":"~3GB",   "speed":"⚡",     "accuracy":"★★★★+","note":"Best quality"},
    "large-v3": {"size":"~3GB",   "speed":"⚡",     "accuracy":"★★★★★","note":"Best ever (needs GPU)"},
}


# ── Device detection ─────────────────────────────────────────────────────── #

def _detect_compute_device():
    """
    Detect best device. RTX 4070 (8GB) → cuda float16.
    Returns (device, compute_type, description).
    """
    try:
        import torch
    except ImportError:
        cores = os.cpu_count() or 4
        return "cpu", "int8", f"CPU ({cores} threads) — install PyTorch+CUDA for GPU speed"

    if not torch.cuda.is_available():
        reason = ("CPU-only PyTorch installed — delete .deps_ok and re-run"
                  if "+cpu" in torch.__version__ or "cpu" in torch.__version__
                  else "NVIDIA drivers not found or outdated")
        cores = os.cpu_count() or 4
        return "cpu", "int8", f"CPU ({cores} threads) [{reason}]"

    try:
        gpu_name = torch.cuda.get_device_name(0)
        vram_gb  = torch.cuda.get_device_properties(0).total_memory / 1e9
        cuda_ver = torch.version.cuda or "?"
        compute  = "float16" if vram_gb >= 6 else ("int8_float16" if vram_gb >= 3 else "int8")
        return "cuda", compute, f"GPU: {gpu_name} ({vram_gb:.0f}GB, CUDA {cuda_ver})"
    except Exception as e:
        cores = os.cpu_count() or 4
        return "cpu", "int8", f"CPU ({cores} threads) [GPU init error: {e}]"


# ── Audio extraction ─────────────────────────────────────────────────────── #

def _extract_audio_wav(media_path: str, progress_cb=None) -> str:
    """Pre-extract audio to mono 16kHz WAV for best transcription performance."""
    wav_path = tempfile.mktemp(suffix=".wav")
    try:
        if progress_cb: progress_cb(0.03, "Extracting audio track...")
        subprocess.run(
            ["ffmpeg", "-y", "-i", media_path,
             "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
             wav_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=True, timeout=300,
        )
        return wav_path
    except Exception:
        try: os.remove(wav_path)
        except: pass
        return media_path


# ── WhisperX backend (Opus's own tech) ──────────────────────────────────── #

def _try_whisperx(model_size, wav_path, language, word_timestamps, progress_cb,
                  cancel_event=None, enable_diarization=False):
    """
    WhisperX: faster-whisper + phoneme-level alignment + optional speaker diarization.
    This is exactly what Opus uses (github.com/opus-pro/whisperX).
    Provides much tighter word timestamps than vanilla faster-whisper.
    """
    try:
        import whisperx
    except ImportError:
        return None   # fall through to faster-whisper

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("Cancelled")

    device, compute_type, device_desc = _detect_compute_device()
    batch_size = 16 if device == "cuda" else 4

    if progress_cb:
        progress_cb(0.12, f"⚡ WhisperX [{device.upper()}] — {device_desc}...")

    try:
        # Step 1: transcribe
        model = whisperx.load_model(model_size, device,
                                     compute_type=compute_type,
                                     language=language)
        audio  = whisperx.load_audio(wav_path)
        result = model.transcribe(audio, batch_size=batch_size,
                                   language=language)
        del model

        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Cancelled")

        if progress_cb: progress_cb(0.55, "WhisperX: aligning word timestamps...")

        # Step 2: align — phoneme-level word timestamps (much tighter than Whisper default)
        try:
            lang_code = result.get("language", language or "en")
            align_model, metadata = whisperx.load_align_model(
                language_code=lang_code, device=device)
            result = whisperx.align(
                result["segments"], align_model, metadata,
                audio, device, return_char_alignments=False)
            del align_model
        except Exception as ae:
            import sys
            print(f"[ClipCraft] WhisperX alignment skipped: {ae}", file=sys.stderr)

        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Cancelled")

        # Step 3: speaker diarization (optional — needs HuggingFace token)
        if enable_diarization:
            try:
                hf_token = os.environ.get("HUGGINGFACE_TOKEN", "")
                if hf_token:
                    if progress_cb: progress_cb(0.75, "Identifying speakers...")
                    diarize_model = whisperx.DiarizationPipeline(
                        use_auth_token=hf_token, device=device)
                    diarize_segs  = diarize_model(audio)
                    result        = whisperx.assign_word_speakers(diarize_segs, result)
            except Exception as de:
                import sys
                print(f"[ClipCraft] Diarization skipped: {de}", file=sys.stderr)

        # Convert to ClipCraft segment format
        segments  = []
        full_text = ""
        for i, seg in enumerate(result.get("segments", [])):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Cancelled")

            text = seg.get("text", "").strip()
            full_text += " " + text

            words = []
            if word_timestamps:
                for w in seg.get("words", []):
                    if "start" in w and "end" in w:
                        words.append({
                            "word":    w.get("word", ""),
                            "start":   round(float(w["start"]), 3),
                            "end":     round(float(w["end"]), 3),
                            "prob":    round(float(w.get("score", 0.9)), 3),
                            "speaker": w.get("speaker", ""),
                        })

            segments.append({
                "id":          i,
                "start":       round(float(seg.get("start", 0)), 2),
                "end":         round(float(seg.get("end", 0)), 2),
                "text":        text,
                "words":       words,
                "speaker":     seg.get("speaker", ""),
                "avg_logprob": round(float(seg.get("avg_logprob", -0.3)), 3),
            })

            if progress_cb and i % 5 == 0:
                total = max(segments[-1]["end"], 1)
                pct   = 0.55 + 0.35 * min(seg.get("end", 0) / total, 1.0)
                progress_cb(pct, f"WhisperX [{device.upper()}] {int(seg.get('end',0))}s...")

        # Extract speaker list
        speakers = sorted(set(
            s["speaker"] for s in segments if s.get("speaker")))

        return {
            "text":        full_text.strip(),
            "language":    result.get("language", language or "en"),
            "segments":    segments,
            "word_count":  len(full_text.split()),
            "duration":    segments[-1]["end"] if segments else 0,
            "backend":     f"whisperx/{device}",
            "speakers":    speakers,
            "has_diarization": bool(speakers),
        }

    except ImportError:
        return None
    except Exception as e:
        import sys
        print(f"[ClipCraft] WhisperX error: {e} — falling back to faster-whisper", file=sys.stderr)
        return None


# ── faster-whisper backend ──────────────────────────────────────────────── #

def _try_faster_whisper(model_size, wav_path, language, word_timestamps, progress_cb,
                         cancel_event=None):
    """faster-whisper: GPU CUDA float16, CPU INT8 fallback."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("Cancelled")

    device, compute_type, device_desc = _detect_compute_device()

    if progress_cb:
        icon = "⚡ GPU" if device == "cuda" else "🖥 CPU"
        progress_cb(0.12, f"{icon} — Loading '{model_size}'  ({device_desc})...")

    try:
        model_kwargs = dict(device=device, compute_type=compute_type)
        if device == "cpu":
            model_kwargs["cpu_threads"] = max(os.cpu_count() or 4, 4)
            model_kwargs["num_workers"] = 2
        else:
            model_kwargs["num_workers"] = 1
        model = WhisperModel(model_size, **model_kwargs)

    except Exception as exc:
        err = str(exc).lower()
        if device == "cuda" and any(k in err for k in ("cuda","gpu","memory","cublas","out of")):
            if progress_cb:
                progress_cb(0.12, f"⚠ GPU failed — falling back to CPU...")
            import sys
            print(f"[ClipCraft] CUDA init failed: {exc}. Retrying CPU.", file=sys.stderr)
            device, compute_type = "cpu", "int8"
            model = WhisperModel(model_size, device="cpu", compute_type="int8",
                                 cpu_threads=max(os.cpu_count() or 4, 4))
        else:
            raise

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("Cancelled")

    if progress_cb:
        progress_cb(0.22, f"Transcribing [{device.upper()}]...")

    kw = dict(
        beam_size=4, word_timestamps=word_timestamps,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
        condition_on_previous_text=False,
        temperature=0.0,
        compression_ratio_threshold=2.4,
    )
    if language:
        kw["language"] = language

    seg_gen, info = model.transcribe(wav_path, **kw)
    total    = max(info.duration, 1.0)
    segments = []

    for i, seg in enumerate(seg_gen):
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Transcription cancelled by user")
        if progress_cb and i % 3 == 0:
            pct = 0.22 + 0.70 * min(seg.end / total, 1.0)
            progress_cb(pct, f"[{device.upper()}] {int(seg.end)}s / {int(total)}s")

        words = []
        if word_timestamps and seg.words:
            for w in seg.words:
                words.append({"word": w.word, "start": round(w.start, 3),
                               "end": round(w.end, 3), "prob": round(w.probability, 3),
                               "speaker": ""})
        segments.append({
            "id": i, "start": round(seg.start, 2), "end": round(seg.end, 2),
            "text": seg.text.strip(), "words": words, "speaker": "",
            "avg_logprob": round(seg.avg_logprob, 3),
        })

    full_text = " ".join(s["text"] for s in segments)
    return {
        "text":      full_text,
        "language":  info.language or (language or "en"),
        "segments":  segments,
        "word_count": len(full_text.split()),
        "duration":  segments[-1]["end"] if segments else 0,
        "backend":   f"faster-whisper/{device}",
        "speakers":  [],
        "has_diarization": False,
    }


# ── openai-whisper fallback ──────────────────────────────────────────────── #

def _transcribe_openai(model, wav_path, language, word_timestamps, progress_cb):
    if progress_cb: progress_cb(0.22, "Transcribing with openai-whisper (CPU)...")
    options = {"word_timestamps": word_timestamps, "verbose": False}
    if language: options["language"] = language

    result   = model.transcribe(wav_path, **options)
    segments = []
    for i, seg in enumerate(result.get("segments", [])):
        words = []
        if word_timestamps:
            for w in seg.get("words", []):
                words.append({"word": w.get("word",""), "start": round(w.get("start",0),3),
                               "end": round(w.get("end",0),3), "prob": round(w.get("probability",0.9),3),
                               "speaker": ""})
        segments.append({
            "id": i, "start": round(seg["start"],2), "end": round(seg["end"],2),
            "text": seg["text"].strip(), "words": words, "speaker": "",
            "avg_logprob": round(seg.get("avg_logprob",-0.3),3),
        })

    full_text = " ".join(s["text"] for s in segments)
    return {
        "text": full_text, "language": result.get("language", language or "en"),
        "segments": segments, "word_count": len(full_text.split()),
        "duration": segments[-1]["end"] if segments else 0,
        "backend": "openai-whisper/cpu", "speakers": [], "has_diarization": False,
    }


# ── Public Transcriber class ─────────────────────────────────────────────── #

class Transcriber:
    def __init__(self, model_size: str = "tiny", language=None,
                 word_timestamps: bool = True, enable_diarization: bool = False):
        self.model_size          = model_size
        self.language            = language
        self.word_timestamps     = word_timestamps
        self.enable_diarization  = enable_diarization
        self._model              = None
        self._lock               = threading.Lock()

    def load_model(self, progress_cb=None) -> bool:
        """Pre-warm the model. Not required — transcribe() handles this."""
        for backend_name, check in [
            ("WhisperX",       lambda: __import__("whisperx")),
            ("faster-whisper", lambda: __import__("faster_whisper")),
            ("openai-whisper", lambda: __import__("whisper")),
        ]:
            try:
                check()
                _, _, desc = _detect_compute_device()
                if progress_cb:
                    progress_cb(0.08, f"{backend_name} ready — {desc}")
                return True
            except ImportError:
                continue
        raise RuntimeError(
            "No transcription backend.\n"
            "Run: pip install faster-whisper\n"
            "Or:  pip install openai-whisper")

    def transcribe(self, media_path: str, progress_cb=None,
                   cancel_event=None) -> dict:
        """
        Transcribe audio/video. Returns dict with:
        text, language, segments (with word timestamps), speakers, backend, etc.
        """
        wav_path = None
        temp_wav = False
        try:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Cancelled before start")

            extracted = _extract_audio_wav(media_path, progress_cb)
            temp_wav  = (extracted != media_path)
            wav_path  = extracted

            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Cancelled after audio extract")

            # 1. Try WhisperX (Opus's method — best timestamps + diarization)
            result = _try_whisperx(
                self.model_size, wav_path, self.language,
                self.word_timestamps, progress_cb, cancel_event,
                enable_diarization=self.enable_diarization)

            # 2. Try faster-whisper (GPU-accelerated)
            if result is None:
                result = _try_faster_whisper(
                    self.model_size, wav_path, self.language,
                    self.word_timestamps, progress_cb, cancel_event)

            # 3. Fallback: openai-whisper
            if result is None:
                if self._model is None:
                    self.load_model(progress_cb)
                    try:
                        import whisper
                        with self._lock:
                            self._model = whisper.load_model(self.model_size)
                    except ImportError:
                        raise RuntimeError("No transcription backend available.")
                result = _transcribe_openai(
                    self._model, wav_path, self.language,
                    self.word_timestamps, progress_cb)

            if progress_cb:
                backend = result.get("backend", "whisper")
                segs    = len(result.get("segments", []))
                spkrs   = result.get("speakers", [])
                spk_str = f"  •  {len(spkrs)} speakers" if spkrs else ""
                progress_cb(1.0, f"✅ Done — {segs} segments [{backend}]{spk_str}")

            return result

        finally:
            if temp_wav and wav_path and os.path.exists(wav_path):
                try: os.remove(wav_path)
                except: pass

    def save(self, transcript: dict, path: str):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(transcript, f, indent=2, ensure_ascii=False)

    def load(self, path: str) -> dict:
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def change_model(self, model_size: str):
        self.model_size = model_size
        with self._lock:
            self._model = None
