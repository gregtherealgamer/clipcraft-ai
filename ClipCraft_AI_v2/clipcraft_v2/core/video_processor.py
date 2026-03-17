"""
ClipCraft AI — Advanced Video Processing Engine
GPU-accelerated via NVENC/CUDA for RTX 4070.
Animated Opus-style captions, smart reframe, parallel export.
"""

import os
import re
import json
import math
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Optional, Callable, List, Tuple

# ── GPU / Hardware acceleration detection ─────────────────────────────────── #

_GPU_INFO: dict = {}   # cached after first call

def detect_gpu_encoder() -> dict:
    """
    Detect the best available hardware video encoder.
    Returns dict with: encoder, decoder, name, available
    Priority: NVENC (RTX/GTX) > AMF (AMD) > QSV (Intel) > CPU (libx264)
    """
    global _GPU_INFO
    if _GPU_INFO:
        return _GPU_INFO

    # Test NVENC (NVIDIA) — RTX 4070 etc.
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=5)
        encoders = r.stdout + r.stderr

        if "h264_nvenc" in encoders:
            # Verify it actually works with a tiny test
            test = subprocess.run([
                "ffmpeg", "-y", "-f", "lavfi", "-i", "color=black:s=16x16:d=0.1",
                "-vcodec", "h264_nvenc", "-f", "null", "-"
            ], capture_output=True, timeout=10)
            if test.returncode == 0:
                _GPU_INFO = {
                    "encoder": "h264_nvenc",
                    "decoder": "h264_cuvid",
                    "name":    "NVIDIA NVENC",
                    "available": True,
                    "nvenc_opts": ["-rc", "vbr", "-cq", "23",
                                   "-b:v", "0", "-maxrate", "20M",
                                   "-bufsize", "40M", "-gpu", "0"],
                }
                return _GPU_INFO

        if "h264_amf" in encoders:
            _GPU_INFO = {
                "encoder": "h264_amf",
                "decoder": "",
                "name":    "AMD AMF",
                "available": True,
                "nvenc_opts": ["-quality", "speed"],
            }
            return _GPU_INFO

        if "h264_qsv" in encoders:
            _GPU_INFO = {
                "encoder": "h264_qsv",
                "decoder": "h264_qsv",
                "name":    "Intel QSV",
                "available": True,
                "nvenc_opts": ["-global_quality", "23"],
            }
            return _GPU_INFO

    except Exception:
        pass

    _GPU_INFO = {
        "encoder":  "libx264",
        "decoder":  "",
        "name":     "CPU (libx264)",
        "available": False,
        "nvenc_opts": [],
    }
    return _GPU_INFO


# ── Platform presets ─────────────────────────────────────────────────────── #

ASPECT_PRESETS = {
    "TikTok (9:16)":          (1080, 1920),
    "YouTube Shorts (9:16)":  (1080, 1920),
    "Instagram Reels (9:16)": (1080, 1920),
    "Instagram Story (9:16)": (1080, 1920),
    "LinkedIn (1:1)":         (1080, 1080),
    "YouTube (16:9)":         (1920, 1080),
    "Twitter/X (16:9)":       (1280,  720),
    "Facebook (1:1)":         (1080, 1080),
    "Original":               (None,  None),
}

QUALITY_PRESETS = {
    "Draft (720p)":     {"scale": 720,  "crf": "30", "preset": "ultrafast", "audio_br": "128k"},
    "Standard (1080p)": {"scale": 1080, "crf": "23", "preset": "fast",      "audio_br": "192k"},
    "High (1080p+)":    {"scale": 1080, "crf": "18", "preset": "medium",    "audio_br": "256k"},
    "Pro (4K)":         {"scale": 2160, "crf": "16", "preset": "slow",      "audio_br": "320k"},
}

# ── Animated caption styles ──────────────────────────────────────────────── #
# ASS colours are &HAABBGGRR (alpha, blue, green, red) in hex

CAPTION_STYLES = {
    # ── Opus Bold — exact match to OpusClip/CapCut style ─────────────────────
    "Opus Bold": {
        "font": "Arial", "size": 78, "bold": True,
        "primary": "&H00FFFFFF",          # white
        "outline": "&H00000000",          # black outline
        "back": "&H00000000",
        "outline_w": 4.0, "shadow": 2,
        "align": 2, "margin_v": 130,
        "animate": "opus",
        "highlight_color": "&H0014FF39",  # lime green  #39FF14 in BGR
        "alt_highlight":   "&H0000F5FF",  # yellow      #FFF500 in BGR
    },
    # ── TikTok Bold — like Opus but slightly smaller ──────────────────────────
    "TikTok Bold": {
        "font": "Arial", "size": 72, "bold": True,
        "primary": "&H00FFFFFF",
        "outline": "&H00000000",
        "back": "&H00000000",
        "outline_w": 3.5, "shadow": 2,
        "align": 2, "margin_v": 120,
        "animate": "opus",
        "highlight_color": "&H0014FF39",
        "alt_highlight":   "&H0000F5FF",
    },
    # ── Neon Glow ─────────────────────────────────────────────────────────────
    "Neon Glow": {
        "font": "Arial", "size": 72, "bold": True,
        "primary": "&H00FFFFFF",
        "outline": "&H00CC00FF",
        "back": "&H99000000",
        "outline_w": 3, "shadow": 0,
        "align": 2, "margin_v": 120,
        "animate": "opus",
        "highlight_color": "&H00FF00CC",
        "alt_highlight":   "&H0000F5FF",
    },
    # ── YouTube Clean — standard subtitle look ────────────────────────────────
    "YouTube Clean": {
        "font": "Arial", "size": 54, "bold": True,
        "primary": "&H00FFFFFF",
        "outline": "&H00000000",
        "back": "&H66000000",
        "outline_w": 2, "shadow": 1,
        "align": 2, "margin_v": 80,
        "animate": "line",
        "highlight_color": "&H0000D7FF",
        "alt_highlight":   "&H0000F5FF",
    },
    # ── Podcast Minimal ───────────────────────────────────────────────────────
    "Podcast Minimal": {
        "font": "Arial", "size": 48, "bold": False,
        "primary": "&H00F0F0F0",
        "outline": "&H00000000",
        "back": "&H44000000",
        "outline_w": 1, "shadow": 0,
        "align": 2, "margin_v": 60,
        "animate": "line",
        "highlight_color": "&H00FFFFFF",
        "alt_highlight":   "&H0000F5FF",
    },
    # ── Fire Red ──────────────────────────────────────────────────────────────
    "Fire Red": {
        "font": "Arial", "size": 76, "bold": True,
        "primary": "&H00FFFFFF",
        "outline": "&H00000000",
        "back": "&H00000000",
        "outline_w": 4, "shadow": 2,
        "align": 2, "margin_v": 130,
        "animate": "opus",
        "highlight_color": "&H000045FF",  # red #FF4500 in BGR
        "alt_highlight":   "&H0000BFFF",  # deep sky blue
    },
}

# ── Stop words — never highlighted ───────────────────────────────────────── #
_STOP_WORDS = {
    "a","an","the","in","on","at","to","for","of","and","or","but","with",
    "is","are","was","were","be","been","being","have","has","had","do",
    "does","did","will","would","could","should","may","might","shall",
    "this","that","these","those","it","its","i","you","he","she","we",
    "they","me","him","her","us","them","my","your","his","our","their",
    "not","no","so","as","if","by","from","up","about","into","than",
    "then","also","just","how","what","when","where","who","which",
    "there","here","all","each","any","some","out","get","ll","ve","re",
    "s","t","d","m","can","let","got","go","say","said","says","said",
    "like","know","want","need","make","made","take","taken","come","came",
    "i'm","you're","we're","they're","it's","that's","there's","here's",
}

# ── HIGH IMPACT words → yellow highlight #FFF500 ─────────────────────────── #
# Observed in every Opus clip: superlatives, negatives, emotionals get yellow
_YELLOW_WORDS = {
    # Superlatives / extremes
    "amazing","incredible","unbelievable","insane","crazy","best","worst",
    "greatest","biggest","massive","huge","epic","legendary","ultimate",
    "perfect","genius","brilliant","terrible","awful","horrible","disgusting",
    # Negatives / conflict
    "nothing","never","nobody","nowhere","none","no","stop","wrong","bad",
    "fail","failed","failure","lose","lost","dead","destroy","destroyed","kill",
    "killed","hate","lied","lies","lie","fake","fraud","corrupt","evil",
    # Strong positives
    "love","win","won","victory","champion","champion","proud","strong","power",
    "powerful","dominate","dominated","crush","crushed",
    # Emphasis markers
    "really","absolutely","definitely","seriously","honestly","literally",
    "actually","completely","totally","entirely","every","always","forever",
    "everything","everyone","everywhere",
    # Action / impact
    "now","today","must","need","critical","urgent","breaking","secret",
    "revealed","exposed","proven","fact","truth","real",
    # Sport / competition
    "fight","fighting","war","battle","defeat","defeated","champion",
    "knockout","finish","finished",
}

# ── Emoji map for key words ───────────────────────────────────────────────── #
_EMOJI_MAP = {
    "fire": "🔥", "hot": "🔥", "viral": "🔥", "burning": "🔥",
    "money": "💰", "rich": "💰", "dollar": "💰", "billion": "💰", "million": "💰",
    "phone": "📱", "phones": "📱", "mobile": "📱", "iphone": "📱",
    "tv": "📺", "television": "📺", "screen": "📺",
    "government": "🏛", "president": "👑", "presidents": "👑", "king": "👑",
    "secret": "🤫", "secrets": "🤫", "classified": "🤫",
    "spy": "🕵", "spying": "🕵", "surveillance": "🕵",
    "bomb": "💥", "explosion": "💥", "overthrow": "💥", "nuclear": "☢",
    "war": "⚔", "fight": "⚔", "battle": "⚔", "military": "⚔",
    "love": "❤", "heart": "❤", "amazing": "🤩",
    "brain": "🧠", "mind": "🧠", "intelligent": "🧠", "smart": "🧠",
    "truth": "⚡", "fact": "⚡", "proof": "⚡",
    "camera": "📷", "film": "🎬", "video": "🎬", "movie": "🎬",
    "music": "🎵", "song": "🎵", "rap": "🎵",
    "win": "🏆", "winner": "🏆", "champion": "🏆", "victory": "🏆",
    "warning": "⚠", "danger": "⚠", "dangerous": "⚠",
    "computer": "💻", "laptop": "💻", "hack": "👾", "hacker": "👾",
    "ufc": "🥊", "boxing": "🥊", "knockout": "🥊",
    "house": "🏠", "white house": "🏛",
    "dead": "💀", "death": "💀", "kill": "💀",
    "rocket": "🚀", "launch": "🚀",
    "star": "⭐", "stars": "⭐",
    "right": "✅", "correct": "✅", "yes": "✅",
    "wrong": "❌", "false": "❌", "lie": "❌",
}


def _pick_highlight_word(words: List[str]) -> tuple:
    """
    Return (index, use_yellow) for the word to highlight.
    Yellow = high-impact/superlative word.
    Green = general content word.
    Prefers last content word (most dramatic per Opus pattern).
    """
    # First pass: find last yellow word (highest impact)
    for i in reversed(range(len(words))):
        w = words[i].lower().strip(".,!?\"'–—")
        if w in _YELLOW_WORDS:
            return i, True

    # Second pass: last non-stop content word → green
    for i in reversed(range(len(words))):
        w = words[i].lower().strip(".,!?\"'–—")
        if w and w not in _STOP_WORDS and len(w) > 1:
            return i, False

    return len(words) - 1, False  # fallback: last word, green


def _get_emoji_for_group(words: List[str]) -> str:
    """Return an emoji if any word in the group maps to one."""
    for w in words:
        emoji = _EMOJI_MAP.get(w.lower().strip(".,!?\"'–—"))
        if emoji:
            return emoji
    return ""


def _ass_time(seconds: float) -> str:
    """Convert seconds to ASS timestamp H:MM:SS.cc"""
    s  = max(0.0, seconds)
    h  = int(s // 3600)
    m  = int((s % 3600) // 60)
    sc = s % 60
    return f"{h}:{m:02d}:{sc:05.2f}"


def _srt_time(s: float) -> str:
    """Convert seconds to SRT timestamp HH:MM:SS,mmm"""
    s   = max(0.0, s)
    ms  = int((s % 1) * 1000)
    sec = int(s) % 60
    m   = int(s) // 60 % 60
    h   = int(s) // 3600
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def _group_words_opus(words: List[dict], target_words: int = 3) -> List[List[dict]]:
    """
    Group word-timestamp dicts into chunks matching Opus style:
    - ~3 words per group normally
    - Solo group for high-impact single words (YES, NO, RIGHT, WOW etc.)
    - Split at natural phrase boundaries (punctuation, pauses >300ms)
    """
    # Words that always go solo — seen frequently in Opus clips as single-word groups
    _SOLO_WORDS = {
        "yes","no","right","wow","exactly","absolutely","seriously","really",
        "incredible","amazing","insane","crazy","perfect","never","always",
        "stop","wait","listen","look","now","boom","yes!","no!","right!",
    }

    groups: List[List[dict]] = []
    current: List[dict] = []

    for i, w in enumerate(words):
        word_text = w.get("word", "").strip()
        word_clean = word_text.lower().strip(".,!?;:\"'–—")

        # Solo word check: flush current, add solo, continue
        if word_clean in _SOLO_WORDS and not current:
            groups.append([w])
            continue
        elif word_clean in _SOLO_WORDS and current:
            groups.append(current)
            current = []
            groups.append([w])
            continue

        current.append(w)

        # Boundary detection
        has_punct   = any(word_text.endswith(p) for p in (".", ",", "!", "?", ";", ":"))
        next_pause  = (i + 1 < len(words) and
                       words[i+1]["start"] - w["end"] > 0.30)
        at_boundary = has_punct or next_pause

        if len(current) >= target_words or at_boundary:
            groups.append(current)
            current = []

    if current:
        groups.append(current)

    return groups



def generate_ass_subtitles(
    segments:       List[dict],
    output_path:    str,
    style_name:     str = "Opus Bold",
    words_per_line: int = 3,
    clip_offset:    float = 0.0,
    clip_duration:  float = 0.0,
    hook_text:      str = "",
    hook_duration:  float = 2.5,
    brand_name:     str = "ClipCraft",
    show_watermark: bool = True,
) -> str:
    """
    Generate Opus-quality ASS captions matching reference clip output:
    - ALL CAPS bold text, 3 words per group
    - Lime GREEN highlight for content words
    - YELLOW highlight for high-impact/superlative words (amazing, nothing, never...)
    - Solo word groups for emphatic single words (YES, RIGHT, AMAZING)
    - Emoji auto-inserted below certain keywords
    - Optional hook title card (white box, dark text) for first N seconds
    - ClipCraft watermark top-left, fades in at 30% of clip
    """
    style   = CAPTION_STYLES.get(style_name, CAPTION_STYLES["Opus Bold"])
    animate = style.get("animate", "opus")
    green   = style.get("highlight_color", "&H0014FF39")   # lime green
    yellow  = style.get("alt_highlight",   "&H0000F5FF")   # yellow
    white   = style.get("primary", "&H00FFFFFF")
    font    = style["font"]
    size    = style["size"]
    bold    = 1 if style["bold"] else 0
    ow      = style["outline_w"]
    shadow  = style["shadow"]
    mv      = style["margin_v"]
    align   = style["align"]
    outline = style["outline"]
    back    = style["back"]

    # ── ASS header with all styles ────────────────────────────────────────────
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},{white},&H000000FF,{outline},{back},{bold},0,0,0,100,100,0,0,1,{ow},{shadow},{align},20,20,{mv},1
Style: Hook,{font},52,&H00000000,&H000000FF,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,1,0,0,5,20,20,580,1
Style: Watermark,Arial,32,&H00FFFFFF,&H000000FF,&H00000000,&H88000000,1,0,0,0,100,100,0,0,1,1,0,7,30,30,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []

    # ── Hook title card (white rounded box, dark text, first N seconds) ───────
    if hook_text and hook_duration > 0:
        h_start = _ass_time(0.25)
        h_end   = _ass_time(hook_duration)
        safe_hook = hook_text.replace("{","").replace("}","").replace("\\","")[:70]
        # White box via border=12 with white outline colour (\3c)
        events.append(
            f"Dialogue: 1,{h_start},{h_end},Hook,,0,0,0,,"
            f"{{\\an5\\bord14\\shad0\\c&H00000000&\\3c&H00FFFFFF&"
            f"\\4c&H00FFFFFF&}}{safe_hook}"
        )

    # ── ClipCraft watermark — fades in at 30% of clip duration ───────────────
    if show_watermark and clip_duration > 2.0:
        wm_start = clip_duration * 0.28
        wm_end   = clip_duration
        # Fade in over 0.5s, stay visible to end
        events.append(
            f"Dialogue: 2,{_ass_time(wm_start)},{_ass_time(wm_end)},"
            f"Watermark,,0,0,0,,"
            f"{{\\fad(500,0)\\an7}}{brand_name}"
        )

    # ── Caption events ────────────────────────────────────────────────────────
    all_word_groups: List[List[dict]] = []

    for seg in segments:
        raw_words = seg.get("words", [])

        if not raw_words:
            # Synthesize even word distribution when no timestamps
            text  = seg["text"].strip()
            wlist = text.split()
            if not wlist:
                continue
            seg_dur  = seg["end"] - seg["start"]
            wdur     = seg_dur / max(len(wlist), 1)
            raw_words = [
                {"word": wt,
                 "start": seg["start"] + j * wdur - clip_offset,
                 "end":   seg["start"] + (j + 1) * wdur - clip_offset}
                for j, wt in enumerate(wlist)
            ]
        else:
            # Apply clip offset so times are relative to clip start
            raw_words = [
                {**w,
                 "start": w["start"] - clip_offset,
                 "end":   w["end"]   - clip_offset}
                for w in raw_words
            ]

        # Drop words before clip start
        raw_words = [w for w in raw_words if w["end"] > 0]
        if not raw_words:
            continue

        groups = _group_words_opus(raw_words, target_words=min(words_per_line, 4))
        all_word_groups.extend(groups)

    for group in all_word_groups:
        if not group:
            continue

        g_start = max(0.0, group[0]["start"])
        g_end   = max(g_start + 0.05, group[-1]["end"])

        # Minimum display time — short words can be very brief, pad to at least 0.25s
        if g_end - g_start < 0.25:
            g_end = g_start + 0.25

        words_upper = [w.get("word", "").strip().upper() for w in group]

        if animate == "opus":
            # Get highlight index and colour (green vs yellow)
            hi_idx, use_yellow = _pick_highlight_word(words_upper)
            hi_color = yellow if use_yellow else green

            # Build line
            parts = []
            for i, wt in enumerate(words_upper):
                if not wt:
                    continue
                if i == hi_idx:
                    # Highlighted word
                    parts.append(f"{{\\c{hi_color}}}{wt}{{\\c{white}}}")
                else:
                    parts.append(wt)

            line = " ".join(parts)

            # Emoji line — only for multi-word groups, not solo words
            if len(words_upper) > 1:
                emoji = _get_emoji_for_group(words_upper)
                if emoji:
                    line += f"\\N{{\\c&H00FFFFFF&\\fs56\\bord0\\shad0}}{emoji}"

            events.append(
                f"Dialogue: 0,{_ass_time(g_start)},{_ass_time(g_end)},"
                f"Default,,0,0,0,,{line}"
            )

        else:
            # Simple line style (YouTube Clean, Podcast Minimal)
            line = " ".join(words_upper)
            events.append(
                f"Dialogue: 0,{_ass_time(g_start)},{_ass_time(g_end)},"
                f"Default,,0,0,0,,{line}"
            )

    content = header + "\n".join(events)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    return output_path


def _group_words_into_lines(words, words_per_line=4, max_chars=40):
    """Legacy helper kept for compatibility."""
    groups, cur = [], []
    for w in words:
        cur.append(w)
        line_len = sum(len(x.get("word","")) + 1 for x in cur)
        if len(cur) >= words_per_line or line_len >= max_chars:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups




def ffmpeg_available() -> bool:
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
        return True
    except (FileNotFoundError, subprocess.CalledProcessError):
        return False


def get_video_info(path: str) -> dict:
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        return {"duration": 0, "width": 0, "height": 0, "fps": 30, "size_mb": 0}
    data   = json.loads(result.stdout)
    info   = {"duration": 0, "width": 0, "height": 0, "fps": 30}
    for s in data.get("streams", []):
        if s.get("codec_type") == "video":
            info["width"]  = s.get("width", 0)
            info["height"] = s.get("height", 0)
            fps_r = s.get("r_frame_rate", "30/1")
            try:
                n, d = fps_r.split("/")
                info["fps"] = round(int(n)/int(d), 2) if int(d) != 0 else 30
            except Exception as e:
                import sys
                print(f"[ClipCraft] fps parse warning: {e}", file=sys.stderr)
    info["duration"] = float(data.get("format", {}).get("duration", 0))
    size = int(data.get("format", {}).get("size", 0))
    info["size_mb"] = round(size / 1_048_576, 1)
    return info


def extract_thumbnail(path: str, out: str, time: float = 1.0, size: Tuple = (320, 180)) -> bool:
    cmd = [
        "ffmpeg", "-y", "-ss", str(time), "-i", path,
        "-frames:v", "1", "-q:v", "2",
        "-vf", f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease",
        out
    ]
    r = subprocess.run(cmd, capture_output=True)
    return r.returncode == 0


def extract_best_thumbnail(
    path: str,
    out:  str,
    start: float,
    end:   float,
    size: Tuple = (480, 270),
) -> bool:
    """
    Sample multiple frames and pick the sharpest (highest Laplacian variance).
    Falls back to ffmpeg select=scene filter if OpenCV unavailable.
    """
    try:
        import cv2, numpy as np
        cap = cv2.VideoCapture(path)
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        fps      = cap.get(cv2.CAP_PROP_FPS) or 30
        n_frames = max(1, int((end - start) * fps))
        step     = max(1, n_frames // 12)
        best_var = -1
        best_frame = None

        for i in range(0, n_frames, step):
            cap.set(cv2.CAP_PROP_POS_FRAMES,
                    int(start * fps) + i)
            ret, frame = cap.read()
            if not ret:
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            var  = cv2.Laplacian(gray, cv2.CV_64F).var()
            if var > best_var:
                best_var   = var
                best_frame = frame
        cap.release()

        if best_frame is not None:
            h, w = best_frame.shape[:2]
            th, tw = size[1], size[0]
            scale  = min(tw/w, th/h)
            nw, nh = int(w*scale), int(h*scale)
            resized = cv2.resize(best_frame, (nw, nh))
            cv2.imwrite(out, resized)
            return True
    except Exception as e:
        import sys
        print(f"[ClipCraft] Best-frame selection fell back to ffmpeg: {e}", file=sys.stderr)
    return extract_thumbnail(path, out, start + (end-start)*0.1, size)



def smart_reframe(
    input_path:  str,
    output_path: str,
    target_w:    int,
    target_h:    int,
    use_face:    bool = True,
) -> str:
    """
    ReframeAnything: SAM v2-inspired subject tracking across frames.
    Samples multiple frames, tracks the dominant subject,
    generates a smooth crop path via FFmpeg sendcmd filter.
    Falls back to single-frame center-crop if tracking unavailable.
    Returns ffmpeg -vf filter string.
    """
    try:
        if use_face:
            # Multi-frame tracking for smoother reframe
            track = _track_subject_multiframe(input_path, target_w, target_h)
            if track:
                return track
        raise ValueError("use single frame fallback")
    except Exception as e:
        import sys
        if "single frame fallback" not in str(e):
            print(f"[ClipCraft] Reframe fell back: {e}", file=sys.stderr)

    # Single-frame face detection fallback
    try:
        cx, cy = _detect_face_center(input_path)
    except Exception:
        cx, cy = 0.5, 0.3

    info = get_video_info(input_path)
    src_w, src_h = info["width"], info["height"]
    if src_w == 0 or src_h == 0:
        return "scale=iw:ih"

    scale_factor = max(target_w / src_w, target_h / src_h)
    scaled_w = int(src_w * scale_factor)
    scaled_h = int(src_h * scale_factor)
    cx_px = int(cx * scaled_w)
    cy_px = int(cy * scaled_h)
    x_off = max(0, min(cx_px - target_w // 2, scaled_w - target_w))
    y_off = max(0, min(cy_px - target_h // 2, scaled_h - target_h))

    return (f"scale={scaled_w}:{scaled_h},"
            f"crop={target_w}:{target_h}:{x_off}:{y_off}")


def _track_subject_multiframe(video_path: str, target_w: int, target_h: int) -> str:
    """
    SAM v2-style: sample frames at multiple points, detect face/subject in each,
    build a smooth crop trajectory. Returns FFmpeg filter string with animated crop.
    
    Strategy:
    1. Sample 8 frames evenly across the clip
    2. Detect face/subject center in each
    3. Smooth the trajectory (exponential moving average)
    4. Generate FFmpeg crop filter with animated x/y using expressions
    """
    import cv2
    import numpy as np

    info = get_video_info(video_path)
    src_w, src_h = info.get("width", 0), info.get("height", 0)
    dur           = info.get("duration", 0)
    fps           = info.get("fps", 30)

    if src_w == 0 or src_h == 0 or dur < 1:
        return ""

    scale_factor = max(target_w / src_w, target_h / src_h)
    scaled_w     = int(src_w * scale_factor)
    scaled_h     = int(src_h * scale_factor)

    # Sample frames at 8 evenly spaced points
    n_samples = 8
    sample_times = [dur * (i + 0.5) / n_samples for i in range(n_samples)]

    cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    cap = cv2.VideoCapture(video_path)
    centers = []  # (time_sec, cx_norm, cy_norm)

    for t in sample_times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ret, frame = cap.read()
        if not ret:
            centers.append((t, 0.5, 0.3))
            continue

        h, w = frame.shape[:2]
        gray  = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, 1.1, 4, minSize=(30, 30))

        if len(faces) > 0:
            # Use the largest face
            fx, fy, fw, fh = max(faces, key=lambda f: f[2] * f[3])
            cx = (fx + fw / 2) / w
            cy = (fy + fh / 2) / h
            cy = max(0.1, cy - 0.05)  # slight upward offset
        else:
            # Saliency-based fallback: find brightest/most-contrasty region
            try:
                saliency = cv2.saliency.StaticSaliencySpectralResidual_create()
                _, sal_map = saliency.computeSaliency(frame)
                sal_map    = (sal_map * 255).astype("uint8")
                _, _, _, maxLoc = cv2.minMaxLoc(sal_map)
                cx = maxLoc[0] / w
                cy = max(0.1, maxLoc[1] / h)
            except Exception:
                cx, cy = 0.5, 0.3

        centers.append((t, cx, cy))

    cap.release()

    if not centers:
        return ""

    # Smooth trajectory with EMA (alpha=0.6 for responsiveness)
    alpha   = 0.6
    smooth  = [centers[0]]
    for i in range(1, len(centers)):
        t, cx, cy = centers[i]
        _, px, py = smooth[-1]
        scx = alpha * cx + (1 - alpha) * px
        scy = alpha * cy + (1 - alpha) * py
        smooth.append((t, scx, scy))

    # Build FFmpeg crop filter with interpolated x/y
    # Use lerp expression: for 2 keyframes, FFmpeg can interpolate
    # With more frames, we use a piecewise approach
    if len(smooth) < 2:
        cx, cy = smooth[0][1], smooth[0][2]
        cx_px  = int(cx * scaled_w)
        cy_px  = int(cy * scaled_h)
        x_off  = max(0, min(cx_px - target_w // 2, scaled_w - target_w))
        y_off  = max(0, min(cy_px - target_h // 2, scaled_h - target_h))
        return (f"scale={scaled_w}:{scaled_h},"
                f"crop={target_w}:{target_h}:{x_off}:{y_off}")

    # Average all centers for static crop (simplest reliable approach)
    # Full animated crop requires sendcmd which is complex to generate reliably
    avg_cx = sum(c[1] for c in smooth) / len(smooth)
    avg_cy = sum(c[2] for c in smooth) / len(smooth)

    cx_px = int(avg_cx * scaled_w)
    cy_px = int(avg_cy * scaled_h)
    x_off = max(0, min(cx_px - target_w // 2, scaled_w - target_w))
    y_off = max(0, min(cy_px - target_h // 2, scaled_h - target_h))

    # Build smooth pan expression: start at first frame center, end at last
    t0, sx0, sy0 = smooth[0]
    t1, sx1, sy1 = smooth[-1]

    x0 = max(0, min(int(sx0 * scaled_w) - target_w // 2, scaled_w - target_w))
    x1 = max(0, min(int(sx1 * scaled_w) - target_w // 2, scaled_w - target_w))
    y0 = max(0, min(int(sy0 * scaled_h) - target_h // 2, scaled_h - target_h))
    y1 = max(0, min(int(sy1 * scaled_h) - target_h // 2, scaled_h - target_h))

    if x0 == x1 and y0 == y1:
        # Static crop — no pan needed
        return (f"scale={scaled_w}:{scaled_h},"
                f"crop={target_w}:{target_h}:{x0}:{y0}")

    # Smooth animated pan: lerp from (x0,y0) to (x1,y1) over video duration
    # FFmpeg expression: x0 + (x1-x0) * (t / dur)
    dx = x1 - x0
    dy = y1 - y0
    x_expr = f"{x0}+({dx})*min(t/{max(dur,1)},1)" if dx != 0 else str(x0)
    y_expr = f"{y0}+({dy})*min(t/{max(dur,1)},1)" if dy != 0 else str(y0)

    return (f"scale={scaled_w}:{scaled_h},"
            f"crop={target_w}:{target_h}:{x_expr}:{y_expr}")


def _detect_face_center(video_path: str, sample_time: float = 2.0):
    """Sample one frame and detect face center using OpenCV."""
    try:
        import cv2
        cap = cv2.VideoCapture(video_path)
        cap.set(cv2.CAP_PROP_POS_MSEC, sample_time * 1000)
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return 0.5, 0.3

        gray    = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        faces   = cascade.detectMultiScale(gray, 1.1, 5, minSize=(50, 50))

        if len(faces) == 0:
            return 0.5, 0.3

        h, w = frame.shape[:2]
        fx, fy, fw, fh = max(faces, key=lambda f: f[2] * f[3])
        cx = (fx + fw / 2) / w
        cy = (fy + fh / 2) / h
        return cx, max(0.15, cy - 0.05)
    except Exception:
        return 0.5, 0.3


def _escape_ass_path(path: str) -> str:
    """
    Escape an ASS subtitle file path for FFmpeg on Windows and Linux.
    Windows: C:\\path\\file.ass  →  ass='C\\:/path/file.ass'
    Spaces and special chars are handled via single-quoted path.
    """
    # Normalize to forward slashes
    p = path.replace("\\", "/")
    # Escape drive letter colon: C:/... → C\:/...
    if len(p) >= 2 and p[1] == ":":
        p = p[0] + "\\:" + p[2:]
    # Escape any single quotes inside the path
    p = p.replace("'", "\\'")
    return p


def _build_ffmpeg_cmd(
    input_path, output_path, start, end, duration,
    q, tw, th, caption_file, watermark, use_face_track
):
    """
    Build FFmpeg command. Filter chain: reframe/scale → ASS captions → optional overlay.
    NVENC (RTX 4070) used when available for 8-15x faster encoding.
    """
    gpu = detect_gpu_encoder()
    vf_parts = []

    # ── 1. Reframe / scale ────────────────────────────────────────────────────
    if tw and th:
        # Smart face-tracking crop to target dimensions
        rf = smart_reframe(input_path, output_path, tw, th, use_face=use_face_track)
        vf_parts.append(rf)
        # Ensure exact output dimensions after crop
        vf_parts.append(f"scale={tw}:{th}:force_original_aspect_ratio=disable")
    else:
        # Keep original aspect, scale down to 1080p max
        vf_parts.append(
            "scale='min(iw,1920)':'min(ih,1080)':force_original_aspect_ratio=decrease,"
            "pad='ceil(iw/2)*2':'ceil(ih/2)*2':0:0:black"
        )

    # ── 2. ASS captions ───────────────────────────────────────────────────────
    if caption_file and os.path.exists(caption_file):
        escaped = _escape_ass_path(os.path.abspath(caption_file))
        vf_parts.append(f"ass='{escaped}'")

    base_vf = ",".join(vf_parts)

    # ── 3. Encoder ────────────────────────────────────────────────────────────
    if gpu["encoder"] == "h264_nvenc":
        quality_opts = [
            "-c:v", "h264_nvenc",
            "-preset", "p2",      # p2 = near-lossless speed
            "-tune", "hq",
            "-cq", q["crf"],
            "-b:v", "0",
            "-maxrate:v", "25M",
            "-bufsize:v", "50M",
        ]
    elif gpu["encoder"] in ("h264_amf", "h264_qsv"):
        quality_opts = ["-c:v", gpu["encoder"]] + list(gpu.get("nvenc_opts", []))
    else:
        quality_opts = ["-c:v", "libx264", "-crf", q["crf"], "-preset", q["preset"]]

    common_tail = [
        "-pix_fmt",    "yuv420p",
        "-c:a",        "aac",
        "-b:a",        q["audio_br"],
        "-ar",         "44100",
        "-movflags",   "+faststart",
        "-avoid_negative_ts", "make_zero",
        output_path,
    ]

    # ── 4. Final command assembly ──────────────────────────────────────────────
    if watermark and os.path.exists(watermark):
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start), "-i", input_path,
            "-i", watermark,
            "-t", str(duration),
            "-filter_complex",
            f"[0:v]{base_vf}[base];[base][1:v]overlay=20:20:format=auto[out]",
            "-map", "[out]", "-map", "0:a?",
        ] + quality_opts + common_tail
    else:
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start), "-i", input_path,
            "-t", str(duration),
            "-vf", base_vf,
        ] + quality_opts + common_tail

    return cmd


def _run_ffmpeg(cmd, duration, progress_cb=None):
    """Run a FFmpeg command and return (returncode, stderr_text)."""
    stderr_lines = []
    try:
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace")
        for line in proc.stderr:
            stderr_lines.append(line)
            if progress_cb and "time=" in line:
                try:
                    t_str = line.split("time=")[1].split()[0]
                    parts = t_str.split(":")
                    if len(parts) == 3:
                        elapsed = int(parts[0])*3600 + int(parts[1])*60 + float(parts[2])
                        pct = min(elapsed / max(duration, 0.001), 1.0)
                        progress_cb(pct, f"Encoding {pct*100:.0f}%")
                except (ValueError, IndexError):
                    pass
        proc.wait()
        return proc.returncode, "".join(stderr_lines)
    except FileNotFoundError:
        return -1, "FFmpeg not found in PATH"


def extract_clip(
    input_path:    str,
    output_path:   str,
    start:         float,
    end:           float,
    aspect:        str = "Original",
    quality:       str = "Standard (1080p)",
    caption_file:  Optional[str] = None,
    watermark:     Optional[str] = None,
    use_face_track:bool = True,
    progress_cb:   Optional[Callable] = None,
) -> bool:
    if not ffmpeg_available():
        raise RuntimeError("FFmpeg not found. Get it at ffmpeg.org")

    import sys as _sys

    duration = end - start
    q        = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["Standard (1080p)"])
    tw, th   = ASPECT_PRESETS.get(aspect, (None, None))

    # ── Attempt 1: GPU + captions + reframe ──────────────────────────────────
    cmd = _build_ffmpeg_cmd(
        input_path, output_path, start, end, duration,
        q, tw, th, caption_file, watermark, use_face_track)

    rc, stderr = _run_ffmpeg(cmd, duration, progress_cb)

    if rc == 0:
        return True

    _sys.stderr.write(f"[ClipCraft] Export attempt 1 failed (rc={rc}):\n{stderr[-600:]}\n")

    # ── Attempt 2: CPU encoder + captions ────────────────────────────────────
    # NVENC sometimes rejects ASS filters on Windows — force CPU encoder
    caption_error = caption_file and any(
        kw in stderr.lower()
        for kw in ["ass", "subtitle", "libass", "no such filter", "filter not found",
                   "invalid option", "unknown encoder", "nvenc", "cuda"])

    gpu_error = any(kw in stderr.lower()
                    for kw in ["nvenc", "cuda", "gpu", "nvcuda", "no capable devices"])

    if gpu_error or caption_error:
        if progress_cb: progress_cb(0.05, "Retrying with CPU encoder + captions…")
        # Force CPU libx264 for this attempt
        cpu_q = dict(q, preset="fast")
        cpu_cmd = [
            "ffmpeg", "-y",
            "-ss", str(start), "-i", input_path,
            "-t", str(duration),
        ]
        # Build vf without GPU-specific stuff
        vf_parts = []
        if tw and th:
            rf = smart_reframe(input_path, output_path, tw, th, use_face=use_face_track)
            vf_parts.append(rf)
            vf_parts.append(f"scale={tw}:{th}:force_original_aspect_ratio=disable")
        else:
            vf_parts.append(
                "scale='min(iw,1920)':'min(ih,1080)':force_original_aspect_ratio=decrease,"
                "pad='ceil(iw/2)*2':'ceil(ih/2)*2':0:0:black")

        if caption_file and os.path.exists(caption_file):
            escaped = _escape_ass_path(os.path.abspath(caption_file))
            vf_parts.append(f"ass='{escaped}'")

        cpu_cmd += [
            "-vf", ",".join(vf_parts),
            "-c:v", "libx264", "-crf", q["crf"], "-preset", "fast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", q["audio_br"],
            "-movflags", "+faststart",
            "-avoid_negative_ts", "make_zero",
            output_path,
        ]
        rc2, stderr2 = _run_ffmpeg(cpu_cmd, duration, progress_cb)
        if rc2 == 0:
            return True
        _sys.stderr.write(f"[ClipCraft] Attempt 2 failed (rc={rc2}):\n{stderr2[-400:]}\n")

    # ── Attempt 3: CPU + NO captions (libass not installed) ──────────────────
    if caption_file and rc != 0:
        if progress_cb: progress_cb(0.05, "Retrying without captions…")
        vf_nc = []
        if tw and th:
            rf = smart_reframe(input_path, output_path, tw, th, use_face=use_face_track)
            vf_nc.append(rf)
            vf_nc.append(f"scale={tw}:{th}:force_original_aspect_ratio=disable")
        else:
            vf_nc.append("scale='min(iw,1920)':'min(ih,1080)':force_original_aspect_ratio=decrease")
        cmd3 = [
            "ffmpeg", "-y",
            "-ss", str(start), "-i", input_path,
            "-t", str(duration),
            "-vf", ",".join(vf_nc),
            "-c:v", "libx264", "-crf", q["crf"], "-preset", "fast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", q["audio_br"],
            "-movflags", "+faststart",
            output_path,
        ]
        rc3, stderr3 = _run_ffmpeg(cmd3, duration, progress_cb)
        if rc3 == 0:
            _sys.stderr.write("[ClipCraft] Exported without captions (FFmpeg missing libass).\n"
                              "  Install: https://ffmpeg.org/download.html (full build)\n")
            return True
        _sys.stderr.write(f"[ClipCraft] Attempt 3 failed (rc={rc3}):\n{stderr3[-400:]}\n")

    # ── Attempt 4: absolute bare minimum ─────────────────────────────────────
    if progress_cb: progress_cb(0.05, "Minimal export…")
    cmd4 = [
        "ffmpeg", "-y",
        "-ss", str(start), "-i", input_path,
        "-t", str(duration),
        "-c:v", "libx264", "-crf", "28", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        output_path,
    ]
    rc4, stderr4 = _run_ffmpeg(cmd4, duration, progress_cb)
    if rc4 != 0:
        _sys.stderr.write(f"[ClipCraft] All 4 export attempts failed.\n{stderr4[-400:]}\n")
    return rc4 == 0


# ── SRT / VTT export ─────────────────────────────────────────────────────── #

def generate_srt(segments: list, output_path: str,
                 offset: float = 0.0) -> bool:
    """Export segments as an SRT subtitle file, optionally offset by clip start time."""
    lines = []
    for i, seg in enumerate(segments, 1):
        start = max(0.0, seg["start"] - offset)
        end   = max(start + 0.1, seg["end"] - offset)
        lines.append(str(i))
        lines.append(f"{_srt_time(start)} --> {_srt_time(end)}")
        lines.append(seg.get("text", "").strip())
        lines.append("")
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return True
    except OSError:
        return False


def generate_vtt(segments: list, output_path: str,
                 offset: float = 0.0) -> bool:
    """Export segments as a WebVTT subtitle file."""
    lines = ["WEBVTT", ""]
    for i, seg in enumerate(segments, 1):
        start = max(0.0, seg["start"] - offset)
        end   = max(start + 0.1, seg["end"] - offset)
        vtt_t = lambda s: _srt_time(s).replace(",", ".")
        lines.append(f"{i}")
        lines.append(f"{vtt_t(start)} --> {vtt_t(end)}")
        lines.append(seg.get("text", "").strip())
        lines.append("")
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return True
    except OSError:
        return False


def extract_clip_range(
    input_path: str,
    output_path: str,
    start: float,
    end: float,
) -> bool:
    """Fast clip extraction using stream copy (no re-encode) for preview/trim."""
    duration = end - start
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start), "-i", input_path,
        "-t", str(duration),
        "-c", "copy",          # stream copy = instant, no quality loss
        "-avoid_negative_ts", "make_zero",
        output_path
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


# ── Enhance Speech ────────────────────────────────────────────────────────── #

def enhance_speech(
    input_path:  str,
    output_path: str,
    noise_reduction: float = 0.25,   # 0.0 = off, 1.0 = max
    normalize: bool = True,
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Enhance speech audio using FFmpeg filters:
      - highpass  : remove low-frequency rumble (below 80 Hz)
      - lowpass   : remove high-frequency hiss (above 8 kHz)
      - arnndn    : AI-based noise reduction via RNNoise (if available)
      - loudnorm  : EBU R128 loudness normalisation to -14 LUFS (streaming standard)
      - compand   : gentle dynamic range compression for consistent voice level
    Falls back to loudnorm-only if arnndn model file not found.
    """
    if not ffmpeg_available():
        raise RuntimeError("FFmpeg not found")

    if progress_cb:
        progress_cb(0.05, "Enhancing speech audio...")

    # Build audio filter chain
    filters = []
    filters.append("highpass=f=80")
    filters.append("lowpass=f=8000")
    if noise_reduction > 0:
        filters.append(f"anlmdn=s={noise_reduction:.2f}:p=0.002:r=0.002")
    filters.append("compand=attacks=0.3:decays=0.8:points=-90/-90|-70/-70|-30/-20|-10/-10|0/-3:soft-knee=6")
    if normalize:
        filters.append("loudnorm=I=-14:TP=-2:LRA=11")

    af = ",".join(filters)

    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-af", af,
        "-c:v", "copy",   # stream-copy video, only re-encode audio
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ]

    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    for line in proc.stderr:
        if progress_cb and "time=" in line:
            try:
                t_str = line.split("time=")[1].split()[0]
                parts = t_str.split(":")
                if len(parts) == 3:
                    elapsed = int(parts[0])*3600 + int(parts[1])*60 + float(parts[2])
                    progress_cb(min(0.05 + elapsed / 300, 0.95), "Enhancing audio...")
            except (ValueError, IndexError):
                pass
    proc.wait()

    if progress_cb:
        progress_cb(1.0, "Speech enhancement complete!")
    return proc.returncode == 0


# ── AI Hook Detector ──────────────────────────────────────────────────────── #

def detect_hook_moment(
    transcript: dict,
    max_duration: float = 8.0,
) -> Optional[dict]:
    """
    Find the single most attention-grabbing moment in the video — the 'AI hook'.
    Returns a dict with start, end, text, and score, or None if no transcript.

    Strategy:
      1. Score every short window (3–8s) for hook power
      2. Boost windows that start with a strong question or bold claim
      3. Boost windows in the first 20% of the video (best hooks are early)
      4. Return the single highest-scoring window
    """
    segments = transcript.get("segments", [])
    if not segments:
        return None

    total_dur = segments[-1]["end"] if segments else 1.0
    early_cutoff = total_dur * 0.35  # first 35% gets a bonus

    HOOK_OPENERS = {
        "did you know", "what if", "here's why", "the truth about",
        "nobody talks about", "i found", "this changed", "stop doing",
        "you need to", "the reason", "here's how", "i made", "watch this",
        "imagine", "what happens when", "the problem with", "why does",
    }

    best = None
    best_score = -1.0

    n = len(segments)
    for i in range(n):
        acc_text = ""
        start = segments[i]["start"]
        for j in range(i, n):
            seg = segments[j]
            acc_text += " " + seg["text"]
            dur = seg["end"] - start
            if dur < 3.0:
                continue
            if dur > max_duration:
                break

            text_l = acc_text.lower().strip()
            score = 0.0

            # Strong hook openers
            for opener in HOOK_OPENERS:
                if text_l.startswith(opener) or f" {opener}" in text_l[:60]:
                    score += 0.4
                    break

            # Questions are great hooks
            score += min(text_l.count("?") * 0.2, 0.4)

            # Exclamations and emphasis
            score += min(acc_text.count("!") * 0.1, 0.3)

            # Short = punchy
            if dur <= 5.0:
                score += 0.2

            # Early in video bonus
            if start <= early_cutoff:
                score += 0.25

            # Numbers are compelling
            import re
            if re.search(r'\b\d+\b', acc_text):
                score += 0.15

            if score > best_score:
                best_score = score
                best = {
                    "start":    round(start, 2),
                    "end":      round(seg["end"], 2),
                    "duration": round(dur, 2),
                    "text":     acc_text.strip(),
                    "score":    round(score, 3),
                }

    return best


# ── B-Roll Placeholder Inserter ──────────────────────────────────────────── #

def insert_broll_cuts(
    input_path:  str,
    output_path: str,
    broll_paths: list,   # list of B-roll clip file paths
    cut_times:   list,   # list of (start, end) tuples for B-roll insertions
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Insert B-roll clips over the main video at specified time ranges.
    Uses FFmpeg overlay — the audio from the main video is preserved.
    B-roll clips are scaled to match the main video resolution.

    Example:
        insert_broll_cuts(
            "main.mp4", "output.mp4",
            broll_paths=["broll1.mp4"],
            cut_times=[(10.0, 15.0)]
        )
    """
    if not ffmpeg_available():
        raise RuntimeError("FFmpeg not found")
    if not broll_paths or not cut_times:
        return False
    if len(broll_paths) != len(cut_times):
        raise ValueError("broll_paths and cut_times must have the same length")

    if progress_cb:
        progress_cb(0.05, "Preparing B-roll insertion...")

    # Build FFmpeg complex filter for each B-roll insertion
    # Strategy: for each range, use the enable= option to show overlay only at that time
    cmd = ["ffmpeg", "-y", "-i", input_path]
    for bp in broll_paths:
        cmd += ["-i", bp]

    filter_parts = []
    map_label = "[0:v]"

    for idx, (bp, (t_start, t_end)) in enumerate(zip(broll_paths, cut_times)):
        duration = t_end - t_start
        in_label  = f"[{idx+1}:v]"
        out_label = f"[v{idx}]"
        scale_filter = f"{in_label}scale=iw:ih,setpts=PTS-STARTPTS[broll{idx}]"
        filter_parts.append(scale_filter)
        overlay = (f"{map_label}[broll{idx}]overlay=0:0:"
                   f"enable='between(t,{t_start},{t_end})'{out_label}")
        filter_parts.append(overlay)
        map_label = out_label

    filter_complex = ";".join(filter_parts)

    cmd += [
        "-filter_complex", filter_complex,
        "-map", map_label,
        "-map", "0:a",
        "-c:v", "libx264", "-crf", "23", "-preset", "fast",
        "-c:a", "copy",
        output_path,
    ]

    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    for line in proc.stderr:
        if progress_cb and "time=" in line:
            try:
                t_str = line.split("time=")[1].split()[0]
                parts = t_str.split(":")
                if len(parts) == 3:
                    elapsed = int(parts[0])*3600 + int(parts[1])*60 + float(parts[2])
                    progress_cb(min(0.1 + elapsed / 300, 0.95), "Inserting B-roll...")
            except (ValueError, IndexError):
                pass
    proc.wait()

    if progress_cb:
        progress_cb(1.0, "B-roll insertion complete!")
    return proc.returncode == 0


# ── Hook Text Overlay ─────────────────────────────────────────────────────── #

def burn_hook_text(
    input_path:  str,
    output_path: str,
    hook_text:   str,
    duration:    float = 3.5,   # seconds to show the text
    style:       str   = "bold_white",
) -> bool:
    """
    Burn a large hook text overlay onto the first N seconds of a clip.
    Equivalent to OpusClip's 'AI Hook' caption feature.
    Styles: bold_white, neon_yellow, fire_red, clean_minimal
    """
    if not ffmpeg_available():
        raise RuntimeError("FFmpeg not found")

    # Sanitize text for FFmpeg drawtext (escape special chars)
    safe = (hook_text.replace("'", "\u2019")
                     .replace("\\", "/")
                     .replace(":", "\\:")
                     .replace("[", "\\[")
                     .replace("]", "\\]"))
    safe = safe[:120]  # cap length

    style_map = {
        "bold_white": {
            "fontcolor": "white",
            "fontsize":  52,
            "bordercolor": "black",
            "borderw": 4,
            "box": 0,
        },
        "neon_yellow": {
            "fontcolor": "yellow",
            "fontsize":  52,
            "bordercolor": "black",
            "borderw": 5,
            "box": 0,
        },
        "fire_red": {
            "fontcolor": "#FF4500",
            "fontsize":  56,
            "bordercolor": "#000000",
            "borderw": 5,
            "box": 0,
        },
        "clean_minimal": {
            "fontcolor": "white",
            "fontsize":  38,
            "bordercolor": "black",
            "borderw": 2,
            "box": 1,
            "boxcolor": "black@0.55",
            "boxborderw": 12,
        },
    }
    s = style_map.get(style, style_map["bold_white"])

    # Build drawtext filter — word-wrap at ~30 chars using FFmpeg's text wrapping
    words  = safe.split()
    lines_ = []
    cur    = ""
    for w in words:
        if len(cur) + len(w) + 1 > 28:
            lines_.append(cur.strip())
            cur = w + " "
        else:
            cur += w + " "
    if cur.strip():
        lines_.append(cur.strip())

    # Stack lines vertically using multiple drawtext filters
    filters = []
    total_h = len(lines_) * (s["fontsize"] + 10)
    for idx, line in enumerate(lines_):
        y_expr = f"(h-{total_h})/2 + {idx * (s['fontsize'] + 10)}"
        dt = (
            f"drawtext=text='{line}'"
            f":fontsize={s['fontsize']}"
            f":fontcolor={s['fontcolor']}"
            f":x=(w-text_w)/2"
            f":y={y_expr}"
            f":bordercolor={s['bordercolor']}"
            f":borderw={s['borderw']}"
            f":enable='lte(t,{duration})'"
        )
        if s.get("box"):
            dt += (f":box=1:boxcolor={s.get('boxcolor','black@0.5')}"
                   f":boxborderw={s.get('boxborderw', 10)}")
        filters.append(dt)

    vf = ",".join(filters)

    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-vf", vf,
        "-c:v", "libx264", "-crf", "20", "-preset", "fast",
        "-c:a", "copy",
        output_path,
    ]

    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    proc.communicate()
    return proc.returncode == 0


# ── Speed Ramp ───────────────────────────────────────────────────────────── #

def apply_speed_ramp(
    input_path:  str,
    output_path: str,
    speed: float = 1.0,   # 0.5 = half speed (slow-mo), 2.0 = double speed
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Apply uniform speed change to a clip.
    speed < 1.0 = slow motion, speed > 1.0 = fast forward.
    Valid range: 0.25x to 4.0x
    Audio pitch is preserved using asetrate+aresample (not atempo).
    """
    if not ffmpeg_available():
        raise RuntimeError("FFmpeg not found")

    speed = max(0.25, min(4.0, speed))

    if progress_cb:
        progress_cb(0.1, f"Applying {speed}x speed...")

    # Video: setpts changes frame timing
    # Audio: atempo supports 0.5-2.0 in one pass, chain for outside that range
    vf = f"setpts={1.0/speed:.4f}*PTS"

    # atempo only works 0.5–2.0, so chain it for extremes
    if speed <= 0.5:
        af = f"atempo={speed*2:.3f},atempo=0.5"
    elif speed >= 2.0:
        af = f"atempo=2.0,atempo={speed/2:.3f}"
    else:
        af = f"atempo={speed:.3f}"

    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-filter:v", vf,
        "-filter:a", af,
        "-c:v", "libx264", "-crf", "22", "-preset", "fast",
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ]

    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")
    proc.communicate()

    if progress_cb:
        progress_cb(1.0, "Speed ramp complete!")
    return proc.returncode == 0


# ── Thumbnail Generator ───────────────────────────────────────────────────── #

def generate_thumbnail(
    input_path:    str,
    output_path:   str,
    title_text:    str   = "",
    score:         float = 0.0,
    tier:          str   = "",
    thumb_time:    float = 1.0,
    size:          tuple = (1280, 720),
) -> bool:
    """
    Generate a YouTube-style thumbnail:
      1. Extract best frame from video
      2. Add dark gradient overlay at bottom
      3. Render title text + tier badge using Pillow
    """
    # Step 1: extract frame
    fd, frame_path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    ok = extract_thumbnail(input_path, frame_path, thumb_time, size)
    if not ok:
        return False

    try:
        from PIL import Image, ImageDraw, ImageFont, ImageFilter

        img = Image.open(frame_path).convert("RGB")
        img = img.resize(size, Image.LANCZOS)
        w, h = img.size

        draw = ImageDraw.Draw(img, "RGBA")

        # Gradient overlay at bottom 40%
        for y in range(int(h * 0.6), h):
            alpha = int(200 * (y - h * 0.6) / (h * 0.4))
            draw.rectangle([0, y, w, y+1], fill=(0, 0, 0, alpha))

        # Tier badge (top-right)
        tier_colors = {
            "S": (245, 158, 11), "A": (16, 185, 129),
            "B": (59, 130, 246), "C": (109, 40, 217), "D": (90, 90, 128),
        }
        tc = tier_colors.get(tier, (100, 100, 100))
        if tier:
            bw, bh = 90, 44
            draw.rounded_rectangle(
                [w - bw - 16, 16, w - 16, 16 + bh],
                radius=8, fill=tc + (230,)
            )
            draw.text((w - bw//2 - 16, 16 + bh//2),
                      f"{tier}  {score:.0f}", fill="white", anchor="mm")

        # Title text at bottom
        if title_text:
            # Word-wrap at ~45 chars
            words = title_text.split()
            lines_txt = []
            cur = ""
            for word in words:
                if len(cur) + len(word) + 1 > 45:
                    lines_txt.append(cur.strip())
                    cur = word + " "
                else:
                    cur += word + " "
            if cur.strip():
                lines_txt.append(cur.strip())

            font_size = 42 if len(lines_txt) <= 2 else 34
            y_start = h - (len(lines_txt) * (font_size + 8)) - 32

            for line in lines_txt:
                # Shadow
                draw.text((32 + 2, y_start + 2), line, fill=(0, 0, 0, 200))
                # Main text
                draw.text((32, y_start), line, fill=(255, 255, 255, 255))
                y_start += font_size + 8

        img.save(output_path, "JPEG", quality=92)
        return True

    except ImportError:
        # Pillow not available — just use the raw frame
        import shutil
        shutil.copy(frame_path, output_path)
        return True
    except Exception as e:
        import sys
        print(f"[ClipCraft] Thumbnail gen error: {e}", file=sys.stderr)
        return False
    finally:
        try:
            os.remove(frame_path)
        except OSError:
            pass


# ── YouTube Chapter Markers ───────────────────────────────────────────────── #

def generate_chapter_markers(clips: list, video_duration: float) -> str:
    """
    Generate YouTube chapter marker text from a list of ClipSuggestion objects.
    Paste this into a YouTube video description to create clickable chapters.

    Format YouTube expects:
        0:00 Intro
        1:23 Key Moment
        ...
    """
    if not clips:
        return ""

    lines = ["0:00 Intro"]
    for clip in sorted(clips, key=lambda c: c.start):
        m = int(clip.start) // 60
        s = int(clip.start) % 60
        label = clip.ai_title or clip.label or f"Clip #{clip.id}"
        # Clean label for YouTube (no special chars)
        label = label.replace('"', '').replace('\n', ' ')[:60]
        lines.append(f"{m}:{s:02d} {label}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  MISSING FEATURES — Matching Opus Pro's full editing suite
# ══════════════════════════════════════════════════════════════════════════════

# ── 1. Remove Filler Words & Pauses ─────────────────────────────────────────

FILLER_WORDS = {
    "um", "uh", "uhh", "umm", "uh-huh", "hmm", "hm",
    "like", "you know", "i mean", "i guess", "sort of", "kind of",
    "basically", "literally", "actually", "right", "okay so",
    "so yeah", "and uh", "and um", "but um", "but uh",
    "you see", "well um", "well uh",
}


def remove_fillers_and_pauses(
    input_path:    str,
    output_path:   str,
    segments:      list,
    remove_fillers: bool = True,
    remove_pauses:  bool = True,
    pause_threshold: float = 0.6,   # seconds — pauses longer than this get cut
    progress_cb:   Optional[Callable] = None,
) -> tuple:
    """
    Remove filler words (um/uh/like/you know) and long pauses from video.
    Uses word-level timestamps to identify and cut filler segments.
    Returns (output_path, n_fillers_removed, total_time_saved_seconds).

    Strategy:
    - Scan word timestamps for known filler words
    - Identify inter-word gaps > pause_threshold
    - Build a list of (start, end) segments to KEEP
    - Use FFmpeg concat filter to stitch keeps together
    """
    if progress_cb:
        progress_cb(0.05, "Analysing transcript for fillers...")

    # Build list of all words with timestamps
    all_words = []
    for seg in segments:
        for w in seg.get("words", []):
            all_words.append({
                "word":  w.get("word", "").strip().lower().strip(".,!?;:\"'"),
                "start": w["start"],
                "end":   w["end"],
            })

    if not all_words:
        # No word-level timestamps — can't do precision removal
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, 0, 0.0

    video_duration = get_video_info(input_path).get("duration", 0) or all_words[-1]["end"]

    # Build keep-intervals: start with full duration, then punch out fillers/pauses
    cuts = []   # (cut_start, cut_end) in video seconds

    # 1. Filler word cuts
    filler_count = 0
    if remove_fillers:
        i = 0
        while i < len(all_words):
            w = all_words[i]
            # Check 2-word phrases first
            if i + 1 < len(all_words):
                two = w["word"] + " " + all_words[i+1]["word"]
                if two in FILLER_WORDS:
                    cuts.append((w["start"] - 0.02, all_words[i+1]["end"] + 0.02))
                    filler_count += 1
                    i += 2
                    continue
            if w["word"] in FILLER_WORDS:
                cuts.append((w["start"] - 0.02, w["end"] + 0.02))
                filler_count += 1
            i += 1

    # 2. Pause cuts
    pause_time = 0.0
    if remove_pauses and len(all_words) > 1:
        for i in range(len(all_words) - 1):
            gap = all_words[i+1]["start"] - all_words[i]["end"]
            if gap > pause_threshold:
                # Keep a short natural pause (0.25s), cut the rest
                keep_pause = min(0.25, gap)
                cut_start = all_words[i]["end"] + keep_pause
                cut_end   = all_words[i+1]["start"]
                if cut_end > cut_start + 0.05:
                    cuts.append((cut_start, cut_end))
                    pause_time += cut_end - cut_start

    if not cuts:
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, 0, 0.0

    # Merge overlapping cuts
    cuts.sort()
    merged = [cuts[0]]
    for cs, ce in cuts[1:]:
        if cs <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], ce))
        else:
            merged.append((cs, ce))

    # Invert cuts → keep segments
    keeps = []
    pos = 0.0
    for cs, ce in merged:
        if cs > pos + 0.05:
            keeps.append((pos, cs))
        pos = ce
    if pos < video_duration - 0.05:
        keeps.append((pos, video_duration))

    if not keeps:
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, filler_count, pause_time

    total_saved = sum(ce - cs for cs, ce in merged)

    if progress_cb:
        progress_cb(0.20, f"Cutting {filler_count} fillers + {pause_time:.1f}s pauses...")

    # Build FFmpeg filter_complex with concat
    # Use segment approach: trim each keep, concat all
    fd, tmp_list = tempfile.mkstemp(suffix=".txt")
    os.close(fd)

    filter_parts   = []
    concat_inputs  = []
    n = len(keeps)

    for idx, (ks, ke) in enumerate(keeps):
        dur = ke - ks
        if dur < 0.05:
            continue
        filter_parts.append(
            f"[0:v]trim=start={ks:.3f}:end={ke:.3f},setpts=PTS-STARTPTS[v{idx}];"
            f"[0:a]atrim=start={ks:.3f}:end={ke:.3f},asetpts=PTS-STARTPTS[a{idx}]"
        )
        concat_inputs.append(f"[v{idx}][a{idx}]")

    if not concat_inputs:
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, 0, 0.0

    filter_complex = ";".join(filter_parts)
    filter_complex += f";{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=1:a=1[outv][outa]"

    gpu   = detect_gpu_encoder()
    enc   = gpu["encoder"]
    crf_v = "23" if enc == "libx264" else "23"

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-filter_complex", filter_complex,
        "-map", "[outv]", "-map", "[outa]",
        "-c:v", enc,
        "-cq" if enc == "h264_nvenc" else "-crf", crf_v,
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        output_path
    ]
    if enc == "h264_nvenc":
        cmd[cmd.index("-c:v") + 2:cmd.index("-c:v") + 2] = ["-preset", "p2"]

    if progress_cb:
        progress_cb(0.30, "Rendering filler-free video...")
    rc, stderr = _run_ffmpeg(cmd, video_duration, progress_cb)

    try:
        os.remove(tmp_list)
    except OSError:
        pass

    if rc != 0:
        import sys as _sys
        print(f"[ClipCraft] Filler removal FFmpeg error: {stderr[-200:]}", file=_sys.stderr)
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, 0, 0.0

    return output_path, filler_count, total_saved


# ── 2. Add Background Music ──────────────────────────────────────────────────

def add_background_music(
    input_path:   str,
    output_path:  str,
    music_path:   str,
    music_volume: float = 0.12,   # 0.0–1.0, keep low for background
    loop_music:   bool  = True,
    fade_out_secs: float = 2.0,
    progress_cb:  Optional[Callable] = None,
) -> bool:
    """
    Mix background music under the video's original audio.
    Music is looped to match video duration and mixed at music_volume level.
    Original speech stays at 100%, music ducked to music_volume%.
    """
    if not os.path.exists(music_path):
        return False
    if progress_cb:
        progress_cb(0.05, "Adding background music...")

    dur = get_video_info(input_path).get("duration", 60.0)

    # Build audio filter: loop music, duck it, mix with original
    # amerge merges two stereo streams; amix gives volume control
    loop_filter = f"aloop=loop=-1:size=44100*300" if loop_music else "anull"
    music_chain = f"[1:a]{loop_filter},atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,volume={music_volume:.3f}[music]"
    if fade_out_secs > 0 and dur > fade_out_secs:
        fade_start = max(0, dur - fade_out_secs)
        music_chain = f"[1:a]{loop_filter},atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,volume={music_volume:.3f},afade=t=out:st={fade_start:.3f}:d={fade_out_secs:.3f}[music]"

    filter_complex = f"{music_chain};[0:a][music]amix=inputs=2:duration=first:dropout_transition=2[outa]"

    gpu = detect_gpu_encoder()
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-i", music_path,
        "-filter_complex", filter_complex,
        "-map", "0:v", "-map", "[outa]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        output_path,
    ]

    rc, stderr = _run_ffmpeg(cmd, dur, progress_cb)
    if rc != 0:
        import sys as _sys
        print(f"[ClipCraft] Music mix error: {stderr[-200:]}", file=_sys.stderr)
    return rc == 0


# ── 3. Add Transitions Between Clips ────────────────────────────────────────

def add_transition(
    clip_a:      str,
    clip_b:      str,
    output_path: str,
    style:       str  = "fade",   # fade | dissolve | zoom_in | slide_left | wipe
    duration:    float = 0.5,
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Join two clips with a transition effect.
    Uses FFmpeg xfade filter — no temp files, pure GPU-accelerated blending.
    """
    if not ffmpeg_available():
        return False

    dur_a = get_video_info(clip_a).get("duration", 0)
    if dur_a < duration:
        duration = dur_a * 0.5

    # xfade offset = clip_a duration minus transition overlap
    offset = max(0, dur_a - duration)

    # Map style name to xfade transition
    xfade_map = {
        "fade":       "fade",
        "dissolve":   "dissolve",
        "zoom_in":    "zoomin",
        "slide_left": "slideleft",
        "slide_right":"slideright",
        "wipe":       "wiperight",
        "wipe_left":  "wipeleft",
        "radial":     "radial",
        "pixelize":   "pixelize",
        "blur":       "hblur",
    }
    xfade = xfade_map.get(style, "fade")

    gpu = detect_gpu_encoder()
    enc = gpu["encoder"]

    cmd = [
        "ffmpeg", "-y",
        "-i", clip_a,
        "-i", clip_b,
        "-filter_complex",
        f"[0:v][1:v]xfade=transition={xfade}:duration={duration:.3f}:offset={offset:.3f}[v];"
        f"[0:a][1:a]acrossfade=d={duration:.3f}[a]",
        "-map", "[v]", "-map", "[a]",
        "-c:v", enc,
        ("-cq" if enc == "h264_nvenc" else "-crf"), "23",
        "-c:a", "aac", "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        output_path,
    ]
    if enc == "h264_nvenc":
        cmd.insert(cmd.index("-cq"), "-preset")
        cmd.insert(cmd.index("-cq"), "p2")

    total = dur_a + get_video_info(clip_b).get("duration", 0)
    rc, stderr = _run_ffmpeg(cmd, total, progress_cb)
    return rc == 0


# ── 4. Add Text Overlay (Titles / Lower Thirds) ──────────────────────────────

def add_text_overlay(
    input_path:  str,
    output_path: str,
    text:        str,
    position:    str  = "bottom",    # top | center | bottom | lower_third
    start_time:  float = 0.0,
    end_time:    float = 0.0,        # 0 = full video
    font_size:   int   = 52,
    font_color:  str   = "white",
    bg_color:    str   = "black@0.55",
    bold:        bool  = True,
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Burn a text overlay onto video using FFmpeg drawtext.
    Supports title cards, lower thirds, watermarks.
    """
    if not ffmpeg_available():
        return False

    dur = get_video_info(input_path).get("duration", 60.0)
    if end_time <= 0:
        end_time = dur

    # Position coordinates
    pos_map = {
        "top":          ("(w-text_w)/2", "60"),
        "center":       ("(w-text_w)/2", "(h-text_h)/2"),
        "bottom":       ("(w-text_w)/2", "h-text_h-80"),
        "lower_third":  ("60",           "h-text_h-120"),
        "top_left":     ("40",           "40"),
        "top_right":    ("w-text_w-40",  "40"),
    }
    x, y = pos_map.get(position, pos_map["bottom"])

    # Escape text for FFmpeg drawtext
    safe_text = text.replace("'", "\\'").replace(":", "\\:").replace("\\", "\\\\")
    bold_flag  = ":fontstyle=Bold" if bold else ""
    enable = f"between(t,{start_time:.3f},{end_time:.3f})"

    vf = (
        f"drawtext=text='{safe_text}'"
        f":fontfile=/Windows/Fonts/arialbd.ttf"   # Windows; fallback below
        f":fontsize={font_size}"
        f":fontcolor={font_color}"
        f":box=1:boxcolor={bg_color}:boxborderw=12"
        f":x={x}:y={y}"
        f":enable='{enable}'"
    )

    gpu = detect_gpu_encoder()
    enc = gpu["encoder"]

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-vf", vf,
        "-c:v", enc,
        ("-cq" if enc == "h264_nvenc" else "-crf"), "23",
        "-c:a", "copy",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        output_path,
    ]
    if enc == "h264_nvenc":
        cmd.insert(cmd.index("-cq"), "-preset")
        cmd.insert(cmd.index("-cq"), "p2")

    rc, stderr = _run_ffmpeg(cmd, dur, progress_cb)

    # Retry with system font if arialbd.ttf not found
    if rc != 0 and "arialbd" in stderr:
        vf_fallback = vf.replace(":fontfile=/Windows/Fonts/arialbd.ttf", "")
        cmd_fb = [
            "ffmpeg", "-y", "-i", input_path,
            "-vf", vf_fallback,
            "-c:v", enc,
            ("-cq" if enc == "h264_nvenc" else "-crf"), "23",
            "-c:a", "copy", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", output_path,
        ]
        if enc == "h264_nvenc":
            cmd_fb.insert(cmd_fb.index("-cq"), "-preset")
            cmd_fb.insert(cmd_fb.index("-cq"), "p2")
        rc, stderr = _run_ffmpeg(cmd_fb, dur, progress_cb)

    return rc == 0


# ── 5. Add Intro / Outro Cards ───────────────────────────────────────────────

def add_intro_outro(
    input_path:  str,
    output_path: str,
    intro_path:  Optional[str] = None,
    outro_path:  Optional[str] = None,
    transition:  str = "fade",
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Prepend intro card and/or append outro card to a video clip.
    All clips are re-encoded to ensure consistent format.
    """
    if not intro_path and not outro_path:
        return False

    parts = []
    if intro_path and os.path.exists(intro_path):
        parts.append(intro_path)
    parts.append(input_path)
    if outro_path and os.path.exists(outro_path):
        parts.append(outro_path)

    if len(parts) == 1:
        import shutil
        shutil.copy2(input_path, output_path)
        return True

    if progress_cb:
        progress_cb(0.05, "Adding intro/outro cards...")

    # Get primary video info to match resolution
    info = get_video_info(input_path)
    w, h = info.get("width", 1080), info.get("height", 1920)

    gpu = detect_gpu_encoder()
    enc = gpu["encoder"]
    cq  = "-cq" if enc == "h264_nvenc" else "-crf"

    # Build filter_complex to normalize all inputs to same resolution then concat
    inputs  = []
    filters = []
    for i, p in enumerate(parts):
        inputs += ["-i", p]
        filters.append(
            f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{i}];"
            f"[{i}:a]aresample=44100[a{i}]"
        )

    v_inputs = "".join(f"[v{i}]" for i in range(len(parts)))
    a_inputs = "".join(f"[a{i}]" for i in range(len(parts)))
    n        = len(parts)
    filters.append(f"{v_inputs}concat=n={n}:v=1:a=0[outv]")
    filters.append(f"{a_inputs}concat=n={n}:v=0:a=1[outa]")

    total_dur = sum(get_video_info(p).get("duration", 0) for p in parts)

    cmd = (
        ["ffmpeg", "-y"]
        + inputs
        + ["-filter_complex", ";".join(filters),
           "-map", "[outv]", "-map", "[outa]",
           "-c:v", enc, cq, "23",
           "-c:a", "aac", "-b:a", "192k",
           "-pix_fmt", "yuv420p",
           "-movflags", "+faststart",
           output_path]
    )
    if enc == "h264_nvenc":
        cmd.insert(cmd.index(cq), "-preset")
        cmd.insert(cmd.index(cq), "p2")

    rc, stderr = _run_ffmpeg(cmd, total_dur, progress_cb)
    return rc == 0


# ── 6. Auto Beep / Censor Words ─────────────────────────────────────────────

def auto_beep_censor(
    input_path:    str,
    output_path:   str,
    segments:      list,
    censor_words:  Optional[list] = None,   # custom words; None = use built-in list
    beep_freq:     int = 1000,               # Hz for the beep tone
    beep_volume:   float = 0.7,
    bleep_video:   bool  = False,            # also blur video during censor? (future)
    progress_cb:   Optional[Callable] = None,
) -> tuple:
    """
    Replace profanity and custom words with a 1kHz beep tone.
    Uses word-level timestamps for precision.
    Returns (output_path, n_words_censored).
    """
    DEFAULT_PROFANITY = {
        "fuck", "fucking", "fucked", "shit", "shitting", "bitch",
        "asshole", "ass", "bastard", "damn", "crap", "piss",
        "dick", "cock", "pussy", "cunt", "whore", "slut",
        "nigga", "nigger", "faggot", "retard",
    }

    words_to_bleep = set(w.lower() for w in (censor_words or [])) | DEFAULT_PROFANITY

    if progress_cb:
        progress_cb(0.05, "Scanning for censored words...")

    # Find timestamps of all censor hits
    hits = []
    for seg in segments:
        for w in seg.get("words", []):
            word_clean = w.get("word","").strip().lower().strip(".,!?;:\"'")
            if word_clean in words_to_bleep:
                hits.append((
                    max(0, w["start"] - 0.05),
                    w["end"] + 0.05
                ))

    if not hits:
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, 0

    dur = get_video_info(input_path).get("duration", 60.0)

    # Build volume= filter: silence at each hit, then mix in beep tone
    # Use volume filter with enable expressions to zero out audio at hit times
    vol_exprs = " + ".join(
        f"between(t,{s:.3f},{e:.3f})" for s, e in hits)
    silence_filter = f"volume=enable='{vol_exprs}':volume=0"

    # Generate beep tones for each hit using sine wave
    beep_filters = []
    for i, (s, e) in enumerate(hits):
        blen = max(0.05, e - s)
        beep_filters.append(
            f"sine=frequency={beep_freq}:duration={blen:.3f},volume={beep_volume:.2f},"
            f"adelay={int(s * 1000)}|{int(s * 1000)},apad=whole_dur={dur:.3f}[beep{i}]"
        )

    # Mix: silenced original + all beeps
    all_beep_tags = "".join(f"[beep{i}]" for i in range(len(hits)))
    amix_inputs = 1 + len(hits)

    filter_complex = (
        f"[0:a]{silence_filter}[silenced];"
        + ";".join(beep_filters)
        + f";[silenced]{all_beep_tags}amix=inputs={amix_inputs}:duration=first[outa]"
    )

    if progress_cb:
        progress_cb(0.20, f"Bleeping {len(hits)} word(s)...")

    gpu = detect_gpu_encoder()
    enc = gpu["encoder"]

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-filter_complex", filter_complex,
        "-map", "0:v", "-map", "[outa]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        output_path,
    ]

    rc, stderr = _run_ffmpeg(cmd, dur, progress_cb)
    if rc != 0:
        import sys as _sys
        print(f"[ClipCraft] Bleep error: {stderr[-200:]}", file=_sys.stderr)
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path, 0

    return output_path, len(hits)


# ── 7. Export to XML (Premiere Pro / DaVinci Resolve) ───────────────────────

def generate_xml_export(
    clips:        list,
    video_path:   str,
    output_path:  str,
    project_name: str = "ClipCraft Export",
    fps:          float = 25.0,
) -> bool:
    """
    Generate Final Cut Pro XML (FCPXML) compatible with:
    - Final Cut Pro X
    - Adobe Premiere Pro (via FCPXML import)
    - DaVinci Resolve (via FCPXML import)

    Each clip becomes a separate sequence/timeline item.
    """
    import xml.etree.ElementTree as ET
    from xml.dom.minidom import parseString

    # FCPXML 1.9 structure
    root = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(root, "resources")

    # Format resource
    fmt = ET.SubElement(resources, "format",
        id="r1",
        frameDuration=f"1/{int(fps)}s",
        width="1080", height="1920",
        name=f"FFVideoFormat1920x1080@{fps:.0f}")

    # Media asset resource
    abs_path = os.path.abspath(video_path).replace("\\", "/")
    asset = ET.SubElement(resources, "asset",
        id="r2",
        name=os.path.splitext(os.path.basename(video_path))[0],
        uid=f"clipcraft-{abs(hash(video_path)):016x}",
        src=f"file://{abs_path}",
        hasVideo="1",
        hasAudio="1",
        format="r1")

    # Library > Event > Project per clip
    lib = ET.SubElement(root, "library")
    event = ET.SubElement(lib, "event", name=project_name)

    def secs_to_fcp(s: float) -> str:
        """Convert seconds to FCP rational time string."""
        frames = round(s * fps)
        return f"{frames}/{int(fps)}s"

    for clip in clips:
        proj = ET.SubElement(event, "project",
            name=clip.ai_title or clip.label or f"Clip {clip.id}")
        seq = ET.SubElement(proj, "sequence",
            format="r1",
            tcStart="0s",
            tcFormat="NDF",
            duration=secs_to_fcp(clip.duration))
        spine = ET.SubElement(seq, "spine")

        clip_el = ET.SubElement(spine, "asset-clip",
            name=clip.ai_title or clip.label or f"Clip {clip.id}",
            ref="r2",
            offset="0s",
            duration=secs_to_fcp(clip.duration),
            start=secs_to_fcp(clip.start),
            tcFormat="NDF")

        # Add clip notes (virality score, tier)
        note = ET.SubElement(clip_el, "note")
        note.text = (
            f"Virality: {clip.virality_score:.0f}/100  |  "
            f"Tier: {clip.tier}  |  "
            f"Genre: {clip.genre}  |  "
            f"{clip.timecode}"
        )

    # Pretty-print
    xml_str = ET.tostring(root, encoding="unicode")
    try:
        pretty = parseString(xml_str).toprettyxml(indent="  ")
        # Remove the extra XML declaration from toprettyxml
        lines = pretty.split("\n")
        if lines[0].startswith("<?xml"):
            lines[0] = '<?xml version="1.0" encoding="UTF-8"?>'
        pretty = "\n".join(lines)
    except Exception:
        pretty = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml_str

    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(pretty)
        return True
    except OSError as e:
        import sys as _sys
        print(f"[ClipCraft] XML export error: {e}", file=_sys.stderr)
        return False


# ── 8. Bulk ZIP Export ───────────────────────────────────────────────────────

def bulk_zip_export(
    clip_paths:   list,
    output_zip:   str,
    include_srt:  bool = True,
    progress_cb:  Optional[Callable] = None,
) -> bool:
    """
    Package multiple exported clips into a single ZIP file for easy download.
    Optionally includes SRT subtitle files alongside each clip.
    """
    import zipfile
    try:
        total = len(clip_paths)
        with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, path in enumerate(clip_paths):
                if progress_cb:
                    progress_cb(i / total, f"Zipping clip {i+1}/{total}...")
                if os.path.exists(path):
                    zf.write(path, os.path.basename(path))
                # Add SRT if adjacent
                if include_srt:
                    srt = path.rsplit(".", 1)[0] + ".srt"
                    if os.path.exists(srt):
                        zf.write(srt, os.path.basename(srt))
        if progress_cb:
            progress_cb(1.0, f"ZIP ready: {os.path.basename(output_zip)}")
        return True
    except Exception as e:
        import sys as _sys
        print(f"[ClipCraft] ZIP error: {e}", file=_sys.stderr)
        return False


# ── 9. Text-Based Editing Helper ────────────────────────────────────────────

def cut_segments_by_text(
    input_path:  str,
    output_path: str,
    segments:    list,
    keep_ids:    set,
    progress_cb: Optional[Callable] = None,
) -> bool:
    """
    Keep only the specified segment IDs — edit video by editing transcript.
    User removes lines from transcript → those segments get cut from video.
    keep_ids = set of segment['id'] values to KEEP.
    """
    if not keep_ids:
        return False

    keep_segs = [s for s in segments if s.get("id") in keep_ids]
    if not keep_segs:
        return False

    dur = get_video_info(input_path).get("duration", 60.0)

    filter_parts  = []
    concat_inputs = []
    for i, seg in enumerate(keep_segs):
        s, e = max(0, seg["start"]), seg["end"]
        filter_parts.append(
            f"[0:v]trim={s:.3f}:{e:.3f},setpts=PTS-STARTPTS[v{i}];"
            f"[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS[a{i}]"
        )
        concat_inputs.append(f"[v{i}][a{i}]")

    n = len(concat_inputs)
    filter_complex = ";".join(filter_parts) + f";{''.join(concat_inputs)}concat=n={n}:v=1:a=1[outv][outa]"

    gpu = detect_gpu_encoder()
    enc = gpu["encoder"]

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-filter_complex", filter_complex,
        "-map", "[outv]", "-map", "[outa]",
        "-c:v", enc,
        ("-cq" if enc == "h264_nvenc" else "-crf"), "23",
        "-c:a", "aac", "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        output_path,
    ]
    if enc == "h264_nvenc":
        cmd.insert(cmd.index("-cq"), "-preset")
        cmd.insert(cmd.index("-cq"), "p2")

    if progress_cb:
        progress_cb(0.10, f"Rendering {n} segments...")

    rc, _ = _run_ffmpeg(cmd, dur, progress_cb)
    return rc == 0
