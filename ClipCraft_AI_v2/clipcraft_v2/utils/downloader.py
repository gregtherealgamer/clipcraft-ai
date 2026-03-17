"""
ClipCraft AI v2 — Downloader
Handles single video and full playlist downloads via yt-dlp.
"""
import os
import re
import threading
import tempfile
from pathlib import Path
from typing import Optional, Callable, List, Dict


def is_url(text: str) -> bool:
    return bool(re.match(r'https?://', text.strip()))


def is_playlist_url(url: str) -> bool:
    """Return True if the URL points to a playlist (not a single video)."""
    url = url.strip()
    # Pure playlist URL: /playlist?list=...
    if re.search(r'youtube\.com/playlist\?', url):
        return True
    # Watch URL with list= but NO video ID → playlist
    if re.search(r'list=', url) and not re.search(r'[?&]v=', url):
        return True
    return False


def get_playlist_info(url: str) -> Dict:
    """
    Fetch playlist metadata without downloading.
    Returns dict with keys: title, uploader, entries (list of dicts).
    Each entry has: id, title, duration, url, thumbnail.
    """
    try:
        import yt_dlp
    except ImportError:
        raise RuntimeError("yt-dlp not installed. Run: pip install yt-dlp")

    opts = {
        "quiet":        True,
        "no_warnings":  True,
        "extract_flat": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        raise RuntimeError("Could not fetch playlist info")

    entries = []
    for e in (info.get("entries") or []):
        if not e:
            continue
        dur = e.get("duration") or 0
        entries.append({
            "id":        e.get("id", ""),
            "title":     e.get("title", "Unknown"),
            "duration":  int(dur),
            "url":       e.get("url") or f"https://www.youtube.com/watch?v={e.get('id','')}",
            "thumbnail": e.get("thumbnail", ""),
            "uploader":  e.get("uploader") or e.get("channel") or "",
        })

    return {
        "title":    info.get("title", "Playlist"),
        "uploader": info.get("uploader") or info.get("channel") or "",
        "count":    len(entries),
        "entries":  entries,
    }


def download_video(
    url:          str,
    output_dir:   Optional[str] = None,
    quality:      str = "best[height<=1080][ext=mp4]/best[height<=1080]/best",
    progress_cb:  Optional[Callable] = None,
    cancel_event: Optional[threading.Event] = None,
) -> str:
    """Download a single video. Returns path to the downloaded file."""
    try:
        import yt_dlp
    except ImportError:
        raise RuntimeError("yt-dlp not installed. Run: pip install yt-dlp")

    if output_dir is None:
        output_dir = tempfile.mkdtemp(prefix="clipcraft_")
    os.makedirs(output_dir, exist_ok=True)

    output_template  = os.path.join(output_dir, "%(title).70s.%(ext)s")
    downloaded_files: List[str] = []

    class Hook:
        def __init__(self):
            self.stream_index = 0
            self.last_status  = ""

        def __call__(self, d):
            if cancel_event and cancel_event.is_set():
                raise yt_dlp.utils.DownloadError("Cancelled")
            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
                done  = d.get("downloaded_bytes", 0)
                speed = d.get("speed") or 0
                eta   = d.get("eta") or 0
                pct   = done / total if total > 0 else 0
                spd   = (f"{speed/1e6:.1f} MB/s" if speed >= 1e6 else
                         f"{speed/1e3:.0f} KB/s" if speed > 0 else "")
                etastr= f"{eta//60}m {eta%60}s" if eta >= 60 else f"{eta}s"
                compound_pct = (self.stream_index * 0.5 + pct * 0.5) * 0.9
                stream_label = "video" if self.stream_index == 0 else "audio"
                msg = (f"Downloading {stream_label}  {pct*100:.0f}%  "
                       f"•  {spd}  •  ETA {etastr}")
                if progress_cb:
                    progress_cb(compound_pct, msg)
            elif status == "finished":
                downloaded_files.append(d.get("filename", ""))
                self.stream_index += 1
                if progress_cb:
                    progress_cb(0.92, "Merging streams...")

    opts = {
        "format":             quality,
        "outtmpl":            output_template,
        "progress_hooks":     [Hook()],
        "quiet":              True,
        "no_warnings":        True,
        "merge_output_format":"mp4",
        "noplaylist":         True,   # single video even if URL has list=
    }

    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)

    # Find the downloaded file
    if downloaded_files:
        path = downloaded_files[0]
        mp4 = Path(path).with_suffix(".mp4")
        if mp4.exists():
            path = str(mp4)
    else:
        files = sorted(
            list(Path(output_dir).glob("*.mp4")) +
            list(Path(output_dir).glob("*.mkv")) +
            list(Path(output_dir).glob("*.webm")),
            key=lambda p: p.stat().st_mtime, reverse=True
        )
        if not files:
            raise RuntimeError("Download finished but no output file found.")
        path = str(files[0])

    if progress_cb:
        progress_cb(1.0, "Download complete!")
    return path


def get_info(url: str) -> dict:
    """Fetch video metadata without downloading."""
    try:
        import yt_dlp
    except ImportError:
        return {}
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False) or {}
        return {
            "title":     info.get("title", ""),
            "duration":  info.get("duration", 0),
            "uploader":  info.get("uploader", ""),
            "thumbnail": info.get("thumbnail", ""),
            "ext":       info.get("ext", "mp4"),
        }
    except Exception:
        return {}
