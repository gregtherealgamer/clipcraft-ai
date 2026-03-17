"""ClipCraft AI — Settings Manager"""

import json
from pathlib import Path

FILE = Path.home() / ".clipcraft_v2_settings.json"

DEFAULTS = {
    "whisper_model":    "tiny",
    "language":         "Auto Detect",
    "target_duration":  60,
    "min_duration":     15,
    "max_duration":     90,
    "top_clips":        10,
    "quality":          "Standard (1080p)",
    "aspect":           "TikTok (9:16)",
    "caption_style":    "TikTok Bold",
    "use_animated_captions": True,
    "use_face_tracking": True,
    "use_ai_metadata":  False,
    "burn_captions":    True,
    "output_dir":       str(Path.home() / "ClipCraft Exports"),
    "custom_keywords":  [],
    "active_brand":     "Default",
    "words_per_line":   6,
    "pexels_api_key":   "",
    "show_waveform":    True,
    "auto_transcribe":  True,
    "theme":            "dark",
}


def load() -> dict:
    if FILE.exists():
        try:
            with open(FILE) as f:
                return {**DEFAULTS, **json.load(f)}
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            import sys
            print(f"[ClipCraft] Settings file corrupt, using defaults: {e}", file=sys.stderr)
    return dict(DEFAULTS)


def save(s: dict):
    with open(FILE, "w") as f:
        json.dump(s, f, indent=2)


def reset() -> dict:
    if FILE.exists():
        FILE.unlink()
    return dict(DEFAULTS)
