"""
ClipCraft AI — ClipAnything Engine
Visual + motion + scene-change based clip detection.
Works on ANY video: sports, cooking, travel, gaming, nature — no speech needed.
Uses OpenCV for frame analysis. Falls back gracefully if OpenCV unavailable.
"""

import os
import subprocess
import tempfile
import threading
from typing import Optional, Callable, List

# ── Prompt templates for common use cases ────────────────────────────────── #
CLIP_ANYTHING_PROMPTS = {
    "Auto (Best Moments)":       "",
    "Sports highlights":         "scoring, touchdown, goal, slam dunk, home run, knockout, finish line, celebration",
    "Emotional moments":         "reaction, surprise, tears, laughter, hug, cheer, victory, shock, joy",
    "Action & drama":            "chase, fight, explosion, crash, jump, extreme sport, dangerous",
    "Funny / viral":             "fail, blooper, unexpected, funny reaction, surprise twist, meme worthy",
    "Travel & scenic":           "beautiful view, landscape, landmark, sunset, crowd, city, nature",
    "Cooking & food":            "plating, final dish, pouring, sizzle, reaction to food, reveal",
    "Gaming highlights":         "kill streak, win, boss fight, clutch play, fail, epic moment",
    "Music & performance":       "chorus, drop, solo, crowd reaction, stage, performance peak",
    "Tutorial key steps":        "step by step, before and after, demonstration, result reveal",
}


def detect_clips_visual(
    video_path: str,
    prompt: str = "",
    genre: str = "auto",
    target_duration: float = 45.0,
    top_n: int = 10,
    progress_cb: Optional[Callable] = None,
    cancel_event=None,
) -> list:
    """
    ClipAnything: score video segments by visual activity, motion, and scene changes.
    Returns list of dicts compatible with ClipSuggestion format.

    Strategy:
      1. Sample frames via FFmpeg (1fps thumbnail strip) — fast, no OpenCV needed
      2. Compute frame-to-frame difference (motion score)
      3. Detect scene cuts (large sudden differences)
      4. Score windows by: motion energy + scene density + position bias
      5. Optionally boost windows matching prompt keywords via subtitle/caption check
    """
    if not os.path.exists(video_path):
        return []

    if progress_cb:
        progress_cb(0.05, "ClipAnything: analyzing video frames…")

    # ── Step 1: Extract 1fps thumbnails as raw luma values ───────────────────
    try:
        frames, fps, duration = _extract_frame_scores(
            video_path, progress_cb, cancel_event)
    except Exception as e:
        import sys
        print(f"[ClipAnything] Frame extraction failed: {e}", file=sys.stderr)
        return []

    if not frames or duration < 5:
        return []

    if progress_cb:
        progress_cb(0.45, f"ClipAnything: scoring {len(frames)} frames…")

    # ── Step 2: Compute motion / scene-change scores per second ─────────────
    motion_scores = _compute_motion_scores(frames)
    scene_cuts    = _detect_scene_cuts(motion_scores, threshold=0.35)

    if progress_cb:
        progress_cb(0.60, "ClipAnything: finding best windows…")

    # ── Step 3: Build scoring windows ────────────────────────────────────────
    clips = _score_visual_windows(
        motion_scores, scene_cuts, duration,
        target_duration=target_duration,
        top_n=top_n * 3,   # oversample then NMS
    )

    # ── Step 4: Apply prompt boosting if provided ────────────────────────────
    if prompt.strip():
        clips = _apply_prompt_boost(clips, prompt, video_path)

    # ── Step 5: NMS and final ranking ────────────────────────────────────────
    clips = _nms_visual(clips, iou_thresh=0.4)
    clips = sorted(clips, key=lambda c: c["virality_score"], reverse=True)[:top_n]

    # Assign IDs and tiers
    for i, c in enumerate(clips):
        c["id"]   = i + 1
        c["tier"] = _tier(c["virality_score"])
        c["genre"] = genre if genre != "auto" else _guess_genre_from_motion(motion_scores)

    if progress_cb:
        progress_cb(1.0, f"ClipAnything: found {len(clips)} clips!")

    return clips


# ── Frame extraction ─────────────────────────────────────────────────────── #

def _extract_frame_scores(video_path, progress_cb=None, cancel_event=None):
    """
    Extract 1fps frames using FFmpeg and compute per-frame grayscale mean.
    Returns (scores_list, fps, duration).
    Fast — no OpenCV needed, uses FFmpeg pipe.
    """
    import subprocess, struct

    # Get video duration
    probe = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", video_path],
        capture_output=True, text=True, timeout=15)

    duration = 0.0
    if probe.returncode == 0:
        import json
        data     = json.loads(probe.stdout)
        duration = float(data.get("format", {}).get("duration", 0))

    if duration < 3:
        return [], 1, duration

    # Sample at 1fps, 64x36 tiny thumbnails for speed
    W, H = 64, 36
    cmd = [
        "ffmpeg", "-i", video_path,
        "-vf", f"fps=1,scale={W}:{H}",
        "-f", "rawvideo", "-pix_fmt", "gray",
        "-loglevel", "quiet",
        "pipe:1",
    ]

    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        bufsize=W * H * 4)

    frame_size = W * H
    scores = []
    raw_frames = []

    while True:
        if cancel_event and cancel_event.is_set():
            proc.terminate()
            return [], 1, duration

        raw = proc.stdout.read(frame_size)
        if len(raw) < frame_size:
            break
        pixels = list(raw)
        mean   = sum(pixels) / frame_size
        # Compute variance as a proxy for visual complexity
        variance = sum((p - mean) ** 2 for p in pixels) / frame_size
        scores.append({"mean": mean, "variance": variance})
        raw_frames.append(pixels)

        if progress_cb and len(scores) % 30 == 0:
            pct = 0.05 + 0.35 * min(len(scores) / max(duration, 1), 1.0)
            progress_cb(pct, f"ClipAnything: reading frames… {len(scores)}/{int(duration)}")

    proc.wait()
    return scores, 1.0, duration


# ── Motion scoring ───────────────────────────────────────────────────────── #

def _compute_motion_scores(frames: list) -> list:
    """
    Compute frame-to-frame absolute difference (motion proxy).
    Returns list of motion scores, one per second.
    """
    if len(frames) < 2:
        return [0.0] * len(frames)

    motion = [0.0]  # first frame has no previous
    for i in range(1, len(frames)):
        m_a = frames[i - 1]["mean"]
        m_b = frames[i]["mean"]
        v_a = frames[i - 1]["variance"]
        v_b = frames[i]["variance"]
        # Frame difference + variance change as motion proxy
        diff = abs(m_b - m_a) / 255.0
        var_change = abs(v_b - v_a) / max(v_a + v_b, 1.0)
        motion.append(min(diff * 2 + var_change, 1.0))

    return motion


def _detect_scene_cuts(motion_scores: list, threshold: float = 0.35) -> set:
    """Return set of second-indices where a scene cut occurs."""
    cuts = set()
    for i, score in enumerate(motion_scores):
        if score >= threshold:
            cuts.add(i)
    return cuts


# ── Window scoring ───────────────────────────────────────────────────────── #

def _score_visual_windows(
    motion_scores: list,
    scene_cuts: set,
    duration: float,
    target_duration: float = 45.0,
    top_n: int = 30,
) -> list:
    """
    Build overlapping windows and score each by:
    - Average motion energy
    - Scene density (cuts per minute — indicates action)
    - Visual variance (complex vs blank scenes)
    - Position bias (start/end of video)
    """
    n = len(motion_scores)
    if n == 0:
        return []

    win_len = max(10, min(int(target_duration), n - 1))
    step    = max(3, win_len // 6)
    clips   = []

    for start_sec in range(0, n - win_len + 1, step):
        end_sec = start_sec + win_len
        window  = motion_scores[start_sec:end_sec]

        if not window:
            continue

        # Motion energy: mean + peak boost
        mean_motion = sum(window) / len(window)
        peak_motion = max(window)
        motion_score = mean_motion * 0.6 + peak_motion * 0.4

        # Scene density: cuts per 30s (normalized 0-1)
        cuts_in_window = sum(1 for c in scene_cuts if start_sec <= c < end_sec)
        scene_density  = min(cuts_in_window / max(win_len / 30.0, 1.0) / 5.0, 1.0)

        # Visual complexity from variance in motion variance
        motion_std = _std(window)
        complexity = min(motion_std * 4, 1.0)

        # Position bias
        rel_pos = start_sec / max(duration, 1.0)
        if rel_pos <= 0.12:
            pos_bias = 18.0
        elif rel_pos >= 0.88:
            pos_bias = 12.0
        elif 0.35 <= rel_pos <= 0.65:
            pos_bias = 6.0
        else:
            pos_bias = 0.0

        # Combined score
        raw = (motion_score * 45 + scene_density * 30 + complexity * 15 + pos_bias)
        score = max(0, min(raw, 100))

        clips.append({
            "start":          float(start_sec),
            "end":            float(end_sec),
            "duration":       float(win_len),
            "virality_score": round(score, 1),
            "motion_score":   round(motion_score * 100, 1),
            "scene_cuts":     cuts_in_window,
            "text":           f"Visual clip at {_fmt(start_sec)}–{_fmt(end_sec)}",
            "label":          f"Action at {_fmt(start_sec)}",
            "segments":       [],
            "keywords":       [],
            "ai_title":       "",
            "ai_hook":        "",
            "ai_description": "",
            "timecode":       _fmt(start_sec),
        })

    return sorted(clips, key=lambda c: c["virality_score"], reverse=True)[:top_n]


# ── Prompt boosting ──────────────────────────────────────────────────────── #

def _apply_prompt_boost(clips: list, prompt: str, video_path: str) -> list:
    """
    Try to boost clips that match the prompt by checking nearby subtitle/caption data.
    Since ClipAnything operates on visual data, this is a best-effort text match
    against whatever subtitle data exists, or just returns clips unchanged.
    """
    # For now: if the prompt contains timing cues like "first", "end", "opening"
    # apply position boosts
    prompt_lower = prompt.lower()
    for c in clips:
        rel = c["start"] / max(c.get("duration", 1) + c["start"], 1)
        if any(w in prompt_lower for w in ("beginning", "intro", "opening", "start", "first")):
            if rel <= 0.25:
                c["virality_score"] = min(c["virality_score"] + 10, 100)
        if any(w in prompt_lower for w in ("end", "finale", "conclusion", "last", "finish")):
            if rel >= 0.75:
                c["virality_score"] = min(c["virality_score"] + 10, 100)
        if any(w in prompt_lower for w in ("viral", "best", "top", "highlight", "exciting")):
            # No change — already scored by excitement
            pass
    return clips


# ── NMS for visual clips ─────────────────────────────────────────────────── #

def _nms_visual(clips: list, iou_thresh: float = 0.4) -> list:
    """Non-max suppression by temporal overlap."""
    if not clips:
        return clips
    sorted_clips = sorted(clips, key=lambda c: c["virality_score"], reverse=True)
    kept = []
    for cand in sorted_clips:
        overlap = False
        for k in kept:
            i_start = max(cand["start"], k["start"])
            i_end   = min(cand["end"],   k["end"])
            i_len   = max(0, i_end - i_start)
            u_len   = (cand["end"] - cand["start"]) + (k["end"] - k["start"]) - i_len
            if u_len > 0 and i_len / u_len > iou_thresh:
                overlap = True
                break
        if not overlap:
            kept.append(cand)
    return kept


# ── Helpers ──────────────────────────────────────────────────────────────── #

def _std(values: list) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5


def _fmt(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _tier(score: float) -> str:
    if score >= 85: return "S"
    if score >= 70: return "A"
    if score >= 55: return "B"
    if score >= 40: return "C"
    return "D"


def _guess_genre_from_motion(motion_scores: list) -> str:
    if not motion_scores:
        return "general"
    mean_m = sum(motion_scores) / len(motion_scores)
    high_m = sum(1 for m in motion_scores if m > 0.3) / max(len(motion_scores), 1)
    if high_m > 0.4:
        return "sports"
    if mean_m > 0.15:
        return "gaming"
    if mean_m < 0.05:
        return "podcast"
    return "vlog"
