"""
ClipCraft AI v2 — The Local Opus Killer
100% local. No limits. No subscription. No uploads. Beats Opus Pro on every feature.

Versus Opus Pro:
  ✅ Fully offline — your videos never leave your machine
  ✅ Unlimited clips — no monthly credit caps
  ✅ 26+ languages via Whisper (same as Opus)
  ✅ Animated word-highlight captions (ASS format)
  ✅ AI-powered virality scoring with genre detection
  ✅ Claude AI titles, descriptions & hooks (optional)
  ✅ Smart face-tracking reframe via OpenCV
  ✅ Best-frame thumbnail extraction
  ✅ Brand templates (logo, colors, watermark, intro/outro)
  ✅ Natural language clip search
  ✅ Batch export queue with priority
  ✅ Project save/load sessions
  ✅ Custom virality keywords
  ✅ 6 caption style presets (animated)
  ✅ 8 export platform presets
  ✅ S/A/B/C/D tier scoring system
  ✅ URL download from 1000+ sites
"""

import os
import sys
import threading
import tempfile
import json
from pathlib import Path
from tkinter import filedialog, messagebox, colorchooser
import tkinter as tk
import tkinter.ttk as ttk

# ── Force UTF-8 I/O on Windows (prevents cp1252 UnicodeDecodeError from FFmpeg) ──
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # suppress HF symlink warning

sys.path.insert(0, str(Path(__file__).parent))

from gui.theme import COLORS, FONTS
from core.clip_detector import ClipDetector, ClipSuggestion
from core.brand_manager import BrandManager, BrandTemplate
from utils import settings_manager

_transcriber  = None
_detector     = None
_brand_mgr    = BrandManager()


def vp():
    from core import video_processor
    return video_processor


def get_transcriber(force_reload=False):
    global _transcriber
    if _transcriber is None or force_reload:
        from core.transcriber import Transcriber, SUPPORTED_LANGUAGES
        s = settings_manager.load()
        lang_map = SUPPORTED_LANGUAGES
        lang_code = lang_map.get(s.get("language", "Auto Detect"))
        _transcriber = Transcriber(
            model_size=s.get("whisper_model", "base"),
            language=lang_code,
        )
    return _transcriber


# ═══════════════════════════════════════════════════════════════════════════ #
#  Toast Notification                                                          #
# ═══════════════════════════════════════════════════════════════════════════ #

class Toast:
    """Non-blocking slide-up notification. Shows for 3 seconds then fades out."""
    _active: list = []

    @classmethod
    def show(cls, root, message: str, kind: str = "info"):
        colors = {"info":    COLORS["accent"],
                  "success": COLORS["success"],
                  "warning": COLORS["warning"],
                  "error":   COLORS["danger"]}
        icons  = {"info": "ℹ", "success": "✅", "warning": "⚠", "error": "❌"}
        bg     = colors.get(kind, COLORS["accent"])

        win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.transient(root)   # stays with parent, never floats over other apps
        win.configure(bg=bg)

        tk.Label(win, text=f"  {icons.get(kind,'')}  {message}  ",
                 font=FONTS["small"], bg=bg, fg="white",
                 padx=12, pady=10).pack()

        cls._active.append(win)
        cls._restack(root)
        root.after(3000, lambda: cls._dismiss(win, root))

    @classmethod
    def _restack(cls, root):
        cls._active = [w for w in cls._active if w.winfo_exists()]
        rx = root.winfo_x() + root.winfo_width() - 320
        ry = root.winfo_y() + root.winfo_height() - 60
        for i, w in enumerate(reversed(cls._active)):
            try:
                w.geometry(f"+{rx}+{ry - i*52}")
            except Exception:
                pass

    @classmethod
    def _dismiss(cls, win, root):
        try:
            win.destroy()
        except Exception:
            pass
        if win in cls._active:
            cls._active.remove(win)
        cls._restack(root)


# ═══════════════════════════════════════════════════════════════════════════ #
#  Transcript Viewer Panel                                                     #
# ═══════════════════════════════════════════════════════════════════════════ #

class TranscriptPanel(tk.Toplevel):
    """Floating transcript window — click any segment to jump to that clip."""

    def __init__(self, root, transcript: dict, clips: list, on_seek):
        super().__init__(root)
        self.transient(root)
        self.title("Transcript Viewer")
        self.configure(bg=COLORS["bg_primary"])
        self.geometry("540x680")
        self.resizable(True, True)

        self.transcript = transcript
        self.clips      = clips
        self.on_seek    = on_seek
        self._seg_labels = []

        self._build()
        self._populate()

    def _build(self):
        # Header
        hdr = tk.Frame(self, bg=COLORS["bg_surface"], padx=14, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text="📄 Transcript", font=FONTS["h2"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"]).pack(side="left")

        lang = self.transcript.get("language", "en").upper()
        wc   = self.transcript.get("word_count", 0)
        dur  = self.transcript.get("duration", 0)
        tk.Label(hdr, text=f"{lang}  •  {wc} words  •  {int(dur//60)}:{int(dur%60):02d}",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"]).pack(side="right")

        # Copy all button
        tk.Button(hdr, text="⧉ Copy All", font=FONTS["small"],
                  bg=COLORS["bg_card_hover"], fg=COLORS["text_secondary"],
                  relief="flat", bd=0, padx=8, cursor="hand2",
                  command=self._copy_all).pack(side="right", padx=8)

        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x")

        # Scrollable segments
        outer = tk.Frame(self, bg=COLORS["bg_primary"])
        outer.pack(fill="both", expand=True)
        canvas = tk.Canvas(outer, bg=COLORS["bg_primary"], highlightthickness=0)
        sb = tk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        self._inner = tk.Frame(canvas, bg=COLORS["bg_primary"])
        self._inner.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0,0), window=self._inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)
        canvas.bind("<MouseWheel>",
            lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))

    def _populate(self):
        # Build a set of clip time ranges for highlighting
        clip_ranges = [(c.start, c.end, c.tier) for c in self.clips]

        for seg in self.transcript.get("segments", []):
            # Check if this segment falls inside a detected clip
            t = seg["start"]
            clip_tier = None
            for cs, ce, ct in clip_ranges:
                if cs <= t <= ce:
                    clip_tier = ct
                    break

            tier_colors = {"S":"#F59E0B","A":"#10B981","B":"#3B82F6",
                           "C":"#6D28D9","D":"#5A5A80"}
            bg = COLORS["bg_primary"]
            fg = COLORS["text_secondary"]
            if clip_tier:
                bg = COLORS["bg_card"]
                fg = COLORS["text_primary"]

            row = tk.Frame(self._inner, bg=bg, padx=14, pady=3)
            row.pack(fill="x")

            # Tier indicator
            if clip_tier:
                tk.Frame(row, bg=tier_colors.get(clip_tier, COLORS["border"]),
                         width=3).pack(side="left", fill="y", padx=(0,8))

            # Timecode
            m = int(seg["start"])//60
            s = int(seg["start"])%60
            tc_lbl = tk.Label(row, text=f"{m}:{s:02d}",
                              font=FONTS["mono"], bg=bg,
                              fg=COLORS["accent_light"] if clip_tier else COLORS["text_disabled"],
                              cursor="hand2", width=5)
            tc_lbl.pack(side="left")

            # Text
            lbl = tk.Label(row, text=seg["text"].strip(),
                           font=FONTS["small"], bg=bg, fg=fg,
                           wraplength=420, justify="left", anchor="w")
            lbl.pack(side="left", fill="x", expand=True)

            # Click to seek
            for w in [row, tc_lbl, lbl]:
                w.bind("<Button-1>",
                       lambda e, start=seg["start"]: self.on_seek(start))
                w.bind("<Enter>", lambda e, r=row, b=bg: r.configure(bg=COLORS["bg_card_hover"]))
                w.bind("<Leave>", lambda e, r=row, b=bg: r.configure(bg=b))

    def _copy_all(self):
        text = self.transcript.get("text", "")
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════════════════ #
#  Clip Card                                                                  #
# ═══════════════════════════════════════════════════════════════════════════ #

class ClipCard(tk.Frame):
    TIER_COLORS = {
        "S": "#F59E0B", "A": "#22C55E",
        "B": "#3B82F6", "C": "#8B5CF6", "D": "#4A4A6A"
    }
    TIER_LABELS = {"S":"S","A":"A","B":"B","C":"C","D":"D"}

    def __init__(self, parent, clip, on_select, on_export, **kw):
        super().__init__(parent, bg=COLORS["bg_card"], relief="flat", bd=0,
                         cursor="hand2", **kw)
        self.clip       = clip
        self.on_select  = on_select
        self.on_export  = on_export
        self._selected  = False
        self._thumb_img = None
        self._build()
        self._bind_all(self)

    def _bind_all(self, widget):
        for w in [widget] + list(self._iter_widgets(widget)):
            w.bind("<Button-1>", self._click)
            w.bind("<Enter>",    self._hover_on)
            w.bind("<Leave>",    self._hover_off)

    def _iter_widgets(self, w):
        for child in w.winfo_children():
            yield child
            yield from self._iter_widgets(child)

    def _build(self):
        tc    = self.TIER_COLORS.get(self.clip.tier, "#4A4A6A")
        score = int(self.clip.virality_score)

        # Left tier accent bar
        tk.Frame(self, bg=tc, width=3).pack(side="left", fill="y")

        # Score column
        score_col = tk.Frame(self, bg=COLORS["bg_card"], width=58)
        score_col.pack(side="left", fill="y", padx=(8, 0))
        score_col.pack_propagate(False)

        self._thumb_canvas = tk.Canvas(score_col, width=52, height=34,
            bg=COLORS["bg_primary"], highlightthickness=0, bd=0)
        self._thumb_canvas.pack(pady=(8,3))

        tk.Label(score_col, text=str(score),
                 font=("Segoe UI", 13, "bold"),
                 bg=COLORS["bg_card"], fg=tc).pack()
        tk.Label(score_col,
                 text=self.TIER_LABELS.get(self.clip.tier, "") + "-TIER",
                 font=("Segoe UI", 6, "bold"),
                 bg=COLORS["bg_card"], fg=tc).pack()

        self.after(80 + score % 40, self._load_thumb)  # staggered per score

        # Content
        body = tk.Frame(self, bg=COLORS["bg_card"], padx=10, pady=7)
        body.pack(side="left", fill="both", expand=True)

        # Row 1: genre + timecode
        r1 = tk.Frame(body, bg=COLORS["bg_card"])
        r1.pack(fill="x")
        if self.clip.genre and self.clip.genre not in ("general",""):
            tk.Label(r1, text=f" {self.clip.genre.upper()} ",
                     font=FONTS["tag"],
                     bg=COLORS["accent_glow"], fg=COLORS["accent_light"],
                     padx=3, pady=1).pack(side="left")
        tk.Label(r1, text=f"{self.clip.timecode} · {self.clip.duration:.0f}s",
                 font=FONTS["micro"],
                 bg=COLORS["bg_card"], fg=COLORS["text_muted"]).pack(side="right")

        # Row 2: title
        title = (self.clip.ai_title or self.clip.label or f"Clip #{self.clip.id}")[:58]
        tk.Label(body, text=title, font=FONTS["h3"],
                 bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                 anchor="w").pack(fill="x", pady=(3,0))

        # Row 3: hook preview
        hook = (self.clip.ai_hook or self.clip.text[:75]).strip()
        if hook:
            tk.Label(body,
                     text=(hook[:80]+"…") if len(hook)>80 else hook,
                     font=FONTS["small"],
                     bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
                     wraplength=260, justify="left", anchor="w"
                     ).pack(fill="x", pady=(1,0))

        # Row 4: score bars
        bars = tk.Frame(body, bg=COLORS["bg_card"])
        bars.pack(fill="x", pady=(5,0))
        for lbl, val, color in [
            ("H", self.clip.hook_score,     "#F59E0B"),
            ("E", self.clip.energy_score,   "#EF4444"),
            ("D", self.clip.density_score,  "#3B82F6"),
            ("S", self.clip.sentiment_score,"#8B5CF6"),
        ]:
            f = tk.Frame(bars, bg=COLORS["bg_card"])
            f.pack(side="left", padx=(0,5))
            tk.Label(f, text=lbl, font=("Segoe UI",7),
                     bg=COLORS["bg_card"], fg=COLORS["text_muted"]).pack(anchor="w")
            bg_f = tk.Frame(f, bg=COLORS["border"], width=30, height=3)
            bg_f.pack(); bg_f.pack_propagate(False)
            w = max(2, int(30 * val / 100))
            tk.Frame(bg_f, bg=color, width=w, height=3).place(x=0, y=0)

        # Row 5: keywords
        if self.clip.keywords:
            kr = tk.Frame(body, bg=COLORS["bg_card"])
            kr.pack(anchor="w", pady=(4,0))
            for kw in self.clip.keywords[:4]:
                tk.Label(kr, text=f"#{kw}", font=FONTS["micro"],
                         bg=COLORS["accent_glow"], fg=COLORS["accent_light"],
                         padx=3, pady=1).pack(side="left", padx=(0,3))

        # Row 6: actions
        acts = tk.Frame(body, bg=COLORS["bg_card"])
        acts.pack(fill="x", pady=(6,2))
        self._abt(acts,"▶",self._trigger_preview).pack(side="left",padx=(0,3))
        self._abt(acts,"⬇ Export",lambda: self.on_export(self.clip),
                  accent=True).pack(side="left",padx=(0,3))
        self._abt(acts,"✂",self._trigger_trim).pack(side="left",padx=(0,3))
        if self.clip.ai_title:
            self._abt(acts,"⧉",self._copy_all).pack(side="left")
        self._abt(acts,"?",lambda c=self.clip: self._trigger_why(c)
                  ).pack(side="right")

    def _abt(self, parent, text, cmd, accent=False):
        bg  = COLORS["accent"] if accent else COLORS["bg_primary"]
        fg  = "white" if accent else COLORS["text_secondary"]
        act = COLORS["accent_hover"] if accent else COLORS["bg_card_hover"]
        b = tk.Button(parent, text=text, font=FONTS["micro"],
                      bg=bg, fg=fg, activebackground=act,
                      activeforeground="white", relief="flat", bd=0,
                      padx=6, pady=3, cursor="hand2", command=cmd)
        b.bind("<Enter>", lambda e, _b=b, _a=act: _b.configure(
            bg=_a, fg=COLORS["text_primary"]))
        b.bind("<Leave>", lambda e, _b=b, _bg=bg, _fg=fg: _b.configure(
            bg=_bg, fg=_fg))
        return b

    def _load_thumb(self):
        import threading as _t
        def do():
            try:
                app = self
                while app and not hasattr(app, 'video_path'):
                    app = app.master
                if not app or not app.video_path:
                    return
                import tempfile, os as _os
                fd, path = tempfile.mkstemp(suffix=".jpg"); _os.close(fd)
                from core.video_processor import extract_thumbnail
                ok = extract_thumbnail(app.video_path, path,
                    time=self.clip.start + self.clip.duration * 0.15,
                    size=(52, 34))
                if ok:
                    self.after(0, lambda p=path: self._apply_thumb(p))
                else:
                    try: _os.remove(path)
                    except: pass
            except Exception:
                pass
        _t.Thread(target=do, daemon=True).start()

    def _apply_thumb(self, path):
        try:
            from PIL import Image, ImageTk
            img = Image.open(path).convert("RGB").resize((52,34), Image.LANCZOS)
            self._thumb_img = ImageTk.PhotoImage(img)
            self._thumb_canvas.create_image(26,17,image=self._thumb_img,
                                             anchor="center")
        except Exception:
            pass
        finally:
            try:
                import os as _os
                if path and _os.path.exists(path): _os.remove(path)
            except: pass

    def select(self, is_sel):
        self._selected = is_sel
        bg = COLORS["accent_glow"] if is_sel else COLORS["bg_card"]
        self.configure(bg=bg)
        for w in self._iter_widgets(self):
            try:
                if isinstance(w, (tk.Frame, tk.Label)): w.configure(bg=bg)
            except Exception: pass

    def _click(self, e=None): self.on_select(self.clip)

    def _hover_on(self, e=None):
        if not self._selected:
            bg = COLORS["bg_card_hover"]
            self.configure(bg=bg)
            for w in self._iter_widgets(self):
                try:
                    if isinstance(w, (tk.Frame, tk.Label)): w.configure(bg=bg)
                except Exception: pass

    def _hover_off(self, e=None):
        if not self._selected:
            bg = COLORS["bg_card"]
            self.configure(bg=bg)
            for w in self._iter_widgets(self):
                try:
                    if isinstance(w, (tk.Frame, tk.Label)): w.configure(bg=bg)
                except Exception: pass

    def _walk_up(self, attr):
        w = self
        while w:
            if hasattr(w, attr): return getattr(w, attr)
            w = getattr(w, 'master', None)
        return None

    def _trigger_preview(self):
        self.on_select(self.clip)
        fn = self._walk_up('_open_preview_player')
        if fn: fn(self.clip)

    def _trigger_why(self, clip):
        fn = self._walk_up('_show_why_this_clip')
        if fn: fn(clip)

    def _trigger_trim(self):
        self.on_select(self.clip)
        fn = self._walk_up('_open_trim_editor')
        if fn: fn(self.clip)

    def _copy(self, text):
        try: self.clipboard_clear(); self.clipboard_append(text)
        except Exception: pass

    def _copy_all(self):
        parts = []
        if self.clip.ai_title:       parts.append(f"Title: {self.clip.ai_title}")
        if self.clip.ai_description: parts.append(f"\nDesc: {self.clip.ai_description}")
        if self.clip.ai_hook:        parts.append(f"\nHook: {self.clip.ai_hook}")
        if self.clip.keywords:       parts.append(f"\nTags: {' '.join('#'+k for k in self.clip.keywords)}")
        self._copy("".join(parts))



class ClipPreviewPlayer(tk.Toplevel):
    """
    Real-time video preview using a persistent FFmpeg rawvideo pipe.
    ONE FFmpeg process streams all frames — no per-frame startup overhead.
    Achieves smooth 24fps+ playback with frame queue buffering.
    Controls: Play/Pause, scrub, arrow keys, Export shortcut.
    """

    FPS      = 24          # target playback fps
    FRAME_W  = 720
    FRAME_H  = 405
    BUF_MAX  = 48          # max frames to buffer ahead
    SEEK_STEP= 3.0

    def __init__(self, root, video_path: str, clip):
        super().__init__(root)
        self.transient(root)
        self.video_path = video_path
        self.clip       = clip

        self.title(f"Preview — Clip #{clip.id}  {clip.tier}-Tier  {clip.virality_score:.0f}/100")
        self.configure(bg="#000000")
        self.resizable(True, True)

        # Playback state
        self._playing     = False
        self._pos         = clip.start        # current position (source seconds)
        self._end         = clip.end
        self._duration    = clip.end - clip.start
        self._frame_img   = None
        self._after_id    = None

        # Pipe state
        self._pipe        = None              # FFmpeg Popen
        self._pipe_lock   = threading.Lock()
        self._frame_queue = []               # decoded PIL.Image frames
        self._q_lock      = threading.Lock()
        self._reader_t    = None
        self._stop_reader = threading.Event()
        self._pipe_pos    = clip.start       # where the current pipe starts
        self._frame_size  = self.FRAME_W * self.FRAME_H * 3  # RGB24 bytes

        self._build()
        self._center(root)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<space>",   lambda e: self._toggle_play())
        self.bind("<Left>",    lambda e: self._seek(-self.SEEK_STEP))
        self.bind("<Right>",   lambda e: self._seek(+self.SEEK_STEP))
        self.bind("<Escape>",  lambda e: self._close())
        self.focus_set()

        # Start a pipe and show first frame
        self.after(80, self._open_pipe_at, self._pos)

    def _center(self, root):
        root.update_idletasks()
        rx = root.winfo_x() + (root.winfo_width()  - self.FRAME_W) // 2
        ry = root.winfo_y() + (root.winfo_height() - self.FRAME_H - 130) // 2
        self.geometry(f"{self.FRAME_W}x{self.FRAME_H + 130}+{max(0,rx)}+{max(0,ry)}")

    def _build(self):
        # Video canvas
        self._canvas = tk.Canvas(
            self, width=self.FRAME_W, height=self.FRAME_H,
            bg="#000000", highlightthickness=0)
        self._canvas.pack(fill="both", expand=True)

        # Initial loading overlay
        self._msg_id = self._canvas.create_text(
            self.FRAME_W//2, self.FRAME_H//2,
            text="⏳  Opening video…",
            fill="#444466", font=("Segoe UI", 14), tags="msg")

        # Tier badge
        tc = {"S":"#F59E0B","A":"#10B981","B":"#3B82F6",
              "C":"#7C3AED","D":"#52525B"}.get(self.clip.tier, "#888")
        self._badge_bg = self._canvas.create_rectangle(
            0, 0, 1, 1, fill="#050508", outline="")
        self._badge_txt = self._canvas.create_text(
            10, 14, anchor="w",
            text=f"  #{self.clip.id}  {self.clip.tier}-Tier  "
                 f"{self.clip.virality_score:.0f}/100  {self.clip.timecode}  ",
            fill=tc, font=("Segoe UI", 9, "bold"), tags="badge")

        # Controls frame
        ctrl = tk.Frame(self, bg="#0A0A14", padx=12, pady=10)
        ctrl.pack(fill="x")

        # Scrub bar
        self._pos_var = tk.DoubleVar(value=0.0)
        self._scrub = tk.Scale(
            ctrl,
            from_=0.0, to=self._duration,
            variable=self._pos_var,
            orient="horizontal",
            resolution=0.05,
            length=self.FRAME_W - 28,
            bg="#0A0A14",
            fg=COLORS["text_primary"],
            troughcolor=COLORS["accent"],
            activebackground=COLORS["accent_hover"],
            highlightthickness=0,
            showvalue=False,
            command=self._on_scrub)
        self._scrub.pack(fill="x", pady=(0, 6))

        # Button row
        br = tk.Frame(ctrl, bg="#0A0A14")
        br.pack(fill="x")

        self._time_lbl = tk.Label(
            br, text="0:00  /  0:00",
            font=("Consolas", 9),
            bg="#0A0A14", fg=COLORS["text_muted"], width=16)
        self._time_lbl.pack(side="left")

        def mkbtn(parent, text, cmd, accent=False, w=None):
            kw = dict(font=("Segoe UI", 9, "bold") if accent else ("Segoe UI", 9),
                      bg=COLORS["accent"] if accent else "#1A1A2C",
                      fg="white",
                      activebackground=COLORS["accent_hover"] if accent else "#252540",
                      relief="flat", bd=0, cursor="hand2",
                      padx=10, pady=5, command=cmd)
            if w: kw["width"] = w
            return tk.Button(parent, text=text, **kw)

        mkbtn(br, "⏮", lambda: self._seek(-self.SEEK_STEP)).pack(side="left", padx=(0,2))

        self._play_btn = mkbtn(br, "▶  Play", self._toggle_play, accent=True, w=8)
        self._play_btn.pack(side="left", padx=(0,2))

        mkbtn(br, "⏭", lambda: self._seek(+self.SEEK_STEP)).pack(side="left", padx=(0,10))

        # Clip info
        tk.Label(br, text=f"{self.clip.duration:.0f}s  ·  {self.clip.genre}",
                 font=("Segoe UI", 8), bg="#0A0A14",
                 fg=COLORS["text_muted"]).pack(side="left")

        # Export / close on right
        mkbtn(br, "✕", self._close).pack(side="right")
        mkbtn(br, "⬇  Export", self._do_export, accent=True).pack(side="right", padx=(0,6))

    # ── Pipe management ──────────────────────────────────────────────────── #

    def _open_pipe_at(self, t: float):
        """
        Open a persistent FFmpeg rawvideo pipe starting at time t.
        Runs in background thread to avoid blocking UI.
        """
        def _open():
            self._kill_pipe()          # stop any existing pipe
            self._stop_reader.set()    # signal old reader to stop
            if self._reader_t and self._reader_t.is_alive():
                self._reader_t.join(timeout=1.0)
            self._stop_reader.clear()

            with self._q_lock:
                self._frame_queue.clear()

            cmd = [
                "ffmpeg",
                "-loglevel", "quiet",
                "-ss", f"{max(0.0, t):.3f}",
                "-i", self.video_path,
                "-t", f"{max(0.1, self._end - t):.3f}",
                "-vf",
                f"scale={self.FRAME_W}:{self.FRAME_H}"
                f":force_original_aspect_ratio=decrease,"
                f"pad={self.FRAME_W}:{self.FRAME_H}"
                f":(ow-iw)/2:(oh-ih)/2:black",
                "-r", str(self.FPS),
                "-f", "rawvideo",
                "-pix_fmt", "rgb24",
                "pipe:1",
            ]

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=self._frame_size * 4,
                )
            except Exception as e:
                self.after(0, lambda: self._set_msg(f"FFmpeg error: {e}"))
                return

            with self._pipe_lock:
                self._pipe     = proc
                self._pipe_pos = t

            # Hide loading message and start reader thread
            self.after(0, lambda: self._canvas.itemconfigure(self._msg_id, text=""))
            self._reader_t = threading.Thread(
                target=self._reader_loop, args=(proc,), daemon=True)
            self._reader_t.start()

            # Show first frame immediately once queued
            self.after(50, self._show_first_buffered_frame)

        threading.Thread(target=_open, daemon=True).start()

    def _reader_loop(self, proc):
        """
        Background thread: reads raw RGB frames from FFmpeg stdout into queue.
        Stops when pipe ends, process dies, or _stop_reader is set.
        """
        sz = self._frame_size
        try:
            from PIL import Image
            while not self._stop_reader.is_set():
                # Throttle if buffer is full
                with self._q_lock:
                    qlen = len(self._frame_queue)
                if qlen >= self.BUF_MAX:
                    threading.Event().wait(0.010)   # 10ms wait
                    continue

                raw = b""
                while len(raw) < sz and not self._stop_reader.is_set():
                    chunk = proc.stdout.read(sz - len(raw))
                    if not chunk:
                        return   # EOF
                    raw += chunk

                if len(raw) < sz:
                    return   # incomplete frame at end

                img = Image.frombytes("RGB", (self.FRAME_W, self.FRAME_H), raw)
                with self._q_lock:
                    self._frame_queue.append(img)
        except Exception:
            pass
        finally:
            try: proc.stdout.close()
            except: pass
            try: proc.wait(timeout=2)
            except: pass

    def _show_first_buffered_frame(self):
        """Show the first buffered frame so the user sees video instantly."""
        with self._q_lock:
            if self._frame_queue:
                self._display_pil(self._frame_queue[0])
            else:
                # No frame yet — retry in 80ms
                if self.winfo_exists():
                    self.after(80, self._show_first_buffered_frame)

    def _kill_pipe(self):
        """Terminate the FFmpeg pipe process."""
        with self._pipe_lock:
            if self._pipe:
                try:
                    self._pipe.stdout.close()
                except: pass
                try:
                    self._pipe.terminate()
                    self._pipe.wait(timeout=2)
                except: pass
                self._pipe = None

    # ── Display ──────────────────────────────────────────────────────────── #

    def _display_pil(self, img):
        """Show a PIL Image on the canvas."""
        if not self.winfo_exists():
            return
        try:
            from PIL import ImageTk
            photo = ImageTk.PhotoImage(img)
            self._frame_img = photo
            self._canvas.delete("img_tag")
            self._canvas.create_image(
                self.FRAME_W//2, self.FRAME_H//2,
                image=photo, anchor="center", tags="img_tag")
            self._canvas.tag_raise(self._badge_bg)
            self._canvas.tag_raise(self._badge_txt)
        except Exception:
            pass

    def _set_msg(self, text: str):
        if self.winfo_exists():
            self._canvas.itemconfigure(self._msg_id, text=text)

    # ── Play loop ─────────────────────────────────────────────────────────── #

    def _toggle_play(self):
        self._playing = not self._playing
        if self._playing:
            self._play_btn.configure(text="⏸  Pause")
            self._play_loop()
        else:
            self._play_btn.configure(text="▶  Play")
            if self._after_id:
                self.after_cancel(self._after_id)
                self._after_id = None

    def _play_loop(self):
        """
        Display next queued frame and advance position.
        Runs purely from the pre-buffered queue — zero subprocess calls during playback.
        """
        if not self._playing or not self.winfo_exists():
            return

        with self._q_lock:
            has_frame = len(self._frame_queue) > 0

        if has_frame:
            with self._q_lock:
                img = self._frame_queue.pop(0)
            self._display_pil(img)
            self._pos += 1.0 / self.FPS
            self._update_scrub()

            # Clip end reached
            if self._pos >= self._end:
                self._playing = False
                self._play_btn.configure(text="▶  Play")
                self._pos = self.clip.start
                self._update_scrub()
                # Reopen pipe at start for next play
                self.after(100, self._open_pipe_at, self.clip.start)
                return
        else:
            # Buffer empty — pipe may still be reading, wait briefly
            pass

        interval = max(1, int(1000 / self.FPS))
        self._after_id = self.after(interval, self._play_loop)

    # ── Seeking ──────────────────────────────────────────────────────────── #

    def _seek(self, delta: float):
        was_playing = self._playing
        if self._playing:
            self._playing = False
            self._play_btn.configure(text="▶  Play")
            if self._after_id:
                self.after_cancel(self._after_id)
                self._after_id = None

        self._pos = max(self.clip.start,
                        min(self._end - 0.1, self._pos + delta))
        self._update_scrub()
        self._set_msg("⏳ Seeking…")
        self._open_pipe_at(self._pos)

        if was_playing:
            # Resume after pipe opens
            self.after(600, lambda: (
                self._toggle_play() if not self._playing and self.winfo_exists() else None
            ))

    def _on_scrub(self, val):
        """Scrub bar dragged — seek to that position."""
        try:
            offset   = float(val)
            new_pos  = max(self.clip.start,
                           min(self._end - 0.1, self.clip.start + offset))
            if abs(new_pos - self._pos) < 0.08:   # ignore tiny movements
                return
            self._pos = new_pos
            self._update_time_label()
            if not self._playing:
                self._set_msg("⏳ Seeking…")
                self._open_pipe_at(self._pos)
        except ValueError:
            pass

    def _update_scrub(self):
        offset = max(0.0, self._pos - self.clip.start)
        try:
            self._pos_var.set(min(offset, self._duration))
        except Exception:
            pass
        self._update_time_label()

    def _update_time_label(self):
        def fmt(s):
            s = max(0.0, s)
            return f"{int(s)//60}:{int(s)%60:02d}"
        elapsed  = max(0.0, self._pos - self.clip.start)
        try:
            self._time_lbl.configure(
                text=f"{fmt(elapsed)}  /  {fmt(self._duration)}")
        except Exception:
            pass

    # ── Cleanup ──────────────────────────────────────────────────────────── #

    def _do_export(self):
        self._close()
        app = self.master
        while app and not hasattr(app, "_export_clip"):
            app = getattr(app, "master", None)
        if app:
            app._export_clip(self.clip)

    def _close(self):
        self._playing = False
        if self._after_id:
            try: self.after_cancel(self._after_id)
            except: pass
        self._stop_reader.set()
        threading.Thread(target=self._kill_pipe, daemon=True).start()
        try:
            self.destroy()
        except Exception:
            pass



# ═══════════════════════════════════════════════════════════════════════════ #
#  Processing Modal  (Opus-style real-time progress dialog)                   #
# ═══════════════════════════════════════════════════════════════════════════ #

class ProcessingModal(tk.Toplevel):
    """Real-time processing dialog shown during transcription + clip detection."""

    def __init__(self, root, title: str = "Processing your video..."):
        super().__init__(root)
        self.root_app   = root
        self.title("ClipCraft AI — Processing")
        self.configure(bg=COLORS["bg_primary"])
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", lambda: None)

        # transient() keeps the modal attached to the parent window —
        # it minimizes/restores with it and never floats over other apps.
        # This is the correct approach vs -topmost which breaks alt-tab.
        self.transient(root)

        self._start_time = __import__("time").time()
        self._cancelled  = False
        self._cancel_cb  = None
        self._alive      = True   # set False before destroy to stop in-flight callbacks

        # Center on screen so it never overlaps the right panel
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w, h = 640, 480
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")

        self._build(title)

    def _build(self, title: str):
        # Header
        hdr = tk.Frame(self, bg=COLORS["bg_surface"], padx=20, pady=14)
        hdr.pack(fill="x")
        tk.Label(hdr, text=title, font=FONTS["h2"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"]).pack(anchor="w")
        tk.Label(hdr, text="ClipCraft is working — you'll be notified when clips are ready.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"]).pack(anchor="w", pady=(2,0))
        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x")

        # Log area (dark terminal style)
        log_outer = tk.Frame(self, bg="#080810")
        log_outer.pack(fill="both", expand=True)
        self._log_canvas = tk.Canvas(log_outer, bg="#080810", highlightthickness=0)
        sb = tk.Scrollbar(log_outer, orient="vertical", command=self._log_canvas.yview)
        self._log_inner = tk.Frame(self._log_canvas, bg="#080810")
        self._log_inner.bind("<Configure>",
            lambda e: self._log_canvas.configure(
                scrollregion=self._log_canvas.bbox("all")))
        self._log_canvas.create_window((0, 0), window=self._log_inner, anchor="nw")
        self._log_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._log_canvas.pack(fill="both", expand=True)

        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x")

        # Progress section
        prog_f = tk.Frame(self, bg=COLORS["bg_surface"], padx=20, pady=10)
        prog_f.pack(fill="x")
        self._pct_var = tk.DoubleVar(value=0)
        ttk.Progressbar(prog_f, variable=self._pct_var,
                        maximum=100).pack(fill="x", pady=(0, 6))

        bot = tk.Frame(prog_f, bg=COLORS["bg_surface"])
        bot.pack(fill="x")
        self._status_lbl = tk.Label(bot, text="Initializing...",
                                    font=FONTS["small"], bg=COLORS["bg_surface"],
                                    fg=COLORS["accent_light"])
        self._status_lbl.pack(side="left")
        self._pct_lbl = tk.Label(bot, text="0%",
                                 font=("Segoe UI", 11, "bold"),
                                 bg=COLORS["bg_surface"], fg=COLORS["accent"])
        self._pct_lbl.pack(side="right")
        self._cancel_btn = tk.Button(bot, text="Cancel",
                                     font=FONTS["small"],
                                     bg=COLORS["bg_card_hover"],
                                     fg=COLORS["text_muted"],
                                     relief="flat", bd=0, padx=10, pady=3,
                                     cursor="hand2", command=self._do_cancel)
        self._cancel_btn.pack(side="right", padx=(0, 12))

    def log(self, message: str, color: str = None, bold: bool = False):
        """Append a timestamped line to the log. No-ops if modal is destroyed."""
        if not self._alive:
            return
        import time as _t
        color = color or COLORS["text_secondary"]
        try:
            row = tk.Frame(self._log_inner, bg="#080810", padx=16, pady=2)
            row.pack(fill="x", anchor="w")
            elapsed = _t.time() - self._start_time
            tk.Label(row, text=f"{elapsed:5.1f}s",
                     font=("Consolas", 8), bg="#080810",
                     fg=COLORS["text_disabled"], width=6, anchor="e").pack(side="left", padx=(0,10))
            font = ("Consolas", 9, "bold") if bold else ("Consolas", 9)
            tk.Label(row, text=message, font=font,
                     bg="#080810", fg=color,
                     wraplength=460, justify="left", anchor="w").pack(side="left")
            self.after(10, lambda: self._log_canvas.yview_moveto(1.0)
                       if self._alive else None)
            self.update_idletasks()
        except Exception:
            pass

    def set_progress(self, pct: float, status: str = ""):
        if not self._alive:
            return
        try:
            pct_c = max(0.0, min(100.0, pct * 100 if pct <= 1.0 else pct))
            self._pct_var.set(pct_c)
            self._pct_lbl.configure(text=f"{pct_c:.0f}%")
            if status:
                self._status_lbl.configure(text=status)
            self.update_idletasks()
        except Exception:
            pass

    def set_cancel_callback(self, cb):
        self._cancel_cb = cb

    def _do_cancel(self):
        self._cancelled = True
        try:
            self._cancel_btn.configure(state="disabled", text="Cancelling...")
        except Exception:
            pass
        if self._cancel_cb:
            self._cancel_cb()
        # Mark dead immediately so any in-flight after() callbacks skip widget access
        self._alive = False
        self.after(350, self._safe_destroy)

    def finish(self, success: bool = True):
        if not self._alive:
            return
        if success:
            self.log("✅  All done!", color=COLORS["success"], bold=True)
            self.set_progress(1.0, "Complete!")
        self._alive = False
        self.after(900, self._safe_destroy)

    def _safe_destroy(self):
        self._alive = False
        try:
            self.destroy()
        except Exception:
            pass
        try:
            self.root_app.lift()
            self.root_app.focus_set()
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════════════════ #
#  Batch Queue Widget                                                          #
# ═══════════════════════════════════════════════════════════════════════════ #

class BatchQueueItem(tk.Frame):
    STATUS_COLORS = {
        "waiting":     COLORS["text_muted"],
        "processing":  COLORS["warning"],
        "done":        COLORS["success"],
        "error":       COLORS["danger"],
    }

    def __init__(self, parent, name: str, **kw):
        super().__init__(parent, bg=COLORS["bg_card"], pady=6, padx=8, **kw)
        self.name   = name
        self.status = "waiting"
        self._lbl   = tk.Label(self, text=f"⏳ {name}",
                               font=FONTS["small"], bg=COLORS["bg_card"],
                               fg=COLORS["text_muted"])
        self._lbl.pack(side="left", fill="x", expand=True)
        self._prog = ttk.Progressbar(self, length=80, maximum=100)
        self._prog.pack(side="right", padx=(8, 0))

    def set_status(self, status: str, pct: float = 0):
        self.status = status
        icons = {"waiting": "⏳", "processing": "⚙️", "done": "✅", "error": "❌"}
        icon  = icons.get(status, "")
        color = self.STATUS_COLORS.get(status, COLORS["text_muted"])
        self._lbl.configure(text=f"{icon} {self.name}", fg=color)
        self._prog["value"] = pct * 100


# ═══════════════════════════════════════════════════════════════════════════ #
#  Main Application                                                           #
# ═══════════════════════════════════════════════════════════════════════════ #

class ClipCraftApp(tk.Tk):

    # ── Init ────────────────────────────────────────────────────────────── #

    def __init__(self):
        super().__init__()
        # Hide window immediately to prevent half-drawn glitch on startup
        self.withdraw()

        self.title("ClipCraft AI  v2  —  Beat Opus. Go Local.")
        self.configure(bg=COLORS["bg_primary"])
        self.minsize(1000, 640)

        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "ClipCraftAI.v2")
        except Exception:
            pass

        try:
            self.state("zoomed")
        except Exception:
            self.geometry("1400x860")

        self.settings      = settings_manager.load()
        # Apply saved API key immediately
        ak = self.settings.get("anthropic_api_key", "")
        if ak:
            os.environ.setdefault("ANTHROPIC_API_KEY", ak)
        self.video_path    = None
        self.video_info    = {}
        self.transcript    = None
        self.clips         = []
        self.selected_clip = None
        self.clip_cards    = []
        self._busy         = False
        self._cancel       = threading.Event()
        self._batch_queue  = []
        self._broll_paths  = []
        self._current_hook = None

        # Plugin manager — load all plugins from plugins/ folder
        try:
            from plugins.plugin_manager import PluginManager
            self._plugins = PluginManager(app=self)
            self._plugins.load_all()
        except Exception:
            self._plugins = None

        try:
            self._build_ui()
        except Exception as e:
            import traceback
            traceback.print_exc()
            messagebox.showerror("Startup Error",
                f"ClipCraft failed to build the UI:\n\n{e}\n\nCheck the terminal for details.")
            self.destroy()
            return

        self._apply_ttk_style()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # Update plugin badge now that topbar exists
        self.after(200, self._update_plugin_badge)
        self.bind("<Control-o>",   lambda e: self._import_video())
        self.bind("<Control-s>",   lambda e: self._save_project())
        self.bind("<Control-e>",   lambda e: self._export_all())
        self.bind("<Control-f>",   lambda e: self.search_entry.focus_set())
        self.bind("<Control-t>",   lambda e: self._open_trim_editor())
        self.bind("<Control-r>",   lambda e: self._export_srt())
        self.bind("<Control-p>",   lambda e: self._play_selected())
        self.bind("<space>",       lambda e: self._play_selected())

    # ── UI Layout ────────────────────────────────────────────────────────── #

    def _build_ui(self):
        self._build_topbar()
        self._build_url_bar()
        self._build_statusbar()  # Must come BEFORE body — bottom panels must be packed first
        self._build_body()       # Body fills whatever vertical space remains

    def _build_topbar(self):
        bar = tk.Frame(self, bg="#070710", height=52)
        bar.pack(fill="x")
        bar.pack_propagate(False)

        # ── Logo mark ──────────────────────────────────────────────────────────
        logo_wrap = tk.Frame(bar, bg="#070710")
        logo_wrap.pack(side="left", padx=(18, 0), pady=0)

        # Gradient-like colored clip icon
        icon_c = tk.Canvas(logo_wrap, width=28, height=28,
                           bg="#070710", highlightthickness=0)
        icon_c.pack(side="left")
        icon_c.create_rectangle(0, 0, 28, 28, fill=COLORS["accent"],
                                 outline="", tags="bg")
        icon_c.create_polygon(8, 6, 22, 14, 8, 22, fill="white", outline="")

        tk.Label(logo_wrap, text="  ClipCraft",
                 font=("Segoe UI", 13, "bold"),
                 bg="#070710", fg="#FAFAFA").pack(side="left")
        tk.Label(logo_wrap, text=" AI",
                 font=("Segoe UI", 11, "bold"),
                 bg="#070710", fg=COLORS["accent_light"]).pack(side="left")

        # Plugin count badge
        self._plugin_badge = tk.Label(bar, text="",
                 font=FONTS["micro"], bg="#070710",
                 fg=COLORS["text_muted"], padx=4)
        self._plugin_badge.pack(side="left", padx=(12, 0))

        # ── Right controls ─────────────────────────────────────────────────────
        right = tk.Frame(bar, bg="#070710")
        right.pack(side="right", padx=16)

        # Primary CTA
        open_btn = tk.Button(right, text="+ Open Video",
                  font=("Segoe UI", 9, "bold"),
                  bg=COLORS["accent"], fg="white",
                  activebackground=COLORS["accent_hover"],
                  relief="flat", bd=0, padx=14, pady=6,
                  cursor="hand2",
                  command=self._import_video)
        open_btn.pack(side="right", padx=(6, 0))

        # Divider
        tk.Frame(right, bg=COLORS["border"], width=1, height=22).pack(
            side="right", padx=10, pady=15)

        # Icon buttons
        icon_btns = [
            ("⚙", "Settings",    self._open_settings),
            ("◈", "Brand",       self._open_brand),
            ("⬡", "Plugins",     self._open_plugins),
            ("↓", "Load",        self._load_project),
            ("↑", "Save",        self._save_project),
        ]
        for icon, tip, cmd in reversed(icon_btns):
            b = tk.Button(right, text=icon,
                          font=("Segoe UI", 11),
                          bg="#070710", fg=COLORS["text_secondary"],
                          activebackground=COLORS["bg_card"],
                          activeforeground=COLORS["text_primary"],
                          relief="flat", bd=0, padx=8, pady=4,
                          cursor="hand2", command=cmd)
            b.pack(side="right", padx=1)

        # ── Bottom separator ───────────────────────────────────────────────────
        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x")

    def _build_url_bar(self):
        bar = tk.Frame(self, bg="#0D0D18", height=48)
        bar.pack(fill="x")
        bar.pack_propagate(False)

        inner = tk.Frame(bar, bg="#0D0D18")
        inner.pack(fill="both", expand=True, padx=14, pady=7)

        # ── Cancel button (rightmost, shown only while downloading) ──────────
        self.cancel_dl_btn = tk.Button(inner, text="✕",
                      font=("Segoe UI", 9, "bold"),
                      bg=COLORS["danger_dim"], fg=COLORS["danger"],
                      activebackground=COLORS["danger"],
                      activeforeground="white",
                      relief="flat", bd=0, padx=8, pady=3,
                      state="disabled", cursor="hand2",
                      command=self._cancel_download)
        self.cancel_dl_btn.pack(side="right", padx=(4, 0))

        # ── Go / Download button ──────────────────────────────────────────────
        self.dl_btn = tk.Button(inner, text="  ⬇  Go  ",
                      font=("Segoe UI", 9, "bold"),
                      bg=COLORS["accent"], fg="white",
                      activebackground=COLORS["accent_hover"],
                      relief="flat", bd=0, padx=10, pady=3,
                      cursor="hand2", command=self._download_url)
        self.dl_btn.pack(side="right", padx=(6, 4))

        # ── URL input (fills remaining space) ────────────────────────────────
        entry_wrap = tk.Frame(inner, bg=COLORS["bg_input"],
                              highlightbackground=COLORS["border"],
                              highlightcolor=COLORS["border_focus"],
                              highlightthickness=1)
        entry_wrap.pack(side="left", fill="both", expand=True)

        self.url_var   = tk.StringVar()
        self.url_entry = tk.Entry(
            entry_wrap, textvariable=self.url_var,
            font=("Segoe UI", 9),
            bg=COLORS["bg_input"], fg=COLORS["text_muted"],
            insertbackground=COLORS["accent_light"],
            relief="flat", bd=7,
        )
        self._url_placeholder = "Paste a YouTube, TikTok, Instagram, TikTok or any video link — then press Go or Enter"
        self.url_entry.insert(0, self._url_placeholder)
        self.url_entry.pack(fill="both", expand=True)

        # Bindings — NO auto-trigger on paste, user must press Enter or Go
        self.url_entry.bind("<FocusIn>",  self._url_focus_in)
        self.url_entry.bind("<FocusOut>", self._url_focus_out)
        self.url_entry.bind("<Return>",   lambda e: self._download_url())
        # Ctrl+V just pastes — no auto-start
        self.url_entry.bind("<FocusIn>",
            lambda e: (self._url_focus_in(e),
                       entry_wrap.configure(highlightbackground=COLORS["border_focus"])))
        self.url_entry.bind("<FocusOut>",
            lambda e: (self._url_focus_out(e),
                       entry_wrap.configure(highlightbackground=COLORS["border"])))

        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x")

    def _build_body(self):
        body = tk.Frame(self, bg=COLORS["bg_primary"])
        body.pack(fill="both", expand=True)

        # PanedWindow gives bulletproof 3-panel layout that works at any window
        # size — unlike pack() ordering tricks which break on smaller displays.
        paned = tk.PanedWindow(body, orient="horizontal",
                               bg=COLORS["border"], sashwidth=3,
                               sashrelief="flat", handlesize=0,
                               opaqueresize=True)
        paned.pack(fill="both", expand=True)

        # LEFT — clip list
        left = tk.Frame(paned, bg=COLORS["bg_surface"])
        paned.add(left, minsize=240, width=340, sticky="nsew")
        left.pack_propagate(False)
        self._build_clip_panel(left)

        # CENTER — preview + timeline
        center = tk.Frame(paned, bg=COLORS["bg_primary"])
        paned.add(center, minsize=300, sticky="nsew")
        self._build_center(center)

        # RIGHT — export / batch
        right = tk.Frame(paned, bg=COLORS["bg_surface"])
        paned.add(right, minsize=220, width=290, sticky="nsew")
        right.pack_propagate(False)
        self._build_right_panel(right)

    def _build_clip_panel(self, parent):
        # ── Header ───────────────────────────────────────────────────────
        hdr = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, pady=12)
        hdr.pack(fill="x")

        left_hdr = tk.Frame(hdr, bg=COLORS["bg_surface"])
        left_hdr.pack(side="left", fill="x", expand=True)
        tk.Label(left_hdr, text="AI Clips", font=FONTS["h2"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"]).pack(side="left")

        self.clip_count_lbl = tk.Label(hdr, text="",
                 font=("Segoe UI", 8, "bold"),
                 bg=COLORS["accent_subtle"], fg=COLORS["accent_light"],
                 padx=6, pady=2)
        self.clip_count_lbl.pack(side="right")

        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")

        # ── Search bar ───────────────────────────────────────────────────
        sbar = tk.Frame(parent, bg=COLORS["bg_surface"], padx=10, pady=8)
        sbar.pack(fill="x")

        search_wrap = tk.Frame(sbar, bg=COLORS["bg_input"],
                               highlightbackground=COLORS["border"],
                               highlightthickness=1)
        search_wrap.pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Label(search_wrap, text="🔍", font=("Segoe UI", 9),
                 bg=COLORS["bg_input"], fg=COLORS["text_muted"]).pack(side="left", padx=(6, 0))

        self.search_var   = tk.StringVar()
        self.search_entry = tk.Entry(
            search_wrap, textvariable=self.search_var,
            font=FONTS["small"], bg=COLORS["bg_input"],
            fg=COLORS["text_primary"], relief="flat", bd=4,
            insertbackground=COLORS["accent_light"],
        )
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<Return>", lambda e: self._search_clips())
        self.search_entry.bind("<FocusIn>",
            lambda e: search_wrap.configure(highlightbackground=COLORS["border_focus"]))
        self.search_entry.bind("<FocusOut>",
            lambda e: search_wrap.configure(highlightbackground=COLORS["border"]))

        tk.Button(sbar, text="Go", font=("Segoe UI", 8, "bold"),
                  bg=COLORS["accent"], fg="white", relief="flat", bd=0,
                  padx=10, pady=4, cursor="hand2",
                  activebackground=COLORS["accent_hover"],
                  command=self._search_clips).pack(side="right")

        # ── Duration selector ────────────────────────────────────────────
        dur_frame = tk.Frame(parent, bg=COLORS["bg_surface"], padx=10, pady=4)
        dur_frame.pack(fill="x")

        tk.Label(dur_frame, text="Clip length", font=FONTS["micro"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(anchor="w", pady=(0,4))

        btns_frame = tk.Frame(dur_frame, bg=COLORS["bg_surface"])
        btns_frame.pack(fill="x")
        self.dur_var = tk.StringVar(value="60s")

        for d in ["15s", "30s", "60s", "90s"]:
            tk.Radiobutton(
                btns_frame, text=d, variable=self.dur_var, value=d,
                font=("Segoe UI", 9, "bold"),
                bg=COLORS["bg_surface"], fg=COLORS["text_secondary"],
                selectcolor=COLORS["accent_subtle"],
                activebackground=COLORS["bg_surface"],
                activeforeground=COLORS["accent_light"],
                indicatoron=False,
                padx=10, pady=4, relief="flat", bd=0,
                cursor="hand2",
                command=self._reanalyze
            ).pack(side="left", padx=(0, 3))

        # ── AI metadata toggle ───────────────────────────────────────────
        ai_row = tk.Frame(parent, bg=COLORS["bg_surface"], padx=10, pady=4)
        ai_row.pack(fill="x")
        self.ai_meta_var = tk.BooleanVar(
            value=self.settings.get("use_ai_metadata", False))
        tk.Checkbutton(
            ai_row, text="✨ Claude AI titles & descriptions",
            variable=self.ai_meta_var,
            font=FONTS["small"],
            bg=COLORS["bg_surface"],
            fg=COLORS["accent_light"],
            selectcolor=COLORS["accent_subtle"],
            activebackground=COLORS["bg_surface"],
            activeforeground=COLORS["accent_light"],
        ).pack(side="left")

        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")

        # ── Scrollable clip list ─────────────────────────────────────────
        container = tk.Frame(parent, bg=COLORS["bg_surface"])
        container.pack(fill="both", expand=True)

        self._clip_canvas = tk.Canvas(container, bg=COLORS["bg_surface"],
                                      highlightthickness=0, bd=0)
        sb = tk.Scrollbar(container, orient="vertical",
                          command=self._clip_canvas.yview,
                          troughcolor=COLORS["bg_card"],
                          bg=COLORS["border"])
        self.clip_frame = tk.Frame(self._clip_canvas, bg=COLORS["bg_surface"])
        self.clip_frame.bind("<Configure>",
            lambda e: self._clip_canvas.configure(
                scrollregion=self._clip_canvas.bbox("all")))
        self._clip_canvas.create_window((0,0), window=self.clip_frame, anchor="nw")
        self._clip_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._clip_canvas.pack(fill="both", expand=True)
        self._clip_canvas.bind("<MouseWheel>",
            lambda e: self._clip_canvas.yview_scroll(-1*(e.delta//120), "units"))

        # Empty state — centered in the scrollable area
        self._empty_lbl = tk.Frame(self.clip_frame, bg=COLORS["bg_surface"])
        self._empty_lbl.pack(fill="x", expand=True, pady=60, padx=20)

        tk.Label(self._empty_lbl,
                 text="⚡",
                 font=("Segoe UI", 32),
                 bg=COLORS["bg_surface"],
                 fg=COLORS["accent"]).pack(anchor="center")

        tk.Label(self._empty_lbl,
                 text="Open a video to get started",
                 font=FONTS["h3"],
                 bg=COLORS["bg_surface"],
                 fg=COLORS["text_primary"],
                 justify="center").pack(anchor="center", pady=(6, 0))

        tk.Label(self._empty_lbl,
                 text="ClipCraft will automatically\nfind your best viral moments",
                 font=FONTS["small"],
                 bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"],
                 justify="center").pack(anchor="center", pady=(4, 0))

        # ── Bottom action bar ────────────────────────────────────────────
        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")

        # ── ClipAnything mode toggle ─────────────────────────────────────
        mode_bar = tk.Frame(parent, bg=COLORS["bg_card"], padx=10, pady=8)
        mode_bar.pack(fill="x")

        tk.Label(mode_bar, text="Mode:", font=FONTS["micro"],
                 bg=COLORS["bg_card"], fg=COLORS["text_muted"]).pack(side="left")

        self._clip_mode = tk.StringVar(value="speech")

        for val, label, tip in [
            ("speech",  "🎙 Speech",  "Transcription-based — best for talking-head, podcast, interview"),
            ("visual",  "👁 Visual",  "ClipAnything — works on ANY video: sports, cooking, travel, gaming"),
            ("both",    "⚡ Both",    "Combine speech + visual scores for maximum coverage"),
        ]:
            rb = tk.Radiobutton(
                mode_bar, text=label, variable=self._clip_mode, value=val,
                font=("Segoe UI", 8, "bold"),
                bg=COLORS["bg_card"], fg=COLORS["text_muted"],
                selectcolor=COLORS["accent_subtle"],
                activebackground=COLORS["bg_card"],
                activeforeground=COLORS["accent_light"],
                indicatoron=False, padx=8, pady=3,
                relief="flat", bd=0, cursor="hand2",
            )
            rb.pack(side="left", padx=(4, 0))

        # ── Prompt bar ───────────────────────────────────────────────────
        prompt_bar = tk.Frame(parent, bg=COLORS["bg_card"], padx=10, pady=(0, 8))
        prompt_bar.pack(fill="x")

        tk.Label(prompt_bar, text="✦ Prompt (optional):", font=FONTS["micro"],
                 bg=COLORS["bg_card"], fg=COLORS["text_muted"]).pack(anchor="w", pady=(0, 3))

        prompt_wrap = tk.Frame(prompt_bar, bg=COLORS["bg_input"],
                               highlightbackground=COLORS["border"],
                               highlightthickness=1)
        prompt_wrap.pack(fill="x")

        self._prompt_var = tk.StringVar()
        prompt_entry = tk.Entry(
            prompt_wrap, textvariable=self._prompt_var,
            font=("Segoe UI", 8),
            bg=COLORS["bg_input"], fg=COLORS["text_muted"],
            insertbackground=COLORS["accent_light"],
            relief="flat", bd=5)
        prompt_entry.insert(0, 'e.g. "Find the scoring moments" or "Best reactions"')
        prompt_entry.pack(fill="x", expand=True)
        prompt_entry.bind("<FocusIn>",
            lambda e: (prompt_entry.delete(0, "end"),
                       prompt_entry.configure(fg=COLORS["text_primary"]))
            if prompt_entry.get().startswith('e.g.') else None)
        prompt_entry.bind("<FocusIn>",
            lambda e: prompt_wrap.configure(highlightbackground=COLORS["border_focus"]))
        prompt_entry.bind("<FocusOut>",
            lambda e: prompt_wrap.configure(highlightbackground=COLORS["border"]))

        self._prompt_entry = prompt_entry

        # Quick prompt chips
        chips_frame = tk.Frame(parent, bg=COLORS["bg_card"], padx=10, pady=(0, 6))
        chips_frame.pack(fill="x")

        for chip in ["🏆 Best moments", "😂 Funny", "⚽ Goals/Scores", "😮 Reactions", "🔥 Viral"]:
            kw = chip.split(" ", 1)[1] if " " in chip else chip
            tk.Button(chips_frame, text=chip,
                      font=("Segoe UI", 7), bg=COLORS["bg_card_hover"],
                      fg=COLORS["text_muted"], relief="flat", bd=0,
                      padx=6, pady=2, cursor="hand2",
                      activebackground=COLORS["accent_subtle"],
                      command=lambda k=kw: (
                          self._prompt_var.set(k),
                          self._prompt_entry.delete(0, "end"),
                          self._prompt_entry.insert(0, k),
                          self._prompt_entry.configure(fg=COLORS["text_primary"])
                      )).pack(side="left", padx=(0, 3))

        # ── Action buttons ───────────────────────────────────────────────
        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")
        bot = tk.Frame(parent, bg=COLORS["bg_surface"], padx=10, pady=8)
        bot.pack(fill="x")

        self.transcribe_btn = self._make_btn(
            bot, "🎙 Transcribe", self._run_transcription, disabled=True)
        self.transcribe_btn.pack(side="left", padx=(0, 6))

        self.analyze_btn = self._make_btn(
            bot, "🔍 Find Clips", self._run_analysis, accent=True, disabled=True)
        self.analyze_btn.pack(side="left")

        self.ai_btn = self._make_btn(
            bot, "✨ AI Write", self._run_ai_metadata, disabled=True)
        self.ai_btn.pack(side="right")

    def _build_center(self, parent):
        # Preview canvas
        prev_wrap = tk.Frame(parent, bg=COLORS["bg_primary"], padx=14, pady=14)
        prev_wrap.pack(fill="both", expand=True)

        self.preview_canvas = tk.Canvas(
            prev_wrap, bg="#0A0A10",
            highlightthickness=1, highlightbackground=COLORS["border"],
            cursor="hand2"
        )
        self.preview_canvas.pack(fill="both", expand=True)
        self._drop_tag = self.preview_canvas.create_text(
            0, 0,
            text=(
                "⚡  ClipCraft AI\n\n"
                "Click here to open a video\n"
                "— or —\n"
                "Paste a URL in the bar above\n"
                "— or —\n"
                "📂 Open Video  (Ctrl+O)"
            ),
            font=("Segoe UI", 15), fill=COLORS["text_muted"],
            justify="center"
        )
        self.preview_canvas.bind("<Configure>", self._center_drop_text)
        self.preview_canvas.bind("<Button-1>",
            lambda e: self._import_video() if not self.video_path else None)

        # ── Timeline bar ─────────────────────────────────────────────────────
        tl_frame = tk.Frame(parent, bg=COLORS["bg_surface"], height=48)
        tl_frame.pack(fill="x")
        tl_frame.pack_propagate(False)

        self.timeline_canvas = tk.Canvas(
            tl_frame, bg=COLORS["bg_card"],
            highlightthickness=0, height=48, cursor="crosshair"
        )
        self.timeline_canvas.pack(fill="both", expand=True, padx=14, pady=4)
        self.timeline_canvas.bind("<Configure>", self._draw_timeline)

        # ── Info bar with action buttons ─────────────────────────────────────
        info_bar = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, height=42)
        info_bar.pack(fill="x", side="bottom")
        info_bar.pack_propagate(False)

        self.info_lbl = tk.Label(
            info_bar, text="No video loaded — Ctrl+O to open",
            font=FONTS["small"], bg=COLORS["bg_surface"],
            fg=COLORS["text_muted"]
        )
        self.info_lbl.pack(side="left", pady=10)

        # Right-side action buttons
        self._transcript_btn = tk.Button(
            info_bar, text="📄 Transcript", font=FONTS["small"],
            bg=COLORS["bg_card_hover"], fg=COLORS["text_secondary"],
            relief="flat", bd=0, padx=8, pady=4, cursor="hand2",
            state="disabled", command=self._open_transcript
        )
        self._transcript_btn.pack(side="right", padx=(4, 0))

        self._play_btn = tk.Button(
            info_bar, text="▶ Preview Clip", font=FONTS["small"],
            bg=COLORS["accent"], fg="white",
            activebackground=COLORS["accent_hover"],
            relief="flat", bd=0, padx=8, pady=4, cursor="hand2",
            state="disabled", command=self._play_selected
        )
        self._play_btn.pack(side="right", padx=(4, 0))

        self.clip_detail_lbl = tk.Label(
            info_bar, text="",
            font=FONTS["small"], bg=COLORS["bg_surface"],
            fg=COLORS["accent_light"]
        )
        self.clip_detail_lbl.pack(side="right", padx=8)

    def _build_right_panel(self, parent):
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True, padx=0, pady=0)
        self.right_tabs = nb

        exp_tab     = tk.Frame(nb, bg=COLORS["bg_surface"])
        tools_tab   = tk.Frame(nb, bg=COLORS["bg_surface"])
        batch_tab   = tk.Frame(nb, bg=COLORS["bg_surface"])
        publish_tab = tk.Frame(nb, bg=COLORS["bg_surface"])

        nb.add(exp_tab,     text="  Export  ")
        nb.add(tools_tab,   text="  AI Tools  ")
        nb.add(publish_tab, text="  🚀 Publish  ")
        nb.add(batch_tab,   text="  Queue  ")

        self._build_export_tab(exp_tab)
        self._build_tools_tab(tools_tab)
        self._build_publish_tab(publish_tab)
        self._build_batch_tab(batch_tab)

    def _build_export_tab(self, parent):
        form = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, pady=10)
        form.pack(fill="x")

        # ── Quick platform buttons ────────────────────────────────────────────
        self._lbl(form, "Platform")
        quick = tk.Frame(form, bg=COLORS["bg_surface"])
        quick.pack(fill="x", pady=(0, 4))

        platforms = [
            ("TikTok",   "TikTok (9:16)",     "#ff0050"),
            ("Shorts",   "YouTube (9:16)",     "#cc0000"),
            ("Reels",    "Instagram (4:5)",    "#c13584"),
            ("Twitter",  "Twitter (1:1)",      "#1da1f2"),
            ("YouTube",  "YouTube (16:9)",     "#cc0000"),
        ]
        self.aspect_var = tk.StringVar(value=self.settings.get("aspect", "TikTok (9:16)"))

        for name, aspect_val, btn_color in platforms:
            btn = tk.Button(
                quick, text=name, font=FONTS["micro"],
                bg=btn_color, fg="white",
                activebackground=btn_color,
                relief="flat", bd=0, padx=6, pady=4,
                cursor="hand2",
                command=lambda v=aspect_val: self.aspect_var.set(v)
            )
            btn.pack(side="left", padx=(0, 3))

        # Show currently selected aspect + full dropdown for all presets
        sel_row = tk.Frame(form, bg=COLORS["bg_surface"])
        sel_row.pack(fill="x", pady=(0, 8))
        tk.Label(sel_row, text="Format:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(side="left")
        all_aspects = list(vp().ASPECT_PRESETS.keys())
        self._dropdown(sel_row, self.aspect_var, all_aspects).pack(
            side="left", fill="x", expand=True, padx=(6, 0))

        # Quality
        self._lbl(form, "Quality")
        self.quality_var = tk.StringVar(value=self.settings.get("quality","Standard (1080p)"))
        quals = list(vp().QUALITY_PRESETS.keys())
        self._dropdown(form, self.quality_var, quals).pack(fill="x", pady=(0,8))

        # Caption style
        self._lbl(form, "Caption Style")
        self.caption_var = tk.StringVar(value=self.settings.get("caption_style","Opus Bold"))
        styles = list(vp().CAPTION_STYLES.keys())
        self._dropdown(form, self.caption_var, styles).pack(fill="x", pady=(0,8))

        # Options row
        opts = tk.Frame(form, bg=COLORS["bg_surface"])
        opts.pack(fill="x", pady=(0, 8))

        self.burn_captions_var = tk.BooleanVar(
            value=self.settings.get("burn_captions", True))
        tk.Checkbutton(opts, text="🎬 Animated Captions",
                       variable=self.burn_captions_var,
                       font=FONTS["small"], bg=COLORS["bg_surface"],
                       fg=COLORS["text_secondary"], selectcolor=COLORS["bg_card"],
                       activebackground=COLORS["bg_surface"]
                       ).pack(anchor="w")

        self.face_track_var = tk.BooleanVar(
            value=self.settings.get("use_face_tracking", True))
        tk.Checkbutton(opts, text="👤 Smart Face Reframe",
                       variable=self.face_track_var,
                       font=FONTS["small"], bg=COLORS["bg_surface"],
                       fg=COLORS["text_secondary"], selectcolor=COLORS["bg_card"],
                       activebackground=COLORS["bg_surface"]
                       ).pack(anchor="w")

        # Output folder
        self._lbl(form, "Output Folder")
        out_row = tk.Frame(form, bg=COLORS["bg_surface"])
        out_row.pack(fill="x", pady=(0, 10))
        self.out_dir_var = tk.StringVar(value=self.settings.get(
            "output_dir", str(Path.home() / "ClipCraft Exports")))
        tk.Entry(out_row, textvariable=self.out_dir_var,
                 font=FONTS["small"], bg=COLORS["bg_input"],
                 fg=COLORS["text_primary"], relief="flat",
                 insertbackground="white").pack(side="left", fill="x", expand=True)
        tk.Button(out_row, text="…", font=FONTS["small"],
                  bg=COLORS["bg_card_hover"], fg=COLORS["text_primary"],
                  relief="flat", bd=0, padx=6, cursor="hand2",
                  command=self._choose_dir).pack(side="right", padx=(4, 0))

        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x", padx=14)

        # Export buttons
        btn_wrap = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, pady=10)
        btn_wrap.pack(fill="x")

        self.export_one_btn = self._make_btn(
            btn_wrap, "⬇ Export Selected Clip", self._export_selected,
            accent=True, disabled=True)
        self.export_one_btn.pack(fill="x", pady=(0, 4))

        self.export_all_btn = self._make_btn(
            btn_wrap, "⬇ Export All Clips", self._export_all,
            disabled=True)
        self.export_all_btn.pack(fill="x", pady=(0, 4))

        # Secondary actions row
        sec_row = tk.Frame(btn_wrap, bg=COLORS["bg_surface"])
        sec_row.pack(fill="x", pady=(0, 4))
        self._make_btn(sec_row, "✂ Trim",  self._open_trim_editor).pack(side="left", fill="x", expand=True, padx=(0,3))
        self._make_btn(sec_row, "📄 SRT",  self._export_srt).pack(side="left", fill="x", expand=True, padx=(0,3))
        self._make_btn(sec_row, "📊 CSV",  self._export_metadata_csv).pack(side="left", fill="x", expand=True, padx=(0,3))
        self._make_btn(sec_row, "❓ Why?", self._show_why_this_clip).pack(side="left", fill="x", expand=True)

        # Progress
        self.exp_pct_var = tk.DoubleVar(value=0)
        ttk.Progressbar(parent, variable=self.exp_pct_var,
                         maximum=100).pack(fill="x", padx=14)
        self.exp_status = tk.Label(
            parent, text="", font=FONTS["small"],
            bg=COLORS["bg_surface"], fg=COLORS["text_muted"])
        self.exp_status.pack(pady=4)

    def _build_tools_tab(self, parent):
        """AI Tools tab — Enhance Speech, AI Hook, B-Roll."""

        def section(title, icon):
            f = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, pady=10)
            f.pack(fill="x")
            tk.Label(f, text=f"{icon}  {title}", font=FONTS["h3"],
                     bg=COLORS["bg_surface"], fg=COLORS["text_primary"]).pack(anchor="w")
            tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x", padx=14)
            body = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, pady=8)
            body.pack(fill="x")
            return body

        # ── Enhance Speech ────────────────────────────────────────────────
        s1 = section("Enhance Speech", "🔊")
        tk.Label(s1, text="Remove background noise, normalize\nvolume to streaming standard (-14 LUFS).",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")

        nr_row = tk.Frame(s1, bg=COLORS["bg_surface"])
        nr_row.pack(fill="x", pady=(6, 0))
        tk.Label(nr_row, text="Noise reduction:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_secondary"]).pack(side="left")
        self._speech_nr_var = tk.DoubleVar(value=0.25)
        tk.Scale(nr_row, variable=self._speech_nr_var,
                 from_=0.0, to=1.0, resolution=0.05, orient="horizontal",
                 bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                 troughcolor=COLORS["border"], highlightthickness=0,
                 length=120).pack(side="left", padx=6)

        self._speech_normalize_var = tk.BooleanVar(value=True)
        tk.Checkbutton(s1, text="Normalize loudness",
                       variable=self._speech_normalize_var,
                       font=FONTS["small"], bg=COLORS["bg_surface"],
                       fg=COLORS["text_secondary"], selectcolor=COLORS["bg_card"],
                       activebackground=COLORS["bg_surface"]).pack(anchor="w", pady=(4, 0))

        self.enhance_btn = self._make_btn(
            s1, "🔊 Enhance Speech", self._run_enhance_speech, disabled=True)
        self.enhance_btn.pack(fill="x", pady=(8, 0))

        self._enhance_status = tk.Label(s1, text="", font=FONTS["small"],
                                        bg=COLORS["bg_surface"], fg=COLORS["text_muted"])
        self._enhance_status.pack(anchor="w")

        # ── AI Hook ───────────────────────────────────────────────────────
        s2 = section("AI Hook", "🎣")
        tk.Label(s2, text="Find the single most attention-grabbing\nmoment to use as your video opener.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")

        self._hook_result_lbl = tk.Label(
            s2, text="Transcribe a video to detect the hook.",
            font=FONTS["small"], bg=COLORS["bg_card"],
            fg=COLORS["accent_light"], wraplength=240, justify="left",
            padx=8, pady=6)
        self._hook_result_lbl.pack(fill="x", pady=(6, 0))

        hook_btns = tk.Frame(s2, bg=COLORS["bg_surface"])
        hook_btns.pack(fill="x", pady=(6, 0))
        self.find_hook_btn = self._make_btn(
            hook_btns, "🎣 Find Hook", self._find_ai_hook, disabled=True)
        self.find_hook_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.export_hook_btn = self._make_btn(
            hook_btns, "⬇ Export Hook", self._export_hook, disabled=True)
        self.export_hook_btn.pack(side="left", fill="x", expand=True)

        # ── B-Roll ────────────────────────────────────────────────────────
        s3 = section("B-Roll Overlay", "🎞")
        tk.Label(s3, text="Drop B-roll clips to overlay onto your\nexported clips at specified time ranges.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")

        self._broll_paths = []
        self._broll_list_var = tk.StringVar(value="No B-roll clips added")
        tk.Label(s3, textvariable=self._broll_list_var, font=FONTS["small"],
                 bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
                 wraplength=240, justify="left", padx=8, pady=4).pack(fill="x", pady=(6, 0))

        br_btns = tk.Frame(s3, bg=COLORS["bg_surface"])
        br_btns.pack(fill="x", pady=(6, 0))
        self._make_btn(br_btns, "+ Add B-Roll", self._add_broll).pack(
            side="left", fill="x", expand=True, padx=(0, 4))
        self._make_btn(br_btns, "Clear", self._clear_broll).pack(
            side="left", fill="x", expand=True)

        self._make_btn(s3, "🎞 Apply B-Roll to Export",
                       self._apply_broll, disabled=False).pack(fill="x", pady=(6, 0))

        # ── Hook Text Overlay ─────────────────────────────────────────────
        s4 = section("Hook Text Overlay", "📣")
        tk.Label(s4, text="Burn your AI hook as large text\nonto the first 3 seconds of the clip.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")

        hook_style_var = tk.StringVar(value="bold_white")
        style_row = tk.Frame(s4, bg=COLORS["bg_surface"])
        style_row.pack(fill="x", pady=(6, 0))
        tk.Label(style_row, text="Style:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_secondary"]).pack(side="left")
        for sv, sl in [("bold_white","White"),("neon_yellow","Neon"),
                       ("fire_red","Fire"),("clean_minimal","Clean")]:
            tk.Radiobutton(style_row, text=sl, variable=hook_style_var, value=sv,
                           font=FONTS["micro"], bg=COLORS["bg_surface"],
                           fg=COLORS["text_secondary"], selectcolor=COLORS["bg_card"],
                           activebackground=COLORS["bg_surface"]).pack(side="left", padx=3)

        self._hook_style_var = hook_style_var
        self._make_btn(s4, "📣 Burn Hook Text to Clip",
                       self._burn_hook_overlay).pack(fill="x", pady=(6, 0))

        # ── Speed Ramp ────────────────────────────────────────────────────
        s5 = section("Speed Ramp", "⏩")
        tk.Label(s5, text="Change the playback speed of the selected clip.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")

        speed_row = tk.Frame(s5, bg=COLORS["bg_surface"])
        speed_row.pack(fill="x", pady=(6, 0))
        self._speed_var = tk.DoubleVar(value=1.0)
        tk.Scale(speed_row, variable=self._speed_var, from_=0.25, to=3.0,
                 resolution=0.25, orient="horizontal", length=160,
                 bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                 troughcolor=COLORS["border"], highlightthickness=0
                 ).pack(side="left")
        speed_labels = {"0.25":"0.25x","0.5":"0.5x","0.75":"0.75x",
                        "1.0":"1x","1.5":"1.5x","2.0":"2x","3.0":"3x"}
        self._speed_lbl = tk.Label(speed_row, text="1x", font=FONTS["small"],
                                   bg=COLORS["bg_surface"], fg=COLORS["accent_light"],
                                   width=5)
        self._speed_lbl.pack(side="left", padx=6)
        def update_speed_lbl(*_):
            v = self._speed_var.get()
            self._speed_lbl.configure(
                text=f"{v:.2f}x".rstrip('0').rstrip('.') + 'x')
        self._speed_var.trace_add("write", update_speed_lbl)

        self._make_btn(s5, "⏩ Apply Speed Ramp",
                       self._run_speed_ramp).pack(fill="x", pady=(6, 0))

        # ── Thumbnail Generator ───────────────────────────────────────────
        s6 = section("Thumbnail Generator", "🖼")
        tk.Label(s6, text="Generate a YouTube-style thumbnail\nfor the selected clip with title text.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")

        self._thumb_title_var = tk.StringVar()
        tk.Entry(s6, textvariable=self._thumb_title_var, font=FONTS["small"],
                 bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                 relief="flat", insertbackground="white",
                 ).pack(fill="x", pady=(6, 0))
        tk.Label(s6, text="Leave blank to use AI title if available",
                 font=FONTS["micro"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_disabled"]).pack(anchor="w")
        self._make_btn(s6, "🖼 Generate Thumbnail",
                       self._generate_thumbnail).pack(fill="x", pady=(6, 0))

        # ── Chapter Markers ───────────────────────────────────────────────
        s7 = section("YouTube Chapters", "📋")
        tk.Label(s7, text="Generate YouTube chapter timestamps\nfrom your clips to paste into description.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        self._chapters_text = tk.Text(s7, height=5, font=FONTS["mono"],
                                      bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                                      relief="flat", state="disabled",
                                      insertbackground="white", padx=8, pady=6)
        self._chapters_text.pack(fill="x", pady=(6, 0))
        ch_row = tk.Frame(s7, bg=COLORS["bg_surface"])
        ch_row.pack(fill="x", pady=(4, 0))
        self._make_btn(ch_row, "📋 Generate Chapters",
                       self._generate_chapters).pack(side="left", fill="x",
                                                      expand=True, padx=(0,4))
        self._make_btn(ch_row, "⧉ Copy",
                       self._copy_chapters).pack(side="left", fill="x", expand=True)

        # ── Remove Fillers & Pauses (Opus feature) ─────────────────────────
        s8 = section("Remove Fillers & Pauses", "✂")
        tk.Label(s8,
                 text="Auto-cut 'um', 'uh', 'like', 'you know' + long pauses.\nMakes speech tight and professional.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        filler_opts = tk.Frame(s8, bg=COLORS["bg_surface"])
        filler_opts.pack(fill="x", pady=(6, 0))
        self._rm_fillers_var = tk.BooleanVar(value=True)
        self._rm_pauses_var  = tk.BooleanVar(value=True)
        tk.Checkbutton(filler_opts, text="Remove filler words",
                       variable=self._rm_fillers_var,
                       font=FONTS["small"], bg=COLORS["bg_surface"],
                       fg=COLORS["text_secondary"],
                       selectcolor=COLORS["bg_card"],
                       activebackground=COLORS["bg_surface"]
                       ).pack(anchor="w")
        tk.Checkbutton(filler_opts, text="Cut pauses > 0.6s",
                       variable=self._rm_pauses_var,
                       font=FONTS["small"], bg=COLORS["bg_surface"],
                       fg=COLORS["text_secondary"],
                       selectcolor=COLORS["bg_card"],
                       activebackground=COLORS["bg_surface"]
                       ).pack(anchor="w")
        self._make_btn(s8, "✂ Remove Fillers from Selected Clip",
                       self._run_remove_fillers).pack(fill="x", pady=(6, 0))

        # ── Add Background Music ───────────────────────────────────────────
        s9 = section("Add Background Music", "🎵")
        tk.Label(s9, text="Mix royalty-free music under your clip audio.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        music_row = tk.Frame(s9, bg=COLORS["bg_surface"])
        music_row.pack(fill="x", pady=(6, 0))
        self._music_path_var = tk.StringVar(value="")
        music_entry = tk.Entry(music_row, textvariable=self._music_path_var,
                     font=FONTS["small"], bg=COLORS["bg_input"],
                     fg=COLORS["text_muted"], relief="flat", bd=6)
        music_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        tk.Button(music_row, text="Browse",
                  font=FONTS["micro"], bg=COLORS["bg_card_hover"],
                  fg=COLORS["text_secondary"], relief="flat", bd=0,
                  padx=8, cursor="hand2",
                  command=self._browse_music).pack(side="right")
        vol_row = tk.Frame(s9, bg=COLORS["bg_surface"])
        vol_row.pack(fill="x", pady=(4, 0))
        tk.Label(vol_row, text="Volume:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(side="left")
        self._music_vol_var = tk.DoubleVar(value=0.12)
        tk.Scale(vol_row, from_=0.02, to=0.4, resolution=0.01,
                 variable=self._music_vol_var, orient="horizontal",
                 bg=COLORS["bg_surface"], fg=COLORS["text_secondary"],
                 troughcolor=COLORS["accent"], highlightthickness=0,
                 showvalue=True, length=120).pack(side="left", padx=(6, 0))
        self._make_btn(s9, "🎵 Mix Music into Clip",
                       self._run_add_music).pack(fill="x", pady=(6, 0))

        # ── Auto Beep / Censor ─────────────────────────────────────────────
        s10 = section("Auto Beep Censored Words", "🔇")
        tk.Label(s10, text="Automatically bleep profanity and custom words.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        tk.Label(s10, text="Custom words to censor (comma-separated):",
                 font=FONTS["micro"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_disabled"]).pack(anchor="w", pady=(6, 0))
        self._censor_words_var = tk.StringVar(value="")
        tk.Entry(s10, textvariable=self._censor_words_var,
                 font=FONTS["small"], bg=COLORS["bg_input"],
                 fg=COLORS["text_muted"], relief="flat", bd=6
                 ).pack(fill="x", pady=(2, 0))
        tk.Label(s10, text="Leave blank to use built-in profanity filter only",
                 font=FONTS["micro"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_disabled"]).pack(anchor="w")
        self._make_btn(s10, "🔇 Auto Beep Clip",
                       self._run_auto_beep).pack(fill="x", pady=(6, 0))

        # ── Export to XML ──────────────────────────────────────────────────
        s11 = section("Export to XML (Premiere / DaVinci)", "📐")
        tk.Label(s11, text="Export clips as FCPXML for Adobe Premiere Pro\nor DaVinci Resolve — opens as a timeline.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        self._make_btn(s11, "📐 Export FCPXML",
                       self._export_xml).pack(fill="x", pady=(6, 0))

        # ── Bulk ZIP Export ────────────────────────────────────────────────
        s12 = section("Bulk ZIP Export", "📦")
        tk.Label(s12, text="Package all exported clips into a single ZIP file.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        self._make_btn(s12, "📦 ZIP All Exported Clips",
                       self._run_bulk_zip).pack(fill="x", pady=(6, 0))

        # ── Add Transitions ────────────────────────────────────────────────
        s13 = section("Add Transitions", "⚡")
        tk.Label(s13, text="Join two clips with a smooth transition.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="left").pack(anchor="w")
        trans_row = tk.Frame(s13, bg=COLORS["bg_surface"])
        trans_row.pack(fill="x", pady=(6, 0))
        tk.Label(trans_row, text="Style:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(side="left")
        self._transition_var = tk.StringVar(value="fade")
        self._dropdown(trans_row, self._transition_var,
                       ["fade","dissolve","zoom_in","slide_left","wipe","radial","pixelize"]
                       ).pack(side="left", padx=(6, 0), fill="x", expand=True)
        self._make_btn(s13, "⚡ Apply Transition to Selected Clips",
                       self._run_add_transition).pack(fill="x", pady=(4, 0))

    # ════════════════════════════════════════════════════════════════════════ #
    # PUBLISH TAB — One-click to all social platforms                          #
    # ════════════════════════════════════════════════════════════════════════ #

    def _build_publish_tab(self, parent):
        """Publish tab: connect accounts, write caption, and post to all platforms."""
        from social.platforms import ALL_PLATFORMS, is_connected

        # Header
        hdr = tk.Frame(parent, bg=COLORS["bg_surface"], padx=14, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text="🚀  Publish to Social Media",
                 font=FONTS["h2"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_primary"]).pack(anchor="w")
        tk.Label(hdr,
                 text="Export your clip then post to every platform in one click.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"]).pack(anchor="w")
        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")

        # Scrollable body
        canvas = tk.Canvas(parent, bg=COLORS["bg_surface"],
                           highlightthickness=0, bd=0)
        sb     = tk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        body   = tk.Frame(canvas, bg=COLORS["bg_surface"])
        body.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        wid = canvas.create_window((0,0), window=body, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.bind("<Configure>",
            lambda e: canvas.itemconfig(wid, width=e.width))
        canvas.bind("<MouseWheel>",
            lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))
        sb.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)

        # ── Caption / Post Text ──────────────────────────────────────────────
        sec_hdr = tk.Frame(body, bg=COLORS["accent_glow"], padx=14, pady=6)
        sec_hdr.pack(fill="x")
        tk.Label(sec_hdr, text="📝  Caption & Tags",
                 font=FONTS["h3"], bg=COLORS["accent_glow"],
                 fg=COLORS["accent_light"]).pack(anchor="w")

        cap_frame = tk.Frame(body, bg=COLORS["bg_surface"], padx=14, pady=6)
        cap_frame.pack(fill="x")

        tk.Label(cap_frame, text="Title:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_secondary"]).pack(anchor="w")
        self._pub_title_var = tk.StringVar()
        tk.Entry(cap_frame, textvariable=self._pub_title_var,
                 font=FONTS["small"], bg=COLORS["bg_input"],
                 fg=COLORS["text_primary"], relief="flat",
                 insertbackground="white").pack(fill="x", pady=(2,6))

        tk.Label(cap_frame, text="Caption / Description:",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_secondary"]).pack(anchor="w")
        self._pub_caption = tk.Text(cap_frame, height=4, font=FONTS["small"],
                                    bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                                    relief="flat", wrap="word",
                                    insertbackground="white", padx=6, pady=6)
        self._pub_caption.pack(fill="x", pady=(2,6))

        tk.Label(cap_frame, text="Tags (space or comma separated):",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_secondary"]).pack(anchor="w")
        self._pub_tags_var = tk.StringVar()
        tk.Entry(cap_frame, textvariable=self._pub_tags_var,
                 font=FONTS["small"], bg=COLORS["bg_input"],
                 fg=COLORS["text_primary"], relief="flat",
                 insertbackground="white").pack(fill="x", pady=(2,0))
        tk.Label(cap_frame, text="  e.g.  viral  fyp  clip  shorts",
                 font=FONTS["micro"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_disabled"]).pack(anchor="w")

        # Auto-fill from AI metadata button
        self._make_btn(cap_frame, "✨ Auto-fill from AI metadata",
                       self._pub_autofill).pack(anchor="w", pady=(6,0))

        # Privacy
        priv_row = tk.Frame(cap_frame, bg=COLORS["bg_surface"])
        priv_row.pack(fill="x", pady=(6,0))
        tk.Label(priv_row, text="Privacy:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_secondary"]).pack(side="left")
        self._pub_privacy_var = tk.StringVar(value="public")
        for val, lbl in [("public","🌐 Public"),("unlisted","🔗 Unlisted"),("private","🔒 Private")]:
            tk.Radiobutton(priv_row, text=lbl, variable=self._pub_privacy_var,
                           value=val, font=FONTS["micro"],
                           bg=COLORS["bg_surface"], fg=COLORS["text_secondary"],
                           selectcolor=COLORS["bg_card"],
                           activebackground=COLORS["bg_surface"]).pack(side="left", padx=6)

        # ── Platform Accounts ─────────────────────────────────────────────────
        tk.Frame(body, bg=COLORS["border"], height=1).pack(fill="x", pady=4)
        acc_hdr = tk.Frame(body, bg=COLORS["accent_glow"], padx=14, pady=6)
        acc_hdr.pack(fill="x")
        tk.Label(acc_hdr, text="📡  Connected Accounts",
                 font=FONTS["h3"], bg=COLORS["accent_glow"],
                 fg=COLORS["accent_light"]).pack(anchor="w")

        # Store per-platform UI state
        self._pub_platform_rows = {}
        self._pub_select_vars   = {}

        platforms_frame = tk.Frame(body, bg=COLORS["bg_surface"], padx=14, pady=6)
        platforms_frame.pack(fill="x")

        for platform in ALL_PLATFORMS:
            self._build_platform_row(platforms_frame, platform)

        # ── Publish actions ──────────────────────────────────────────────────
        tk.Frame(body, bg=COLORS["border"], height=1).pack(fill="x", pady=4)
        act_frame = tk.Frame(body, bg=COLORS["bg_surface"], padx=14, pady=8)
        act_frame.pack(fill="x")

        # Clip selector for publishing
        clip_row = tk.Frame(act_frame, bg=COLORS["bg_surface"])
        clip_row.pack(fill="x", pady=(0,6))
        tk.Label(clip_row, text="Clip to publish:",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_secondary"]).pack(side="left")
        self._pub_clip_lbl = tk.Label(clip_row,
                 text="  No clip selected — select one in AI Clips",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"])
        self._pub_clip_lbl.pack(side="left", padx=(4,0))

        # Big publish button
        self._pub_btn = self._make_btn(
            act_frame,
            "🚀  Export & Publish to Selected Platforms",
            self._run_publish, accent=True)
        self._pub_btn.pack(fill="x", pady=(0,6))

        # Status area
        self._pub_status_frame = tk.Frame(act_frame, bg=COLORS["bg_surface"])
        self._pub_status_frame.pack(fill="x")

    def _build_platform_row(self, parent, platform):
        """Build one row for a platform: checkbox, icon, name, status, connect button."""
        from social.platforms import is_connected

        row = tk.Frame(parent, bg=COLORS["bg_card"], padx=10, pady=8)
        row.pack(fill="x", pady=3)

        connected = is_connected(platform.NAME)

        sel_var = tk.BooleanVar(value=connected)
        self._pub_select_vars[platform.NAME] = sel_var

        tk.Checkbutton(row, variable=sel_var,
                       bg=COLORS["bg_card"],
                       activebackground=COLORS["bg_card"],
                       selectcolor=COLORS["bg_primary"],
                       state="normal" if connected else "disabled"
                       ).pack(side="left")

        # Platform color badge
        badge = tk.Label(row, text=f" {platform.ICON} ",
                         font=FONTS["h3"],
                         bg=platform.COLOR, fg="white",
                         padx=4, pady=2)
        badge.pack(side="left", padx=(0,6))

        tk.Label(row, text=platform.NAME, font=FONTS["small"],
                 bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                 width=14, anchor="w").pack(side="left")

        status_lbl = tk.Label(row,
                 text="✅ Connected" if connected else "Not connected",
                 font=FONTS["small"], bg=COLORS["bg_card"],
                 fg=COLORS["success"] if connected else COLORS["text_disabled"])
        status_lbl.pack(side="left", padx=(0,8))

        # Progress label (shown during upload)
        prog_lbl = tk.Label(row, text="", font=FONTS["micro"],
                            bg=COLORS["bg_card"], fg=COLORS["text_muted"])
        prog_lbl.pack(side="left", fill="x", expand=True)

        # Connect / Disconnect button
        if connected:
            btn = self._make_btn(row, "Disconnect",
                                 lambda p=platform: self._pub_disconnect(p))
        else:
            btn = self._make_btn(row, "Connect →",
                                 lambda p=platform: self._open_connect_dialog(p),
                                 accent=True)
        btn.pack(side="right")

        self._pub_platform_rows[platform.NAME] = {
            "row":      row,
            "status":   status_lbl,
            "prog":     prog_lbl,
            "btn":      btn,
            "sel_var":  sel_var,
            "platform": platform,
        }

    def _pub_autofill(self):
        """Fill caption from the selected clip's AI metadata."""
        clip = self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip first", "warning")
            return
        title = clip.ai_title or clip.label or f"Clip #{clip.id}"
        desc  = clip.ai_description or clip.text[:300]
        tags  = " ".join(clip.keywords[:15]) if clip.keywords else \
                "viral clip fyp shorts reels"
        self._pub_title_var.set(title)
        self._pub_caption.delete("1.0", "end")
        self._pub_caption.insert("1.0", desc)
        self._pub_tags_var.set(tags)
        self._pub_clip_lbl.configure(
            text=f"  Clip #{clip.id}  {clip.tier}-Tier  {clip.virality_score:.0f}/100  {clip.timecode}",
            fg=COLORS["accent_light"])
        Toast.show(self, "Caption filled from AI metadata", "success")

    def _pub_disconnect(self, platform):
        platform.disconnect()
        self._refresh_platform_row(platform)
        Toast.show(self, f"{platform.NAME} disconnected", "info")

    def _refresh_platform_row(self, platform):
        """Refresh a platform row after connect/disconnect."""
        from social.platforms import is_connected
        info      = self._pub_platform_rows.get(platform.NAME)
        if not info:
            return
        connected = is_connected(platform.NAME)
        info["status"].configure(
            text="✅ Connected" if connected else "Not connected",
            fg=COLORS["success"] if connected else COLORS["text_disabled"])
        info["sel_var"].set(connected)
        info["sel_var"]  # checkbutton state
        try:
            info["row"].nametowidget(info["row"].winfo_children()[0]
                ).configure(state="normal" if connected else "disabled")
        except Exception:
            pass
        info["btn"].configure(
            text="Disconnect" if connected else "Connect →",
            command=(lambda p=platform: self._pub_disconnect(p)) if connected
                    else (lambda p=platform: self._open_connect_dialog(p)))

    def _open_connect_dialog(self, platform):
        """Open platform connection dialog — enter API keys + OAuth."""
        from social.auth_server import LocalAuthServer

        win = tk.Toplevel(self)
        win.transient(self)
        win.title(f"Connect {platform.NAME}")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("520x520")
        win.resizable(False, False)

        # Color header
        hdr = tk.Frame(win, bg=platform.COLOR, padx=16, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr, text=f"{platform.ICON}  Connect {platform.NAME}",
                 font=FONTS["h1"], bg=platform.COLOR, fg="white").pack(anchor="w")

        body = tk.Frame(win, bg=COLORS["bg_primary"], padx=20, pady=12)
        body.pack(fill="both", expand=True)

        # Platform-specific instructions + fields
        fields = self._get_platform_fields(platform.NAME)
        field_vars = {}

        for field_name, field_label, field_hint, is_secret in fields:
            tk.Label(body, text=field_label, font=FONTS["small"],
                     bg=COLORS["bg_primary"], fg=COLORS["text_secondary"]).pack(anchor="w", pady=(8,0))
            var = tk.StringVar()
            entry = tk.Entry(body, textvariable=var, font=FONTS["small"],
                             bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                             relief="flat", insertbackground="white",
                             show="•" if is_secret else "")
            entry.pack(fill="x", pady=(2,0))
            if field_hint:
                tk.Label(body, text=field_hint, font=FONTS["micro"],
                         bg=COLORS["bg_primary"],
                         fg=COLORS["text_disabled"]).pack(anchor="w")
            field_vars[field_name] = var

        # How to get keys link
        guide_url = self._get_platform_guide_url(platform.NAME)
        if guide_url:
            def open_guide(url=guide_url):
                import webbrowser
                webbrowser.open(url)
            self._make_btn(body, f"📖  How to get {platform.NAME} API keys",
                           open_guide).pack(anchor="w", pady=(10,0))

        status_lbl = tk.Label(body, text="", font=FONTS["small"],
                               bg=COLORS["bg_primary"], fg=COLORS["text_muted"],
                               wraplength=460, justify="left")
        status_lbl.pack(anchor="w", pady=(8,0))

        auth_server = LocalAuthServer()
        code_verifier = None  # for Twitter PKCE

        def do_connect():
            nonlocal code_verifier
            vals = {k: v.get().strip() for k, v in field_vars.items()}
            if any(not v for v in vals.values()):
                status_lbl.configure(
                    text="⚠️  Please fill in all fields", fg=COLORS["warning"])
                return

            status_lbl.configure(
                text="⏳ Opening browser for authorization…", fg=COLORS["accent_light"])
            win.update_idletasks()

            redirect_uri = LocalAuthServer.REDIRECT_URI

            try:
                import webbrowser
                if platform.NAME == "YouTube":
                    url = platform.get_auth_url(vals["client_id"], redirect_uri)
                elif platform.NAME == "TikTok":
                    url = platform.get_auth_url(vals["client_key"], redirect_uri)
                elif platform.NAME in ("Instagram", "Facebook"):
                    url = platform.get_auth_url(vals["app_id"], redirect_uri)
                elif platform.NAME == "Twitter / X":
                    import secrets as _sec
                    code_verifier = _sec.token_urlsafe(64)
                    url = platform.get_auth_url(
                        vals["client_id"], redirect_uri, code_verifier)
                else:
                    url = ""

                if url:
                    webbrowser.open(url)

                def on_code(code, error):
                    if error or not code:
                        win.after(0, lambda: status_lbl.configure(
                            text=f"❌ Auth failed: {error or 'No code received'}",
                            fg=COLORS["danger"]))
                        return
                    win.after(0, lambda c=code: exchange(c, vals))

                auth_server.start(on_code)
                status_lbl.configure(
                    text="⏳ Waiting for browser authorization… (check your browser)",
                    fg=COLORS["accent_light"])

            except Exception as e:
                status_lbl.configure(
                    text=f"❌ Error: {e}", fg=COLORS["danger"])

        def exchange(code, vals):
            status_lbl.configure(
                text="⏳ Exchanging code for access token…",
                fg=COLORS["accent_light"])
            win.update_idletasks()
            try:
                redirect_uri = LocalAuthServer.REDIRECT_URI
                if platform.NAME == "YouTube":
                    tokens = platform.exchange_code(
                        code, vals["client_id"], vals["client_secret"], redirect_uri)
                    tokens["client_id"]     = vals["client_id"]
                    tokens["client_secret"] = vals["client_secret"]
                elif platform.NAME == "TikTok":
                    tokens = platform.exchange_code(
                        code, vals["client_key"], vals["client_secret"], redirect_uri)
                    tokens["client_key"]    = vals["client_key"]
                    tokens["client_secret"] = vals["client_secret"]
                elif platform.NAME in ("Instagram", "Facebook"):
                    tokens = platform.exchange_code(
                        code, vals["app_id"], vals["app_secret"], redirect_uri)
                    tokens["app_id"]     = vals["app_id"]
                    tokens["app_secret"] = vals["app_secret"]
                elif platform.NAME == "Twitter / X":
                    tokens = platform.exchange_code(
                        code, vals["client_id"], redirect_uri, code_verifier)
                    tokens["client_id"] = vals["client_id"]

                platform.save_token(tokens)
                status_lbl.configure(
                    text=f"✅ Connected to {platform.NAME}! You can close this window.",
                    fg=COLORS["success"])
                self.after(500, lambda: (
                    self._refresh_platform_row(platform),
                    Toast.show(self, f"✅ {platform.NAME} connected!", "success")
                ))

            except Exception as e:
                status_lbl.configure(
                    text=f"❌ Token exchange failed: {str(e)[:120]}",
                    fg=COLORS["danger"])

        tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x", pady=(8,0))
        btn_row = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=10)
        btn_row.pack(fill="x")
        self._make_btn(btn_row, f"🔗  Authorize {platform.NAME}",
                       do_connect, accent=True).pack(side="left", fill="x",
                                                      expand=True, padx=(0,8))
        self._make_btn(btn_row, "Cancel",
                       lambda: (auth_server.stop(), win.destroy())).pack(side="right")

    def _get_platform_fields(self, platform_name: str):
        """Return list of (field_name, label, hint, is_secret) for a platform."""
        guides = {
            "YouTube":    [
                ("client_id",     "Client ID",
                 "From Google Cloud Console → APIs → YouTube Data API → Credentials", False),
                ("client_secret", "Client Secret",
                 "Same OAuth client as Client ID", True),
            ],
            "TikTok":     [
                ("client_key",    "Client Key",
                 "From TikTok for Developers → App → Keys & Tokens", False),
                ("client_secret", "Client Secret", "", True),
            ],
            "Instagram":  [
                ("app_id",    "App ID",
                 "From Meta for Developers → Your App → Settings → Basic", False),
                ("app_secret","App Secret", "", True),
            ],
            "Twitter / X":[
                ("client_id",    "OAuth 2.0 Client ID",
                 "From developer.twitter.com → App → Keys and Tokens → OAuth 2.0", False),
            ],
            "Facebook":   [
                ("app_id",    "App ID",
                 "From Meta for Developers → Your App → Settings → Basic", False),
                ("app_secret","App Secret", "", True),
            ],
        }
        return guides.get(platform_name, [])

    def _get_platform_guide_url(self, platform_name: str) -> str:
        urls = {
            "YouTube":   "https://console.cloud.google.com/apis/credentials",
            "TikTok":    "https://developers.tiktok.com/apps/",
            "Instagram": "https://developers.facebook.com/apps/",
            "Twitter / X":"https://developer.twitter.com/en/portal/dashboard",
            "Facebook":  "https://developers.facebook.com/apps/",
        }
        return urls.get(platform_name, "")

    def _run_publish(self):
        """Export selected clip then publish to all checked platforms."""
        from social.platforms import ALL_PLATFORMS, is_connected
        from social.publisher import PublishJob

        clip = self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip in AI Clips first", "warning")
            return
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning")
            return

        # Which platforms are selected AND connected?
        selected = [
            name for name, info in self._pub_platform_rows.items()
            if info["sel_var"].get() and is_connected(name)
        ]
        if not selected:
            Toast.show(self, "Connect at least one platform first", "warning")
            return

        title   = self._pub_title_var.get().strip() or clip.label or f"Clip #{clip.id}"
        desc    = self._pub_caption.get("1.0", "end").strip() or clip.text[:300]
        raw_tags= self._pub_tags_var.get()
        import re as _re
        tags = [t.strip().lstrip("#")
                for t in _re.split(r"[\s,]+", raw_tags) if t.strip()]

        # First export the clip, then publish
        out_dir  = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem     = Path(self.video_path).stem
        fn       = f"{stem}_clip{clip.id:02d}_publish.mp4"
        fn       = "".join(c if c.isalnum() or c in "-_. " else "_" for c in fn)
        out_path = os.path.join(out_dir, fn)

        self._pub_btn.configure(state="disabled",
                                text="⏳  Exporting clip…")

        # Clear previous status labels
        for w in self._pub_status_frame.winfo_children():
            w.destroy()

        # Add per-platform status rows
        platform_lbls = {}
        for name in selected:
            info = self._pub_platform_rows[name]
            row  = tk.Frame(self._pub_status_frame, bg=COLORS["bg_card"],
                            padx=10, pady=4)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=f"{info['platform'].ICON}  {name}",
                     font=FONTS["small"], width=16, anchor="w",
                     bg=COLORS["bg_card"],
                     fg=COLORS["text_primary"]).pack(side="left")
            lbl = tk.Label(row, text="⏳ Waiting…",
                           font=FONTS["small"],
                           bg=COLORS["bg_card"],
                           fg=COLORS["text_muted"])
            lbl.pack(side="left", fill="x", expand=True)
            platform_lbls[name] = lbl

        def on_platform_done(platform_name, result, pct, msg):
            lbl = platform_lbls.get(platform_name)
            if not lbl:
                return
            if result.success:
                self.after(0, lambda: lbl.configure(
                    text=f"✅ Published!  {result.url}",
                    fg=COLORS["success"]))
            elif pct < 1.0:
                self.after(0, lambda m=msg: lbl.configure(
                    text=f"⏳ {m[:50]}…", fg=COLORS["accent_light"]))
            else:
                self.after(0, lambda e=result.error: lbl.configure(
                    text=f"❌ {e[:60]}", fg=COLORS["danger"]))

        def on_all_done(results):
            ok  = sum(1 for r in results.values() if r.success)
            tot = len(results)
            self.after(0, lambda: (
                self._pub_btn.configure(
                    state="normal",
                    text="🚀  Export & Publish to Selected Platforms"),
                Toast.show(self,
                    f"✅ Published to {ok}/{tot} platforms!",
                    "success" if ok == tot else "warning")
            ))

        def do():
            # Step 1: export clip
            try:
                ok = vp().extract_clip(
                    self.video_path, out_path,
                    clip.start, clip.end,
                    aspect=self.aspect_var.get(),
                    quality=self.quality_var.get(),
                )
                if not ok:
                    self.after(0, lambda: (
                        self._pub_btn.configure(
                            state="normal",
                            text="🚀  Export & Publish to Selected Platforms"),
                        Toast.show(self, "Export failed — check FFmpeg", "error")
                    ))
                    return
            except Exception as e:
                self.after(0, lambda err=str(e): (
                    self._pub_btn.configure(
                        state="normal",
                        text="🚀  Export & Publish to Selected Platforms"),
                    Toast.show(self, f"Export error: {err[:60]}", "error")
                ))
                return

            self.after(0, lambda: self._pub_btn.configure(
                text="🚀  Publishing to platforms…"))

            # Step 2: publish
            job = PublishJob(
                video_path=out_path,
                title=title,
                description=desc,
                tags=tags,
                platforms=selected,
                privacy=self._pub_privacy_var.get(),
                on_platform_done=on_platform_done,
                on_all_done=on_all_done,
            )
            job.run()

        threading.Thread(target=do, daemon=True).start()

    def _build_batch_tab(self, parent):
        hdr = tk.Frame(parent, bg=COLORS["bg_surface"], padx=12, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text="Batch Queue", font=FONTS["h2"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"]).pack(side="left")
        tk.Button(hdr, text="+ Add Video", font=FONTS["small"],
                  bg=COLORS["accent"], fg="white", relief="flat", bd=0,
                  padx=8, cursor="hand2",
                  command=self._add_to_batch).pack(side="right")

        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")

        # Queue list
        self.batch_frame = tk.Frame(parent, bg=COLORS["bg_surface"])
        self.batch_frame.pack(fill="both", expand=True, padx=8, pady=8)

        self._batch_empty = tk.Label(
            self.batch_frame,
            text="Add videos to process them\none after another automatically",
            font=FONTS["small"], bg=COLORS["bg_surface"],
            fg=COLORS["text_muted"], justify="center")
        self._batch_empty.pack(pady=40)

        tk.Frame(parent, bg=COLORS["border"], height=1).pack(fill="x")
        self.run_batch_btn = self._make_btn(
            parent, "▶ Run All", self._run_batch, accent=True, disabled=True)
        self.run_batch_btn.pack(fill="x", padx=14, pady=10)

    def _build_statusbar(self):
        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x", side="bottom")
        bar = tk.Frame(self, bg="#070710", height=26)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)

        self.status_lbl = tk.Label(
            bar, text="Ready  —  ClipCraft AI",
            font=("Segoe UI", 8),
            bg="#070710", fg=COLORS["text_muted"])
        self.status_lbl.pack(side="left", padx=14)

        # Keyboard hint
        tk.Label(bar,
                 text="Ctrl+O  Open  ·  Ctrl+E  Export  ·  Space  Play  ·  Ctrl+T  Trim",
                 font=("Segoe UI", 7),
                 bg="#070710", fg=COLORS["text_disabled"]).pack(side="right", padx=14)

        # GPU indicator — detect in background
        self._gpu_lbl = tk.Label(bar, text="",
                  font=("Segoe UI", 7, "bold"),
                  bg="#070710", fg=COLORS["text_muted"])
        self._gpu_lbl.pack(side="right", padx=(0, 8))

        self.prog_var = tk.DoubleVar(value=0)
        self.prog_bar = ttk.Progressbar(
            bar, variable=self.prog_var, maximum=100, length=160)
        self.prog_bar.pack(side="right", padx=(0, 12), pady=5)

        # Detect GPU async
        def _detect():
            info = vp().detect_gpu_encoder()
            label = f"⚡ {info['name']}" if info["available"] else "CPU"
            color = COLORS["accent_light"] if info["available"] else COLORS["text_muted"]
            self.after(0, lambda: self._gpu_lbl.configure(text=label, fg=color))
        threading.Thread(target=_detect, daemon=True).start()

    # ── Helpers ──────────────────────────────────────────────────────────── #

    def _make_btn(self, parent, text, cmd, accent=False,
                  disabled=False, bg=None):
        if bg:
            b_bg = bg
        elif accent:
            b_bg = COLORS["accent"]
        elif disabled:
            b_bg = COLORS["bg_card"]
        else:
            b_bg = COLORS["bg_card_hover"]

        fg_col = "white" if not disabled else COLORS["text_disabled"]
        act_bg = COLORS["accent_hover"] if accent else COLORS["bg_card_hover"]

        return tk.Button(
            parent, text=text, font=FONTS["small"],
            bg=b_bg, fg=fg_col,
            activebackground=act_bg,
            activeforeground="white",
            relief="flat", bd=0,
            padx=12, pady=6,
            cursor="hand2" if not disabled else "arrow",
            command=cmd,
            state="disabled" if disabled else "normal"
        )

    def _tb_btn(self, parent, text, cmd, accent=False):
        """Topbar button — compact, icon-friendly."""
        if accent:
            b_bg = COLORS["accent"]
            fg   = "white"
            act  = COLORS["accent_hover"]
        else:
            b_bg = COLORS["bg_card"]
            fg   = COLORS["text_secondary"]
            act  = COLORS["bg_card_hover"]

        btn = tk.Button(
            parent, text=text, font=FONTS["small"],
            bg=b_bg, fg=fg,
            activebackground=act,
            activeforeground=COLORS["text_primary"],
            relief="flat", bd=0,
            padx=10, pady=5,
            cursor="hand2", command=cmd
        )
        # Hover effect
        btn.bind("<Enter>", lambda e, b=btn, a=act: b.configure(bg=a,
            fg=COLORS["text_primary"]))
        btn.bind("<Leave>", lambda e, b=btn, bg2=b_bg, f=fg: b.configure(
            bg=bg2, fg=f))
        return btn

    def _lbl(self, parent, text):
        tk.Label(parent, text=text, font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]
                 ).pack(anchor="w", pady=(6, 2))

    def _dropdown(self, parent, var, opts):
        # Ensure the current value is actually in the options list
        # (stale settings can have old values that no longer exist)
        if opts and var.get() not in opts:
            var.set(opts[0])

        om = tk.OptionMenu(parent, var, *opts)
        om.configure(bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                     activebackground=COLORS["bg_card_hover"],
                     relief="flat", font=FONTS["small"],
                     highlightthickness=0, anchor="w",
                     indicatoron=True)
        om["menu"].configure(bg=COLORS["bg_input"],
                             fg=COLORS["text_primary"],
                             activebackground=COLORS["accent"],
                             font=FONTS["small"])
        return om

    def _set_status(self, msg: str, pct: float = None):
        self.status_lbl.configure(text=msg)
        if pct is not None:
            self.prog_var.set(pct * 100)

    def _center_drop_text(self, event=None):
        w = self.preview_canvas.winfo_width()
        h = self.preview_canvas.winfo_height()
        self.preview_canvas.coords(self._drop_tag, w//2, h//2)

    def _draw_timeline(self, e=None):
        """Draw a timeline with clip markers."""
        c = self.timeline_canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 10 or h < 10:
            return
        dur = self.video_info.get("duration", 0) if self.video_info else 0

        if not dur or not self.clips:
            c.create_rectangle(2, h//2-2, w-2, h//2+2,
                               fill=COLORS["border"], outline="")
            if dur:
                c.create_text(w//2, h//2,
                              text="Transcribe to see clip positions",
                              fill=COLORS["text_disabled"], font=FONTS["micro"])
            return

        TIER_C = {"S":"#F59E0B","A":"#10B981","B":"#3B82F6","C":"#6D28D9","D":"#5A5A80"}
        c.create_rectangle(2, h//2-2, w-2, h//2+2, fill=COLORS["bg_card"], outline="")

        for clip in self.clips:
            x1 = int((clip.start / dur) * w)
            x2 = max(x1+4, int((clip.end / dur) * w))
            color  = TIER_C.get(clip.tier, COLORS["accent"])
            is_sel = self.selected_clip and self.selected_clip.id == clip.id
            bar_h  = 30 if is_sel else 18
            y1     = (h - bar_h) // 2
            c.create_rectangle(x1, y1, x2, y1+bar_h, fill=color, outline="",
                               tags=f"clip_{clip.id}")
            if x2 - x1 > 14:
                c.create_text((x1+x2)//2, h//2, text=clip.tier, fill="white",
                              font=FONTS["micro"], tags=f"clip_{clip.id}")

        step = max(30, int(dur//8))
        for i in range(0, int(dur)+1, step):
            x = int((i / dur) * w)
            m, s = i//60, i%60
            c.create_line(x, h-7, x, h-1, fill=COLORS["text_disabled"])
            c.create_text(x, h-12, text=f"{m}:{s:02d}",
                          fill=COLORS["text_disabled"], font=FONTS["micro"])

        def on_tl_click(event):
            t = (event.x / max(w, 1)) * dur
            nearest = min(self.clips, key=lambda cl: abs(cl.start - t), default=None)
            if nearest:
                self._select_clip(nearest)
                for card in self.clip_cards:
                    if card.clip.id == nearest.id:
                        card.update_idletasks()
                        self._clip_canvas.yview_moveto(
                            card.winfo_y() / max(self.clip_frame.winfo_height(), 1))
                        break
        c.bind("<Button-1>", on_tl_click)

    def _open_transcript(self):
        if self.transcript:
            TranscriptPanel(self, self.transcript, self.clips,
                            on_seek=self._seek_to_time)

    def _seek_to_time(self, t: float):
        if self.clips:
            nearest = min(self.clips, key=lambda c: abs(c.start - t))
            self._select_clip(nearest)

    def _play_selected(self):
        """Open the clip preview player for the selected clip."""
        self._open_preview_player(self.selected_clip)

    def _open_trim_editor(self, clip: ClipSuggestion = None):
        """Floating trim editor — adjust in/out points, preview, then export."""
        clip = clip or self.selected_clip
        if not clip or not self.video_path:
            Toast.show(self, "Select a clip first", "warning")
            return

        vid_dur = self.video_info.get("duration", 3600.0) if self.video_info else 3600.0

        win = tk.Toplevel(self)
        win.transient(self)
        win.title(f"✂  Trim Clip #{clip.id}")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("520x340")
        win.resizable(False, False)

        # Header
        tc = {"S":"#F59E0B","A":"#10B981","B":"#3B82F6","C":"#6D28D9","D":"#5A5A80"}.get(clip.tier, COLORS["accent"])
        hdr = tk.Frame(win, bg=tc, padx=16, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text=f"✂  Trim Clip #{clip.id}  —  {clip.tier}-Tier  {clip.virality_score:.0f}/100",
                 font=FONTS["h2"], bg=tc, fg="white").pack(anchor="w")
        tk.Label(hdr, text=f'"{clip.text[:90]}…"' if len(clip.text) > 90 else f'"{clip.text}"',
                 font=FONTS["small"], bg=tc, fg="white").pack(anchor="w", pady=(2,0))

        body = tk.Frame(win, bg=COLORS["bg_primary"], padx=20, pady=16)
        body.pack(fill="both", expand=True)

        in_var  = tk.DoubleVar(value=round(clip.start, 1))
        out_var = tk.DoubleVar(value=round(clip.end,   1))

        def fmt_t(s):
            return f"{int(s)//60}:{int(s)%60:02d}.{int((s%1)*10)}"

        def make_row(label, var, from_, to_):
            r = tk.Frame(body, bg=COLORS["bg_primary"])
            r.pack(fill="x", pady=4)
            tk.Label(r, text=label, font=FONTS["small"], width=10,
                     bg=COLORS["bg_primary"], fg=COLORS["text_secondary"],
                     anchor="w").pack(side="left")
            sl = tk.Scale(r, variable=var, from_=from_, to=to_,
                          orient="horizontal", resolution=0.1, length=300,
                          bg=COLORS["bg_primary"], fg=COLORS["text_primary"],
                          troughcolor=COLORS["accent_glow"], highlightthickness=0,
                          activerelief="flat", sliderrelief="flat",
                          showvalue=False)
            sl.pack(side="left", padx=(8,8))
            lbl = tk.Label(r, text=fmt_t(var.get()), font=FONTS["mono"], width=9,
                           bg=COLORS["bg_primary"], fg=COLORS["accent_light"])
            lbl.pack(side="left")
            def on_change(*_, _var=var, _lbl=lbl):
                _lbl.configure(text=fmt_t(_var.get()))
            var.trace_add("write", on_change)
            return sl

        make_row("In point:",  in_var,  0.0, vid_dur)
        make_row("Out point:", out_var, 0.0, vid_dur)

        dur_lbl = tk.Label(body, text="", font=FONTS["small"],
                           bg=COLORS["bg_primary"], fg=COLORS["text_muted"])
        dur_lbl.pack(anchor="w", pady=4)

        def update_dur(*_):
            d = max(0.0, out_var.get() - in_var.get())
            dur_lbl.configure(text=f"  Duration: {fmt_t(d)}")
        in_var.trace_add("write", update_dur)
        out_var.trace_add("write", update_dur)
        update_dur()

        tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x")
        btn_row = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=10)
        btn_row.pack(fill="x")

        def do_export():
            new_start = in_var.get()
            new_end   = out_var.get()
            if new_end <= new_start:
                Toast.show(self, "Out point must be after in point", "error")
                return
            # Update clip timing
            clip.start    = new_start
            clip.end      = new_end
            clip.duration = new_end - new_start
            win.destroy()
            Toast.show(self, f"Trim saved — exporting clip #{clip.id}", "info")
            self._export_clip(clip)

        self._make_btn(btn_row, "✂  Trim & Export", do_export, accent=True).pack(side="left", padx=(0,8))
        self._make_btn(btn_row, "▶ Preview",
                       lambda: self._open_preview_player(clip)).pack(side="left", padx=(0,8))
        self._make_btn(btn_row, "Cancel", win.destroy).pack(side="right")

    def _export_srt(self):
        """Export SRT subtitles for the selected clip or all clips."""
        if not self.transcript or not self.clips:
            Toast.show(self, "Transcribe and find clips first", "warning")
            return

        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem    = Path(self.video_path).stem if self.video_path else "clip"
        count   = 0

        for clip in (([self.selected_clip] if self.selected_clip else []) or self.clips):
            segs = clip.segments or []
            if not segs:
                continue
            srt_path = os.path.join(out_dir, f"{stem}_clip{clip.id:02d}.srt")
            vtt_path = os.path.join(out_dir, f"{stem}_clip{clip.id:02d}.vtt")
            vp().generate_srt(segs, srt_path, offset=clip.start)
            vp().generate_vtt(segs, vtt_path, offset=clip.start)
            count += 1

        if count:
            Toast.show(self, f"Exported {count} SRT+VTT files to {Path(out_dir).name}/", "success")
        else:
            Toast.show(self, "No segments to export", "warning")

    def _choose_dir(self):
        p = filedialog.askdirectory()
        if p: self.out_dir_var.set(p)

    # ── URL / Download ───────────────────────────────────────────────────── #

    def _url_focus_in(self, e):
        if self.url_entry.get() == self._url_placeholder:
            self.url_entry.delete(0, "end")
            self.url_entry.configure(fg=COLORS["text_primary"])

    def _url_focus_out(self, e):
        if not self.url_entry.get().strip():
            self.url_entry.insert(0, self._url_placeholder)
            self.url_entry.configure(fg=COLORS["text_muted"])

    def _on_paste(self):
        """Called after Ctrl+V — just validate URL and update button state. Never auto-downloads."""
        from utils.downloader import is_url
        url = self.url_var.get().strip()
        if is_url(url):
            # Show a visual cue that a valid URL is pasted — highlight the Go button
            self.dl_btn.configure(bg=COLORS["accent"])
            # Update placeholder status but do NOT start download

    def _download_url(self):
        from utils.downloader import is_url, is_playlist_url, download_video, get_info
        url = self.url_var.get().strip()
        if not url or url == self._url_placeholder:
            Toast.show(self, "Paste a video link first", "warning")
            return
        if not is_url(url):
            Toast.show(self, "That doesn't look like a valid video URL", "warning")
            return
        if self._busy:
            return

        # Route to playlist picker if it's a playlist URL
        if is_playlist_url(url):
            self._open_playlist_picker(url)
            return

        # Single video download
        self._busy = True
        self._cancel.clear()
        self.dl_btn.configure(state="disabled")
        self.cancel_dl_btn.configure(state="normal")
        self._set_status("🔗 Connecting...", 0)
        self._show_download_card("Connecting to server...", 0, "", "")

        dl_dir = tempfile.mkdtemp(prefix="clipcraft_")

        def do():
            try:
                def prog(pct, msg):
                    self.after(0, lambda p=pct, m=msg: (
                        self._set_status(m, p),
                        self._update_download_card(m, p)
                    ))
                path = download_video(url, output_dir=dl_dir,
                                      progress_cb=prog,
                                      cancel_event=self._cancel)
                self.after(0, lambda: self._finish_download(path))
            except Exception as ex:
                err = str(ex)
                if "Cancelled" in err:
                    self.after(0, self._cancel_download_done)
                else:
                    self.after(0, lambda e=err: self._download_error(e))

        threading.Thread(target=do, daemon=True).start()

    def _open_playlist_picker(self, url: str):
        """Show playlist contents and let user pick which videos to download."""
        win = tk.Toplevel(self)
        win.transient(self)
        win.title("📋  Playlist Detected")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("640x540")
        win.resizable(False, True)

        # Header
        hdr = tk.Frame(win, bg=COLORS["accent_glow"], padx=16, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr, text="📋  Playlist Detected",
                 font=FONTS["h2"], bg=COLORS["accent_glow"],
                 fg=COLORS["accent_light"]).pack(anchor="w")
        tk.Label(hdr, text="Fetching playlist contents — this may take a few seconds…",
                 font=FONTS["small"], bg=COLORS["accent_glow"],
                 fg=COLORS["text_muted"]).pack(anchor="w", pady=(2,0))

        # Loading indicator
        loading_frame = tk.Frame(win, bg=COLORS["bg_primary"])
        loading_frame.pack(fill="both", expand=True)
        loading_lbl = tk.Label(loading_frame, text="⏳  Loading playlist…",
                               font=FONTS["h3"], bg=COLORS["bg_primary"],
                               fg=COLORS["text_muted"])
        loading_lbl.pack(expand=True)

        # Will be replaced with actual content once loaded
        entries_var = []
        check_vars  = []

        def on_loaded(info):
            """Called on main thread after playlist info fetched."""
            loading_frame.destroy()

            entries_var.extend(info.get("entries", []))
            title    = info.get("title", "Playlist")
            uploader = info.get("uploader", "")
            count    = info.get("count", 0)

            # Sub-header with playlist name
            sub = tk.Frame(win, bg=COLORS["bg_card"], padx=16, pady=8)
            sub.pack(fill="x")
            tk.Label(sub, text=title, font=FONTS["h3"],
                     bg=COLORS["bg_card"], fg=COLORS["text_primary"]).pack(anchor="w")
            tk.Label(sub, text=f"{count} videos  •  {uploader}",
                     font=FONTS["small"], bg=COLORS["bg_card"],
                     fg=COLORS["text_muted"]).pack(anchor="w")

            # Scrollable video list
            list_outer = tk.Frame(win, bg=COLORS["bg_primary"])
            list_outer.pack(fill="both", expand=True, padx=16, pady=8)

            canvas = tk.Canvas(list_outer, bg=COLORS["bg_primary"],
                               highlightthickness=0, bd=0)
            sb = tk.Scrollbar(list_outer, orient="vertical", command=canvas.yview)
            inner = tk.Frame(canvas, bg=COLORS["bg_primary"])
            inner.bind("<Configure>", lambda e: canvas.configure(
                scrollregion=canvas.bbox("all")))
            win_id = canvas.create_window((0,0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=sb.set)
            canvas.bind("<Configure>", lambda e: canvas.itemconfig(
                win_id, width=e.width))
            canvas.bind("<MouseWheel>",
                lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))
            sb.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)

            for entry in entries_var:
                var = tk.BooleanVar(value=True)
                check_vars.append(var)
                dur = entry.get("duration", 0)
                dur_str = f"{dur//60}:{dur%60:02d}" if dur else "?:??"
                row = tk.Frame(inner, bg=COLORS["bg_card"],
                               padx=10, pady=5)
                row.pack(fill="x", pady=2)
                tk.Checkbutton(row, variable=var,
                               bg=COLORS["bg_card"],
                               activebackground=COLORS["bg_card"],
                               selectcolor=COLORS["bg_primary"]).pack(side="left")
                tk.Label(row, text=f"[{dur_str}]  {entry.get('title','')[:58]}",
                         font=FONTS["small"], bg=COLORS["bg_card"],
                         fg=COLORS["text_secondary"], anchor="w").pack(
                         side="left", fill="x", expand=True)

            # Select all / none row
            sel_row = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=6)
            sel_row.pack(fill="x")
            def toggle_all(val):
                for v in check_vars: v.set(val)
            self._make_btn(sel_row, "☑ Select All",
                           lambda: toggle_all(True)).pack(side="left", padx=(0,6))
            self._make_btn(sel_row, "☐ Select None",
                           lambda: toggle_all(False)).pack(side="left")

            sel_count_var = tk.StringVar()
            def update_count(*_):
                n = sum(1 for v in check_vars if v.get())
                sel_count_var.set(f"{n} / {count} selected")
            for v in check_vars:
                v.trace_add("write", update_count)
            update_count()
            tk.Label(sel_row, textvariable=sel_count_var, font=FONTS["small"],
                     bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(side="right")

            # Action buttons
            tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x")
            btn_row = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=10)
            btn_row.pack(fill="x")

            def download_selected():
                selected = [e for e, v in zip(entries_var, check_vars) if v.get()]
                if not selected:
                    Toast.show(self, "Select at least one video", "warning")
                    return
                win.destroy()
                self._download_playlist_videos(selected, url)

            self._make_btn(btn_row, f"⬇  Download Selected",
                           download_selected, accent=True).pack(side="left", fill="x", expand=True, padx=(0,8))
            self._make_btn(btn_row, "Cancel", win.destroy).pack(side="right")

        def on_error(err):
            loading_frame.destroy()
            tk.Label(win, text=f"❌  {err[:80]}",
                     font=FONTS["small"], bg=COLORS["bg_primary"],
                     fg=COLORS["danger"], wraplength=560).pack(pady=40, padx=16)
            self._make_btn(win, "Close", win.destroy).pack(pady=8)

        def fetch():
            try:
                from utils.downloader import get_playlist_info
                info = get_playlist_info(url)
                self.after(0, lambda: on_loaded(info))
            except Exception as e:
                err_str = str(e)
                self.after(0, lambda m=err_str: on_error(m))

        threading.Thread(target=fetch, daemon=True).start()

    def _download_playlist_videos(self, entries: list, playlist_url: str):
        """Add selected playlist videos to the batch queue and start processing."""
        if not entries:
            return

        # If batch tab exists, switch to it
        try:
            self.right_tabs.select(2)  # Queue tab
        except Exception:
            pass

        dl_dir = tempfile.mkdtemp(prefix="clipcraft_pl_")
        total  = len(entries)
        Toast.show(self, f"Queueing {total} playlist video{'s' if total != 1 else ''} for download…", "info")
        self._set_status(f"Downloading playlist: 0/{total}…", 0.0)

        def do():
            done = 0
            for i, entry in enumerate(entries):
                if self._cancel.is_set():
                    break
                video_url = entry.get("url", "")
                if not video_url:
                    continue
                title = entry.get("title", f"Video {i+1}")

                def prog(pct, msg, idx=i, t=title):
                    overall = (idx + pct) / total
                    self.after(0, lambda p=overall, m=msg, n=idx, ti=t:
                        self._set_status(f"Playlist {n+1}/{total}: {ti[:30]}…  {m[:40]}", p))

                try:
                    path = download_video(
                        video_url,
                        output_dir=dl_dir,
                        progress_cb=prog,
                        cancel_event=self._cancel,
                    )
                    done += 1
                    # Add to batch queue
                    self.after(0, lambda p=path: self._add_to_batch_queue(p))
                except Exception as e:
                    self.after(0, lambda er=str(e), ti=title:
                        Toast.show(self, f"Skipped '{ti[:30]}': {er[:50]}", "warning"))

            self.after(0, lambda d=done: (
                self._set_status(f"✅ Playlist downloaded: {d}/{total} videos", 1.0),
                Toast.show(self, f"✅ {d}/{total} videos ready in batch queue", "success")
            ))

        threading.Thread(target=do, daemon=True).start()

    def _add_to_batch_queue(self, path: str):
        """Add a video file to the batch queue (used by playlist downloader)."""
        try:
            name = Path(path).name
            item = {"path": path, "done": False, "widget": None}
            self._batch_queue.append(item)
            # Hide empty state label
            try:
                self._batch_empty.pack_forget()
            except Exception:
                pass
            w = BatchQueueItem(self.batch_frame, name)
            w.pack(fill="x", padx=2, pady=2)
            item["widget"] = w
            # Enable Run All button
            try:
                self.run_batch_btn.configure(state="normal")
            except Exception:
                pass
        except Exception as e:
            import sys as _sys
            print(f"[ClipCraft] _add_to_batch_queue: {e}", file=_sys.stderr)

    def _show_download_card(self, status: str, pct: float, speed: str = "", eta: str = ""):
        """Draw the download progress card — always fills full canvas, no text cutoff."""
        c = self.preview_canvas
        c.delete("dl")
        c.update_idletasks()
        cw = max(c.winfo_width(), 400)
        ch = max(c.winfo_height(), 300)
        cx, cy = cw // 2, ch // 2

        # Progress bar — 80% of canvas width, always visible
        bar_w = max(120, int(cw * 0.80))
        bar_h = 8
        bar_x = cx - bar_w // 2
        bar_y = cy - 8

        # Bar track
        c.create_rectangle(bar_x, bar_y, bar_x + bar_w, bar_y + bar_h,
                           fill=COLORS["bg_card"], outline=COLORS["border"],
                           tags="dl")
        # Bar fill
        fill_w = max(6, int(bar_w * min(pct, 1.0)))
        c.create_rectangle(bar_x, bar_y, bar_x + fill_w, bar_y + bar_h,
                           fill=COLORS["accent"], outline="", tags="dl")

        # Title
        c.create_text(cx, cy - 52,
                      text="⬇  Downloading",
                      font=("Segoe UI", 16, "bold"),
                      fill=COLORS["accent_light"], tags="dl")

        # Status — wraps to full canvas width with generous margin
        wrap_w = max(200, cw - 60)
        c.create_text(cx, cy - 28,
                      text=(status[:120] if status else ""),
                      font=("Segoe UI", 9),
                      fill=COLORS["text_secondary"],
                      width=wrap_w, tags="dl")

        # Percentage — large
        c.create_text(cx, cy + 24,
                      text=f"{pct * 100:.0f}%",
                      font=("Segoe UI", 26, "bold"),
                      fill=COLORS["text_primary"], tags="dl")

        # Speed + ETA on same line
        detail = "  ·  ".join(x for x in [speed, (f"ETA {eta}" if eta else "")] if x)
        if detail:
            c.create_text(cx, cy + 56,
                          text=detail,
                          font=("Segoe UI", 9),
                          fill=COLORS["text_muted"], tags="dl")

        # Hint
        c.create_text(cx, cy + 80,
                      text="Press  ✕  to cancel",
                      font=("Segoe UI", 8),
                      fill=COLORS["text_disabled"], tags="dl")

        self._dl_card_cx = cx
        self._dl_card_cy = cy

    def _update_download_card(self, msg: str, pct: float):
        """Update download card in place by simply redrawing with new values."""
        try:
            speed, eta = "", ""
            parts = msg.split("•")
            if len(parts) >= 2:
                speed = parts[1].strip()
            if len(parts) >= 3:
                eta = parts[2].strip().replace("ETA ", "").strip()

            if "Merging" in msg or "merge" in msg.lower():
                status = "⚙  Merging audio + video — almost done…"
                pct    = 0.95
                speed  = ""
                eta    = ""
            elif "complete" in msg.lower():
                status = "✅  Download complete!  Loading video…"
                pct    = 1.0
                speed  = ""
                eta    = ""
            else:
                # Show clean status without the raw percentage already in msg
                status = msg.split("•")[0].strip()

            self._show_download_card(status, pct, speed, eta)
        except Exception:
            pass

    def _finish_download(self, path: str):
        self._busy = False
        self.dl_btn.configure(state="normal")
        self.cancel_dl_btn.configure(state="disabled")
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, self._url_placeholder)
        self.url_entry.configure(fg=COLORS["text_muted"])
        self._set_status("✅ Download complete!", 0.95)
        self._load_video(path)

    def _cancel_download(self):
        self._cancel.set()
        self._set_status("Cancelling...", 0)

    def _cancel_download_done(self):
        self._busy = False
        self.dl_btn.configure(state="normal")
        self.cancel_dl_btn.configure(state="disabled")
        self._set_status("Download cancelled.", 0)
        self._show_drop_hint()

    def _download_error(self, err: str):
        self._busy = False
        self.dl_btn.configure(state="normal")
        self.cancel_dl_btn.configure(state="disabled")
        self._set_status("❌ Download failed", 0)
        messagebox.showerror("Download Failed",
            f"{err[:300]}\n\nMake sure yt-dlp is installed:\n  pip install yt-dlp")

    # ── Video loading ────────────────────────────────────────────────────── #

    def _import_video(self):
        p = filedialog.askopenfilename(
            title="Open Video",
            filetypes=[("Video", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v"), ("All", "*.*")]
        )
        if p: self._load_video(p)

    def _load_video(self, path: str):
        self.video_path = path
        self._set_status(f"Loading: {Path(path).name}...")

        def do():
            try:
                info = vp().get_video_info(path)
                self.video_info = info
                _fd, thumb = tempfile.mkstemp(suffix=".jpg"); os.close(_fd)
                vp().extract_thumbnail(path, thumb, time=min(2.0, info["duration"]))
                self.after(0, lambda: self._on_video_loaded(info, thumb))
            except Exception as e:
                self.after(0, lambda err=str(e): self._set_status(f"Error: {err}"))

        threading.Thread(target=do, daemon=True).start()

    def _on_video_loaded(self, info: dict, thumb: str):
        name = Path(self.video_path).name
        dur  = info.get("duration", 0)
        m, s = int(dur)//60, int(dur)%60
        res  = f"{info.get('width')}×{info.get('height')}"
        fps  = info.get("fps", "?")
        mb   = info.get("size_mb", "?")

        self.info_lbl.configure(
            text=f"📹 {name}  |  {m}:{s:02d}  |  {res}  |  {fps} fps  |  {mb} MB"
        )

        # Defer thumbnail render so canvas has real dimensions
        def show_thumb():
            try:
                from PIL import Image, ImageTk
                img = Image.open(thumb)
                self.update_idletasks()
                cw = max(self.preview_canvas.winfo_width(),  640)
                ch = max(self.preview_canvas.winfo_height(), 360)
                # Scale to fill canvas while keeping aspect ratio
                iw, ih = img.size
                scale  = min(cw / iw, ch / ih)
                nw, nh = int(iw * scale), int(ih * scale)
                img    = img.resize((nw, nh), Image.LANCZOS)
                self._thumb_img = ImageTk.PhotoImage(img)
                self.preview_canvas.delete("all")
                self.preview_canvas.create_image(cw // 2, ch // 2,
                    image=self._thumb_img, anchor="center")
            except Exception as e:
                import sys as _sys
                print(f"[ClipCraft] Thumbnail error: {e}", file=_sys.stderr)
                self._show_preview_msg(f"📹 {name}")

        self.after(150, show_thumb)

        # Wire up all buttons
        self.transcribe_btn.configure(state="normal")
        # Enable "Find Clips" immediately — visual mode works without transcript
        self.analyze_btn.configure(state="normal")
        try:
            self._play_btn.configure(state="normal")
            self.enhance_btn.configure(state="normal")
        except Exception:
            pass

        self._set_status(f"✅ Loaded: {name}  ({m}:{s:02d})", 0)
        self.after(200, self._draw_timeline)

        if self.settings.get("auto_transcribe"):
            self.after(400, self._run_transcription)

    def _show_preview_msg(self, msg: str):
        self.preview_canvas.delete("all")
        cw = self.preview_canvas.winfo_width() or 700
        ch = self.preview_canvas.winfo_height() or 400
        self.preview_canvas.create_text(cw//2, ch//2, text=msg,
            font=("Segoe UI", 14), fill=COLORS["accent_light"],
            justify="center", tags="msg")

    def _show_drop_hint(self):
        self.preview_canvas.delete("all")
        cw = self.preview_canvas.winfo_width() or 700
        ch = self.preview_canvas.winfo_height() or 400
        self._drop_tag = self.preview_canvas.create_text(
            cw//2, ch//2,
            text="⚡  ClipCraft AI\n\nDrop a video file here\n— or —\nPaste a URL above\n— or —\n📂 Open Video",
            font=("Segoe UI", 15), fill=COLORS["text_muted"],
            justify="center")

    # ── Transcription ────────────────────────────────────────────────────── #

    def _run_transcription(self):
        if not self.video_path or self._busy:
            return
        self._busy = True
        self.transcribe_btn.configure(state="disabled")
        self.analyze_btn.configure(state="disabled")

        # Show processing state in clip panel immediately
        model = self.settings.get("whisper_model", "tiny")
        self._show_clip_panel_processing(f"Transcribing with {model} model…")

        # Build Opus-style processing modal
        name     = Path(self.video_path).name
        dur      = self.video_info.get("duration", 0) if self.video_info else 0
        dur_str  = f"{int(dur)//60}:{int(dur)%60:02d}" if dur else "?"
        target   = self.dur_var.get()

        modal = ProcessingModal(self, "Your video is processing...")
        modal.log(f"Fetching video  \"{name}\"", color=COLORS["accent_light"], bold=True)
        modal.log(f"Duration: {dur_str}  |  Model: {model}  |  Target clips: {target}")
        modal.log(f"Preferred clip length: {target}")
        modal.log("")
        modal.log("Extracting audio track...", color=COLORS["text_secondary"])

        cancel_event = self._cancel
        cancel_event.clear()
        modal.set_cancel_callback(cancel_event.set)

        def do():
            try:
                t = get_transcriber()

                def prog(pct, msg):
                    if cancel_event.is_set():
                        return
                    # Use full 0.0–0.9 range for transcription so bar actually moves
                    # Reserve 0.9–1.0 for clip detection
                    scaled = 0.05 + pct * 0.85
                    self.after(0, lambda p=scaled, m=msg: (
                        modal.set_progress(p, m) if modal._alive else None,
                        modal.log(m, color=COLORS["warning"] if pct < 0.5
                                  else COLORS["success"]) if modal._alive else None
                    ))

                t.load_model(prog)

                if cancel_event.is_set():
                    self.after(0, lambda: (
                        modal.finish(False) if modal._alive else None,
                        self._on_cancel()
                    ))
                    return

                # Show "working" pulse on the modal while large models transcribe
                def _pulse(step=0):
                    if not modal._alive or cancel_event.is_set():
                        return
                    dots = "⣾⣽⣻⢿⡿⣟⣯⣷"
                    try:
                        modal._status_lbl.configure(
                            text=f"Transcribing {dots[step % len(dots)]} "
                                 f"(this may take a few minutes for large models)")
                    except Exception:
                        return
                    modal.after(180, lambda: _pulse(step + 1))

                self.after(0, _pulse)

                transcript = t.transcribe(self.video_path, prog,
                                          cancel_event=cancel_event)
                self.transcript = transcript
                self.after(0, lambda: self._on_transcribed(modal))

            except InterruptedError:
                self.after(0, lambda: (
                    modal.log("✕  Cancelled by user.", color=COLORS["danger"]),
                    modal.finish(False),
                    self._on_cancel()
                ))
            except Exception as e:
                err = str(e)
                self.after(0, lambda m=modal, er=err: (
                    m.log(f"Error: {er}", color=COLORS["danger"]),
                    m.finish(False),
                    self._on_error(f"Transcription: {er}")
                ))

        threading.Thread(target=do, daemon=True).start()

    def _on_transcribed(self, modal: "ProcessingModal" = None):
        if self._plugins and self.transcript:
            try:
                self.transcript = self._plugins.run_on_transcript_ready(
                    self.transcript, self.video_path or "")
            except Exception as e:
                print(f"[Plugin] transcript hook error: {e}", file=sys.stderr)

        wc       = self.transcript.get("word_count", 0)
        segs     = len(self.transcript.get("segments", []))
        lang     = self.transcript.get("language", "en").upper()
        backend  = self.transcript.get("backend", "whisper")
        speakers = self.transcript.get("speakers", [])
        has_diar = self.transcript.get("has_diarization", False)

        if modal:
            modal.log(f"✅  {segs} segments  ·  ~{wc} words  ·  {lang}",
                      color=COLORS["success"], bold=True)
            modal.log(f"Backend: {backend}")
            if has_diar and speakers:
                modal.log(f"Speakers detected: {', '.join(speakers)}",
                          color=COLORS["accent_light"])
            modal.log("")
            modal.log("Detecting viral moments...", color=COLORS["warning"])

        spk_str = f"  ·  {len(speakers)} speakers" if has_diar and speakers else ""
        self._set_status(
            f"✅ Transcript  ·  {segs} segments  ·  ~{wc} words  ·  {lang}{spk_str}", 0.6)
        self.transcribe_btn.configure(state="normal")
        self.analyze_btn.configure(state="normal")
        try:
            self._transcript_btn.configure(state="normal")
            self.find_hook_btn.configure(state="normal")
        except Exception:
            pass
        # Update clip panel to show detection phase
        self._show_clip_panel_processing("Detecting viral moments…")
        self._busy = False
        self._run_analysis(modal=modal)

    # ── Clip Analysis ────────────────────────────────────────────────────── #

    def _run_analysis(self, modal: "ProcessingModal" = None):
        if self._busy:
            if modal: modal.finish(False)
            return

        mode   = getattr(self, "_clip_mode", None)
        mode   = mode.get() if mode else "speech"
        prompt = ""
        try:
            p = self._prompt_var.get().strip()
            if p and not p.startswith("e.g."):
                prompt = p
        except Exception:
            pass

        # Visual/Both modes don't need a transcript
        if mode == "speech" and not self.transcript:
            if modal: modal.finish(False)
            return

        self._busy = True
        self._set_status("🔍 Detecting viral clips…", 0.65)

        def do():
            try:
                dur_map   = {"15s":15,"30s":30,"60s":60,"90s":90}
                target    = dur_map.get(self.dur_var.get(), 60)
                custom_kw = self.settings.get("custom_keywords", [])

                def prog(pct, msg):
                    overall = 0.6 + pct * 0.4
                    self.after(0, lambda p=overall, m=msg: self._set_status(m, p))
                    if modal:
                        self.after(0, lambda p=overall, m=msg: (
                            modal.set_progress(p, m),
                            modal.log(f"  {m}", color=COLORS["text_secondary"])
                            if any(k in m for k in ("Found","Scoring","complete","ClipAnything")) else None
                        ))

                speech_clips = []
                visual_clips = []

                # ── Speech-based detection ────────────────────────────────
                if mode in ("speech", "both") and self.transcript:
                    detector = ClipDetector(
                        target_duration=target,
                        min_duration=max(target//3, 10),
                        max_duration=min(target*2, 120),
                        top_n=self.settings.get("top_clips", 10),
                        custom_keywords=custom_kw,
                    )
                    speech_clips = detector.detect_clips(self.transcript, progress_cb=prog)

                    # Apply text prompt filtering if provided
                    if prompt and speech_clips:
                        speech_clips = detector.search_clips(
                            self.transcript, prompt,
                            top_n=self.settings.get("top_clips", 10))

                # ── Visual detection (ClipAnything) ───────────────────────
                if mode in ("visual", "both") and self.video_path:
                    if modal:
                        self.after(0, lambda: modal.log(
                            "⚡ ClipAnything: analyzing video frames…",
                            color=COLORS["accent_light"], bold=True))
                    from core.clip_anything import detect_clips_visual
                    raw_visual = detect_clips_visual(
                        self.video_path,
                        prompt=prompt,
                        target_duration=float(target),
                        top_n=self.settings.get("top_clips", 10),
                        progress_cb=prog,
                        cancel_event=self._cancel,
                    )
                    # Convert visual dicts to ClipSuggestion objects
                    for d in raw_visual:
                        c = ClipSuggestion()
                        for k, v in d.items():
                            if hasattr(c, k):
                                setattr(c, k, v)
                        # Synthesize score fields
                        c.hook_score      = d.get("motion_score", 50)
                        c.energy_score    = min(d.get("scene_cuts", 3) * 15, 100)
                        c.density_score   = 60.0
                        c.complete_score  = 60.0
                        c.sentiment_score = 50.0
                        c.pacing_score    = 60.0
                        visual_clips.append(c)

                # ── Merge modes ───────────────────────────────────────────
                if mode == "both":
                    # Interleave: alternating speech and visual, prefer higher score
                    merged = speech_clips + visual_clips
                    merged.sort(key=lambda c: c.virality_score, reverse=True)
                    # Re-NMS across merged set
                    seen, final_clips = [], []
                    for c in merged:
                        overlap = any(
                            abs(c.start - s) < target * 0.4
                            for s in seen)
                        if not overlap:
                            final_clips.append(c)
                            seen.append(c.start)
                        if len(final_clips) >= self.settings.get("top_clips", 10):
                            break
                    clips = final_clips
                elif mode == "visual":
                    clips = visual_clips
                else:
                    clips = speech_clips

                # Re-number IDs
                for i, c in enumerate(clips):
                    c.id = i + 1

                self.clips = clips

                if modal:
                    top = clips[0] if clips else None
                    mode_label = {"speech":"🎙 Speech","visual":"👁 Visual","both":"⚡ Both"}.get(mode, mode)
                    self.after(0, lambda c=clips, t=top: (
                        modal.log(""),
                        modal.log(
                            f"Found {len(c)} clips  [{mode_label}]  "
                            f"Top: {t.virality_score:.0f}/100 {t.tier}-Tier" if t
                            else "No clips found — try a different mode or duration",
                            color=COLORS["success"] if c else COLORS["warning"],
                            bold=True
                        ),
                        modal.finish(bool(c))
                    ))

                self.after(0, lambda c=clips: self._on_clips(c))
            except Exception as e:
                err = str(e)
                if modal:
                    self.after(0, lambda m=modal, er=err: (
                        m.log(f"Error: {er}", color=COLORS["danger"]),
                        m.finish(False)
                    ))
                self.after(0, lambda er=err: self._on_error(f"Analysis: {er}"))

        threading.Thread(target=do, daemon=True).start()

    def _run_ai_metadata(self):
        if not self.clips or self._busy:
            return
        self._busy = True
        self.ai_btn.configure(state="disabled")
        self._set_status("✨ Generating AI titles & descriptions…", 0.1)

        def do():
            try:
                from core.clip_detector import ClipDetector
                detector = ClipDetector()
                vt       = Path(self.video_path).stem if self.video_path else ""

                def prog(pct, msg):
                    self.after(0, lambda p=pct, m=msg: self._set_status(m, p))

                clips = detector.generate_ai_metadata(self.clips, vt, prog)
                self.clips = clips
                self.after(0, lambda c=clips: self._on_clips(c, refresh_only=True))
            except Exception as e:
                self.after(0, lambda err=str(e): self._on_error(f"AI metadata: {err}"))

        threading.Thread(target=do, daemon=True).start()

    def _search_clips(self):
        query = self.search_var.get().strip()
        if not query or not self.transcript:
            return
        if self._busy:
            return
        self._busy = True
        self._set_status(f"🔍 Searching for '{query}'…", 0.3)

        def do():
            try:
                from core.clip_detector import ClipDetector
                det = ClipDetector(
                    target_duration=int(self.dur_var.get().replace("s", "")),
                    top_n=self.settings.get("top_clips", 10)
                )
                clips = det.search_clips(self.transcript, query)
                self.clips = clips
                self.after(0, lambda c=clips: self._on_clips(c))
            except Exception as e:
                self.after(0, lambda err=str(e): self._on_error(f"Search failed: {err}"))

        threading.Thread(target=do, daemon=True).start()

    def _reanalyze(self):
        if self.transcript:
            self._run_analysis()

    def _on_clips(self, clips: list, refresh_only: bool = False):
        # Run plugin on_clips_found hooks — plugins can filter/boost clips
        if self._plugins and clips and not refresh_only:
            try:
                clips = self._plugins.run_on_clips_found(
                    clips, self.transcript or {}, self.video_path or "")
                # Re-sort after plugins may have adjusted scores
                clips = sorted(clips, key=lambda c: c.virality_score, reverse=True)
                self.clips = clips
            except Exception as e:
                print(f"[Plugin] clips hook error: {e}", file=sys.stderr)

        for w in self.clip_frame.winfo_children():
            w.destroy()
        self.clip_cards = []

        if not clips:
            tk.Label(self.clip_frame,
                     text="No clips found.\nTry adjusting duration or transcribing first.",
                     font=FONTS["body"], bg=COLORS["bg_surface"],
                     fg=COLORS["text_muted"], justify="center").pack(pady=60)
        else:
            for clip in clips:
                card = ClipCard(
                    self.clip_frame, clip,
                    on_select=self._select_clip,
                    on_export=self._export_clip
                )
                card.pack(fill="x", padx=4, pady=2)
                # Thin separator below each card
                tk.Frame(self.clip_frame, bg=COLORS["border"],
                         height=1).pack(fill="x", padx=4)
                self.clip_cards.append(card)

        tier_counts = {}
        for c in clips:
            tier_counts[c.tier] = tier_counts.get(c.tier, 0) + 1
        tier_str  = "  ".join(f"{t}×{n}" for t, n in sorted(tier_counts.items()))
        top_score = f"{clips[0].virality_score:.0f}" if clips else "—"

        self.clip_count_lbl.configure(text=f"{len(clips)} clips")
        self.export_all_btn.configure(state="normal" if clips else "disabled")
        self.ai_btn.configure(state="normal" if clips else "disabled")
        try:
            self._transcript_btn.configure(state="normal" if self.transcript else "disabled")
        except Exception:
            pass
        self._set_status(
            f"✅ {len(clips)} clips  •  Top: {top_score}/100  •  {tier_str}", 1.0)
        self._busy = False

        if clips and not refresh_only:
            top = clips[0]
            Toast.show(self, f"Found {len(clips)} clips! Top: {top.tier}-Tier {top.virality_score:.0f}/100", "success")
        # Redraw timeline with new clip positions
        self.after(50, self._draw_timeline)

    # ── Clip Selection ───────────────────────────────────────────────────── #

    def _select_clip(self, clip: ClipSuggestion):
        self.selected_clip = clip
        for card in self.clip_cards:
            card.select(card.clip.id == clip.id)

        detail = (
            f"Clip #{clip.id}  •  {clip.tier}-Tier  •  "
            f"{clip.virality_score:.0f}/100  •  "
            f"{clip.timecode}  ({clip.duration:.0f}s)  •  {clip.genre}"
        )
        self.clip_detail_lbl.configure(text=detail)
        self.export_one_btn.configure(state="normal")
        try:
            self._play_btn.configure(state="normal")
        except Exception:
            pass
        # Redraw timeline to highlight selected clip
        self.after(10, self._draw_timeline)

        # Show static thumbnail in main canvas (background thread)
        if self.video_path:
            def do(c=clip):
                _fd, thumb = tempfile.mkstemp(suffix=".jpg"); os.close(_fd)
                try:
                    vp().extract_best_thumbnail(
                        self.video_path, thumb,
                        c.start, c.end, size=(640, 360)
                    )
                    self.after(0, lambda t=thumb, cl=c: self._show_clip_thumbnail(t, cl))
                except Exception as e:
                    import sys
                    print(f"[ClipCraft] Thumbnail extract failed: {e}", file=sys.stderr)
            threading.Thread(target=do, daemon=True).start()

    def _open_preview_player(self, clip: ClipSuggestion = None):
        """Open the real video preview player for the given clip."""
        clip = clip or self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip first", "warning")
            return
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning")
            return
        try:
            subprocess.run(["ffmpeg", "-version"],
                           capture_output=True, check=True, timeout=3)
        except Exception:
            Toast.show(self, "FFmpeg not found — preview requires FFmpeg in PATH", "error")
            return
        ClipPreviewPlayer(self, self.video_path, clip)

    def _show_clip_thumbnail(self, thumb: str, clip: ClipSuggestion):
        try:
            from PIL import Image, ImageTk, ImageDraw
            img = Image.open(thumb)
            self.update_idletasks()
            cw  = max(self.preview_canvas.winfo_width(),  640)
            ch  = max(self.preview_canvas.winfo_height(), 360)

            # Scale to fill canvas keeping aspect ratio
            iw, ih = img.size
            scale  = min(cw / iw, ch / ih)
            nw, nh = int(iw * scale), int(ih * scale)
            img    = img.resize((nw, nh), Image.LANCZOS)

            # Tier badge overlay
            draw   = ImageDraw.Draw(img)
            tier_c = ClipCard.TIER_COLORS.get(clip.tier, "#666666")
            draw.rectangle([6, 6, 160, 32], fill=(0, 0, 0, 180))
            draw.text((10, 9),
                f"#{clip.id}  {clip.tier}-Tier  {clip.virality_score:.0f}/100",
                fill=tier_c)

            self._preview_img = ImageTk.PhotoImage(img)
            self.preview_canvas.delete("all")
            self.preview_canvas.create_image(cw // 2, ch // 2,
                image=self._preview_img, anchor="center")
        except Exception as e:
            import sys as _sys
            print(f"[ClipCraft] Clip thumbnail failed: {e}", file=_sys.stderr)
        finally:
            try:
                if thumb and os.path.exists(thumb):
                    os.remove(thumb)
            except OSError:
                pass

    # ── Export ───────────────────────────────────────────────────────────── #

    def _export_selected(self):
        if self.selected_clip:
            self._export_clips([self.selected_clip])

    def _export_clip(self, clip: ClipSuggestion):
        self._export_clips([clip])

    def _export_all(self):
        if self.clips:
            self._export_clips(self.clips)

    def _export_clips(self, clips: list):
        """
        Export clips with GPU acceleration and parallel processing.
        Uses NVENC when available (RTX 4070 = ~10x faster than CPU).
        Clips export in parallel up to MAX_PARALLEL workers.
        """
        if not self.video_path or self._busy:
            return
        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        self._busy = True
        self.export_all_btn.configure(state="disabled")
        self.export_one_btn.configure(state="disabled")
        self.exp_pct_var.set(0)

        # Show GPU status in export panel
        gpu_info = vp().detect_gpu_encoder()
        gpu_label = f"⚡ {gpu_info['name']}" if gpu_info["available"] else "CPU"
        self.after(0, lambda: self.exp_status.configure(
            text=f"Preparing {len(clips)} clips  •  {gpu_label}"))

        def do():
            total      = len(clips)
            success    = 0
            temp_files = []
            lock       = threading.Lock()

            # Determine parallelism:
            # GPU: up to 3 parallel (NVENC supports multiple streams)
            # CPU: up to 2 parallel (avoids thermal throttle)
            MAX_PARALLEL = 3 if gpu_info["available"] else 2

            # Pre-generate all caption files (fast, CPU)
            cap_files = {}
            for clip in clips:
                if self.burn_captions_var.get() and self.transcript and clip.segments:
                    try:
                        _fd, cap_path = tempfile.mkstemp(suffix=".ass")
                        os.close(_fd)
                        temp_files.append(cap_path)
                        hook = (clip.ai_hook or clip.ai_title or "")[:60]
                        vp().generate_ass_subtitles(
                            clip.segments, cap_path,
                            style_name=self.caption_var.get(),
                            words_per_line=self.settings.get("words_per_line", 3),
                            clip_offset=clip.start,
                            clip_duration=clip.duration,
                            hook_text=hook,
                            hook_duration=2.5,
                            show_watermark=True,
                        )
                        cap_files[clip.id] = cap_path
                    except Exception as e:
                        import sys
                        print(f"[ClipCraft] Caption gen {clip.id}: {e}", file=sys.stderr)

            brand = _brand_mgr.get_active()
            logo  = (brand.logo_path if brand and brand.logo_path
                     and os.path.exists(brand.logo_path) else None)

            # Build output paths
            stem     = Path(self.video_path).stem
            job_list = []
            for clip in clips:
                fn  = f"{stem}_clip{clip.id:02d}_{clip.virality_score:.0f}_{clip.tier}.mp4"
                fn  = "".join(c if c.isalnum() or c in "-_. " else "_" for c in fn)
                out = os.path.join(out_dir, fn)
                job_list.append((clip, out))

            # Parallel export with semaphore
            sem      = threading.Semaphore(MAX_PARALLEL)
            done_evt = threading.Event()
            done_count = [0]

            def export_one(idx, clip, out_path):
                nonlocal success
                with sem:
                    cap = cap_files.get(clip.id)

                    def prog(pct, msg):
                        with lock:
                            overall = ((done_count[0] + pct) / total) * 100
                        self.after(0, lambda p=overall, m=msg, n=idx: (
                            self.exp_pct_var.set(p),
                            self.exp_status.configure(
                                text=f"Clip {n+1}/{total}: {m}  •  {gpu_label}")
                        ))

                    try:
                        ok = vp().extract_clip(
                            self.video_path, out_path,
                            clip.start, clip.end,
                            aspect=self.aspect_var.get(),
                            quality=self.quality_var.get(),
                            caption_file=cap,
                            watermark=logo,
                            use_face_track=self.face_track_var.get(),
                            progress_cb=prog,
                        )
                        with lock:
                            if ok:
                                success += 1
                            done_count[0] += 1
                    except Exception as e:
                        with lock:
                            done_count[0] += 1
                        self.after(0, lambda err=str(e):
                            self.exp_status.configure(text=f"Error: {err[:80]}"))
                    finally:
                        if done_count[0] >= total:
                            done_evt.set()

            threads = []
            for idx, (clip, out_path) in enumerate(job_list):
                t = threading.Thread(
                    target=export_one, args=(idx, clip, out_path), daemon=True)
                threads.append(t)
                t.start()

            # Wait for all to complete
            done_evt.wait(timeout=3600)
            for t in threads:
                t.join(timeout=5)

            # Cleanup caption files
            for tf in temp_files:
                try:
                    if os.path.exists(tf):
                        os.remove(tf)
                except OSError:
                    pass

            self.after(0, lambda s=success: self._export_done(s, total, out_dir))

        threading.Thread(target=do, daemon=True).start()


    def _export_done(self, success: int, total: int, out_dir: str):
        self._busy = False
        self.exp_pct_var.set(100)
        self.export_all_btn.configure(state="normal" if self.clips else "disabled")
        self.exp_status.configure(text=f"✅ {success}/{total} clips exported")
        self._set_status(f"Export done: {success}/{total} clips → {Path(out_dir).name}/")
        Toast.show(self, f"✅ {success}/{total} clips exported!", "success")

        # Run plugin export done hooks
        if self._plugins:
            try:
                self._plugins.run_on_all_exports_done(success, total, out_dir)
            except Exception:
                pass

        # Open folder — respect setting (default True) or ask
        open_dir = self.settings.get("open_dir_after_export", True)
        if open_dir:
            import platform as _plat
            try:
                p = _plat.system()
                if p == "Windows":   os.startfile(out_dir)
                elif p == "Darwin":  __import__("subprocess").run(["open", out_dir])
                else:                __import__("subprocess").run(["xdg-open", out_dir])
            except Exception:
                pass

    # ── Batch Queue ──────────────────────────────────────────────────────── #

    def _add_to_batch(self):
        paths = filedialog.askopenfilenames(
            title="Add Videos to Batch",
            filetypes=[("Video", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v")]
        )
        for path in paths:
            name = Path(path).name
            item = BatchQueueItem(self.batch_frame, name)
            item.pack(fill="x", pady=2)
            self._batch_queue.append({"path": path, "widget": item, "done": False})
            self._batch_empty.pack_forget()

        if self._batch_queue:
            self.run_batch_btn.configure(state="normal")

    def _run_batch(self):
        if not self._batch_queue or self._busy:
            return
        self._busy = True
        self.run_batch_btn.configure(state="disabled")

        def do():
            from core.transcriber import Transcriber
            from core.clip_detector import ClipDetector

            t   = get_transcriber()
            det = ClipDetector(
                target_duration=int(self.dur_var.get().replace("s","")),
                top_n=self.settings.get("top_clips", 10)
            )
            out_dir    = self.out_dir_var.get()
            os.makedirs(out_dir, exist_ok=True)
            temp_files = []

            try:
                for item in self._batch_queue:
                    if item["done"]: continue
                    w         = item["widget"]
                    item_path = item["path"]   # Capture locally — avoids late-binding lambda bug
                    item_name = Path(item_path).name
                    self.after(0, lambda wi=w: wi.set_status("processing", 0))
                    try:
                        self.after(0, lambda nm=item_name: self._set_status(
                            f"Batch: transcribing {nm}…"))
                        transcript = t.transcribe(item_path)
                        clips      = det.detect_clips(transcript)

                        for j, clip in enumerate(clips):
                            fn  = f"batch_{Path(item_path).stem}_clip{clip.id:02d}.mp4"
                            fn  = "".join(c if c.isalnum() or c in "-_. " else "_" for c in fn)
                            out = os.path.join(out_dir, fn)
                            cap = None
                            if clip.segments:
                                try:
                                    _fd3, cap = tempfile.mkstemp(suffix=".ass"); os.close(_fd3)
                                    temp_files.append(cap)
                                    vp().generate_ass_subtitles(
                                        clip.segments, cap,
                                        style_name=self.caption_var.get(),
                                        words_per_line=self.settings.get("words_per_line", 3),
                                        clip_offset=clip.start,
                                        clip_duration=clip.duration,
                                        hook_text=(clip.ai_hook or clip.ai_title or "")[:60],
                                        hook_duration=2.5,
                                        show_watermark=True,
                                    )
                                except Exception as ce:
                                    import sys
                                    print(f"[ClipCraft] Batch caption failed: {ce}", file=sys.stderr)
                                    cap = None

                            try:
                                vp().extract_clip(
                                    item_path, out,
                                    clip.start, clip.end,
                                    aspect=self.aspect_var.get(),
                                    quality=self.quality_var.get(),
                                    caption_file=cap,
                                    use_face_track=self.face_track_var.get(),
                                )
                            except Exception as ee:
                                import sys
                                print(f"[ClipCraft] Batch clip export failed: {ee}", file=sys.stderr)

                            pct = (j+1) / max(len(clips), 1)
                            self.after(0, lambda wi=w, p=pct: wi.set_status("processing", p))

                        item["done"] = True
                        self.after(0, lambda wi=w: wi.set_status("done", 1.0))
                    except Exception as e:
                        import sys
                        print(f"[ClipCraft] Batch item failed: {e}", file=sys.stderr)
                        self.after(0, lambda wi=w: wi.set_status("error", 0))
            except Exception as fatal:
                self.after(0, lambda err=str(fatal): self._set_status(f"❌ Batch error: {err}"))
            finally:
                # Guaranteed cleanup — no matter what happens above
                for tf in temp_files:
                    try:
                        if os.path.exists(tf):
                            os.remove(tf)
                    except OSError:
                        pass
                self.after(0, lambda: (
                    setattr(self, "_busy", False),
                    self.run_batch_btn.configure(state="normal"),
                    self._set_status("✅ Batch processing complete!")
                ))

        threading.Thread(target=do, daemon=True).start()

    # ── Project Save / Load ──────────────────────────────────────────────── #

    def _save_project(self):
        if not self.video_path or not self.transcript:
            Toast.show(self,
                                "Transcribe a video first, then save.")
            return
        name = Path(self.video_path).stem
        try:
            from utils.project_manager import save_project
            path = save_project(
                name, self.video_path,
                self.transcript,
                [c.to_dict() for c in self.clips],
                self._collect_settings()
            )
            self._set_status(f"💾 Project saved: {Path(path).name}")
            Toast.show(self, f"Project saved: {Path(path).name}", "success")
        except Exception as e:
            messagebox.showerror("Save Failed", str(e))

    def _load_project(self):
        from utils.project_manager import list_projects, load_project
        projects = list_projects()
        if not projects:
            Toast.show(self, "No saved projects found", "info")
            return

        win = tk.Toplevel(self)
        win.transient(self)
        win.title("Load Project")
        win.configure(bg=COLORS["bg_surface"])
        win.geometry("500x400")

        tk.Label(win, text="Select a project:", font=FONTS["h2"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"],
                 pady=12, padx=16).pack(anchor="w")

        lb_frame = tk.Frame(win, bg=COLORS["bg_surface"])
        lb_frame.pack(fill="both", expand=True, padx=16)
        lb = tk.Listbox(lb_frame, bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                        selectbackground=COLORS["accent"], font=FONTS["body"],
                        relief="flat", bd=0)
        for p in projects:
            lb.insert("end", f"{p['name']}  •  {p['clips']} clips  •  {p['video']}")
        lb.pack(fill="both", expand=True)

        def do_load():
            sel = lb.curselection()
            if not sel: return
            data = load_project(projects[sel[0]]["path"])
            self.video_path = data.get("video_path", "")
            self.transcript = data.get("transcript", {})
            # Rebuild clips from saved dicts
            from core.clip_detector import ClipSuggestion
            self.clips = []
            for cd in data.get("clips", []):
                c = ClipSuggestion(**{k: cd.get(k, v)
                    for k, v in ClipSuggestion.__dataclass_fields__.items()})
                self.clips.append(c)
            self._on_clips(self.clips)
            self._set_status(f"📁 Project loaded: {data.get('name')}")
            win.destroy()

        self._make_btn(win, "📂 Load Selected", do_load, accent=True).pack(pady=12)

    # ── Brand Templates ──────────────────────────────────────────────────── #

    def _open_brand(self):
        win = tk.Toplevel(self)
        win.transient(self)
        win.title("Brand Templates")
        win.configure(bg=COLORS["bg_surface"])
        win.geometry("480x520")

        tk.Label(win, text="🎨 Brand Templates", font=FONTS["h1"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"],
                 pady=14, padx=16).pack(anchor="w")
        tk.Label(win,
            text="Apply your brand identity (logo, colors, watermark) to every export.",
            font=FONTS["small"], bg=COLORS["bg_surface"],
            fg=COLORS["text_muted"], padx=16).pack(anchor="w")
        tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x", pady=8)

        active = _brand_mgr.get_active()
        form = tk.Frame(win, bg=COLORS["bg_surface"], padx=16)
        form.pack(fill="x")

        # Logo
        tk.Label(form, text="Logo / Watermark (PNG):", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(anchor="w", pady=(8,2))
        logo_row = tk.Frame(form, bg=COLORS["bg_surface"])
        logo_row.pack(fill="x")
        logo_var = tk.StringVar(value=active.logo_path if active else "")
        tk.Entry(logo_row, textvariable=logo_var,
                 font=FONTS["small"], bg=COLORS["bg_input"],
                 fg=COLORS["text_primary"], relief="flat",
                 insertbackground="white").pack(side="left", fill="x", expand=True)
        tk.Button(logo_row, text="Browse", font=FONTS["small"],
                  bg=COLORS["bg_card_hover"], fg=COLORS["text_primary"],
                  relief="flat", bd=0, padx=8, cursor="hand2",
                  command=lambda: logo_var.set(
                      filedialog.askopenfilename(
                          filetypes=[("PNG", "*.png"), ("Image", "*.png *.jpg")]
                      ) or logo_var.get()
                  )).pack(side="right", padx=(4,0))

        # Caption style
        tk.Label(form, text="Default Caption Style:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(anchor="w", pady=(12,2))
        cap_var = tk.StringVar(value=active.caption_style if active else "Opus Bold")
        self._dropdown(form, cap_var,
                       list(vp().CAPTION_STYLES.keys())).pack(fill="x")

        # Watermark position
        tk.Label(form, text="Watermark Position:", font=FONTS["small"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_muted"]).pack(anchor="w", pady=(12,2))
        pos_var = tk.StringVar(value=active.watermark_pos if active else "bottom_right")
        self._dropdown(form, pos_var,
                       ["bottom_right","bottom_left","top_right","top_left"]).pack(fill="x")

        def save_brand():
            if active:
                _brand_mgr.update_template(
                    active.name,
                    logo_path=logo_var.get(),
                    caption_style=cap_var.get(),
                    watermark_pos=pos_var.get(),
                )
            Toast.show(self, "Brand template saved!", "success")
            win.destroy()

        self._make_btn(win, "💾 Save Brand Template", save_brand,
                       accent=True).pack(fill="x", padx=16, pady=16)

    # ── Settings ─────────────────────────────────────────────────────────── #

    def _open_settings(self):
        win = tk.Toplevel(self)
        win.transient(self)
        win.title("Settings — ClipCraft AI v2")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("560x680")
        win.resizable(False, False)

        from core.transcriber import MODELS, MODEL_INFO, SUPPORTED_LANGUAGES

        # ── Scrollable wrapper using a Frame + Canvas ──────────────────────
        outer = tk.Frame(win, bg=COLORS["bg_primary"])
        outer.pack(fill="both", expand=True)

        canvas = tk.Canvas(outer, bg=COLORS["bg_primary"],
                           highlightthickness=0, bd=0)
        sb = tk.Scrollbar(outer, orient="vertical", command=canvas.yview,
                          bg=COLORS["bg_card"])
        inner = tk.Frame(canvas, bg=COLORS["bg_primary"])

        def on_configure(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
            # Make inner frame fill canvas width
            canvas.itemconfig(win_id, width=canvas.winfo_width())

        inner.bind("<Configure>", on_configure)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(
            win_id, width=e.width))
        canvas.bind("<MouseWheel>",
            lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))

        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        # ── Helper: section header ─────────────────────────────────────────
        def section(title):
            tk.Frame(inner, bg=COLORS["border"], height=1).pack(
                fill="x", padx=0, pady=0)
            tk.Label(inner, text=title, font=FONTS["h3"],
                     bg=COLORS["accent_glow"], fg=COLORS["accent_light"],
                     padx=16, pady=6, anchor="w").pack(fill="x")

        # ── Helper: label + widget row ────────────────────────────────────
        def row(lbl_text, widget_fn, hint=""):
            r = tk.Frame(inner, bg=COLORS["bg_primary"], padx=16, pady=5)
            r.pack(fill="x")
            tk.Label(r, text=lbl_text, font=FONTS["small"],
                     bg=COLORS["bg_primary"], fg=COLORS["text_secondary"],
                     width=20, anchor="w").pack(side="left")
            w = widget_fn(r)
            w.pack(side="left", fill="x", expand=True)
            if hint:
                tk.Label(r, text=hint, font=FONTS["micro"],
                         bg=COLORS["bg_primary"],
                         fg=COLORS["text_disabled"]).pack(side="left", padx=(6,0))

        # ── Helper: checkbox row ───────────────────────────────────────────
        def checkbox(lbl_text, var):
            r = tk.Frame(inner, bg=COLORS["bg_primary"], padx=16, pady=3)
            r.pack(fill="x")
            tk.Checkbutton(r, text=lbl_text, variable=var,
                           font=FONTS["small"],
                           bg=COLORS["bg_primary"], fg=COLORS["text_secondary"],
                           selectcolor=COLORS["bg_card"],
                           activebackground=COLORS["bg_primary"],
                           activeforeground=COLORS["text_primary"]).pack(anchor="w")

        # ═══ TRANSCRIPTION ════════════════════════════════════════════════
        section("🎙  Transcription")

        model_var = tk.StringVar(value=self.settings.get("whisper_model", "tiny"))
        if model_var.get() not in MODELS:
            model_var.set("tiny")

        def make_model_om(parent):
            om = tk.OptionMenu(parent, model_var, *MODELS)
            om.configure(bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                         relief="flat", font=FONTS["small"],
                         highlightthickness=0, anchor="w",
                         activebackground=COLORS["bg_card_hover"])
            om["menu"].configure(bg=COLORS["bg_input"],
                                 fg=COLORS["text_primary"],
                                 activebackground=COLORS["accent"],
                                 font=FONTS["small"])
            return om

        row("Whisper model", make_model_om)

        # Model info label — updates live as dropdown changes
        info_frame = tk.Frame(inner, bg=COLORS["bg_card"], padx=16, pady=6)
        info_frame.pack(fill="x", padx=16, pady=2)
        info_lbl = tk.Label(info_frame, text="",
                            font=FONTS["micro"], bg=COLORS["bg_card"],
                            fg=COLORS["text_muted"], anchor="w", justify="left")
        info_lbl.pack(fill="x")

        def refresh_model_info(*_):
            m    = model_var.get()
            info = MODEL_INFO.get(m, {})
            info_lbl.configure(
                text=(f"  {m}  •  {info.get('size','')}  •  "
                      f"Speed: {info.get('speed','')}  •  "
                      f"Accuracy: {info.get('accuracy','')}  •  "
                      f"{info.get('note','')}"))
        model_var.trace_add("write", refresh_model_info)
        refresh_model_info()

        langs = list(SUPPORTED_LANGUAGES.keys())
        lang_var = tk.StringVar(value=self.settings.get("language", "Auto Detect"))
        if lang_var.get() not in langs:
            lang_var.set("Auto Detect")

        def make_lang_om(parent):
            om = tk.OptionMenu(parent, lang_var, *langs)
            om.configure(bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                         relief="flat", font=FONTS["small"],
                         highlightthickness=0, anchor="w")
            om["menu"].configure(bg=COLORS["bg_input"],
                                 fg=COLORS["text_primary"],
                                 activebackground=COLORS["accent"])
            return om

        row("Language", make_lang_om)

        # ═══ CLIP DETECTION ═══════════════════════════════════════════════
        section("🔍  Clip Detection")

        topn_var = tk.IntVar(value=self.settings.get("top_clips", 10))

        def make_topn(parent):
            return tk.Scale(parent, variable=topn_var, from_=3, to=25,
                            orient="horizontal", bg=COLORS["bg_primary"],
                            fg=COLORS["text_primary"], troughcolor=COLORS["border"],
                            highlightthickness=0, length=180,
                            activerelief="flat", sliderrelief="flat")
        row("Max clips to find", make_topn)

        kw_r = tk.Frame(inner, bg=COLORS["bg_primary"], padx=16, pady=5)
        kw_r.pack(fill="x")
        tk.Label(kw_r, text="Custom keywords", font=FONTS["small"],
                 bg=COLORS["bg_primary"], fg=COLORS["text_secondary"],
                 width=20, anchor="w").pack(side="left")
        kw_var = tk.StringVar(value=", ".join(
            self.settings.get("custom_keywords", [])))
        tk.Entry(kw_r, textvariable=kw_var, font=FONTS["small"],
                 bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                 relief="flat", insertbackground="white").pack(
                 side="left", fill="x", expand=True)

        # ═══ CAPTIONS ═════════════════════════════════════════════════════
        section("🎬  Captions")

        wpl_var = tk.IntVar(value=self.settings.get("words_per_line", 6))

        def make_wpl(parent):
            return tk.Scale(parent, variable=wpl_var, from_=3, to=12,
                            orient="horizontal", bg=COLORS["bg_primary"],
                            fg=COLORS["text_primary"], troughcolor=COLORS["border"],
                            highlightthickness=0, length=180,
                            activerelief="flat", sliderrelief="flat")
        row("Words per line", make_wpl)

        # ═══ CLAUDE AI ════════════════════════════════════════════════════
        section("✨  Claude AI Metadata")

        apikey_r = tk.Frame(inner, bg=COLORS["bg_primary"], padx=16, pady=5)
        apikey_r.pack(fill="x")
        tk.Label(apikey_r, text="Anthropic API key", font=FONTS["small"],
                 bg=COLORS["bg_primary"], fg=COLORS["text_secondary"],
                 width=20, anchor="w").pack(side="left")
        apikey_var = tk.StringVar(value=self.settings.get("anthropic_api_key", ""))
        apikey_entry = tk.Entry(apikey_r, textvariable=apikey_var,
                                font=FONTS["small"], bg=COLORS["bg_input"],
                                fg=COLORS["text_primary"], relief="flat",
                                insertbackground="white", show="•")
        apikey_entry.pack(side="left", fill="x", expand=True)
        tk.Button(apikey_r, text="👁", font=FONTS["micro"],
                  bg=COLORS["bg_card"], fg=COLORS["text_muted"],
                  relief="flat", bd=0, padx=4, cursor="hand2",
                  command=lambda: apikey_entry.configure(
                      show="" if apikey_entry.cget("show") == "•" else "•")
                  ).pack(side="left", padx=(4, 0))

        tk.Label(inner,
                 text="  Used for AI-generated titles, descriptions & hooks.\n"
                      "  Get a key at console.anthropic.com",
                 font=FONTS["micro"], bg=COLORS["bg_primary"],
                 fg=COLORS["text_disabled"], justify="left"
                 ).pack(anchor="w", padx=16, pady=4)

        # ═══ BEHAVIOUR ════════════════════════════════════════════════════
        section("⚙  Behaviour")

        auto_var      = tk.BooleanVar(value=self.settings.get("auto_transcribe", True))
        opendir_var   = tk.BooleanVar(value=self.settings.get("open_dir_after_export", True))
        checkbox("Auto-transcribe when video loads", auto_var)
        checkbox("Open output folder after export", opendir_var)

        preview_fps_var = tk.IntVar(value=self.settings.get("preview_fps", 15))

        def make_fps(parent):
            return tk.Scale(parent, variable=preview_fps_var, from_=5, to=30,
                            orient="horizontal", bg=COLORS["bg_primary"],
                            fg=COLORS["text_primary"], troughcolor=COLORS["border"],
                            highlightthickness=0, length=180,
                            activerelief="flat", sliderrelief="flat")
        row("Preview FPS", make_fps, hint="(higher = smoother)")

        # ═══ SAVE / RESET ═════════════════════════════════════════════════
        tk.Frame(inner, bg=COLORS["border"], height=1).pack(fill="x", pady=8)

        def save():
            self.settings["whisper_model"]         = model_var.get()
            self.settings["language"]              = lang_var.get()
            self.settings["top_clips"]             = topn_var.get()
            self.settings["words_per_line"]        = wpl_var.get()
            self.settings["auto_transcribe"]       = auto_var.get()
            self.settings["open_dir_after_export"] = opendir_var.get()
            self.settings["preview_fps"]           = preview_fps_var.get()
            self.settings["custom_keywords"]       = [
                k.strip() for k in kw_var.get().split(",") if k.strip()]
            ak = apikey_var.get().strip()
            if ak:
                self.settings["anthropic_api_key"] = ak
                os.environ["ANTHROPIC_API_KEY"]    = ak
            settings_manager.save(self.settings)
            get_transcriber(force_reload=True)
            win.destroy()
            Toast.show(self, "Settings saved!", "success")

        def reset():
            settings_manager.reset()
            win.destroy()
            Toast.show(self, "Settings reset to defaults", "info")

        btn_row = tk.Frame(inner, bg=COLORS["bg_primary"], padx=16, pady=12)
        btn_row.pack(fill="x")
        self._make_btn(btn_row, "💾  Save Settings", save, accent=True).pack(
            side="left", fill="x", expand=True, padx=(0, 8))
        self._make_btn(btn_row, "↺  Reset Defaults", reset).pack(side="left")

        # Force canvas to show content on Windows
        win.update_idletasks()
        canvas.configure(scrollregion=canvas.bbox("all"))

    # ── Misc ─────────────────────────────────────────────────────────────── #

    def _collect_settings(self) -> dict:
        return {
            **self.settings,
            "aspect":        self.aspect_var.get(),
            "quality":       self.quality_var.get(),
            "caption_style": self.caption_var.get(),
            "output_dir":    self.out_dir_var.get(),
        }

    def _on_cancel(self):
        """Clean up after user cancels transcription."""
        self._busy = False
        self.transcribe_btn.configure(state="normal" if self.video_path else "disabled")
        self.analyze_btn.configure(state="disabled")
        self._set_status("Cancelled.", 0)
        Toast.show(self, "Transcription cancelled", "info")
        # Restore the empty/idle state in the clip panel
        self._show_clip_panel_idle()

    def _show_clip_panel_idle(self, msg: str = None):
        """Reset the clip panel to empty/idle state."""
        for w in self.clip_frame.winfo_children():
            w.destroy()
        self.clip_cards = []
        f = tk.Frame(self.clip_frame, bg=COLORS["bg_surface"])
        f.pack(fill="x", expand=True, pady=60, padx=20)
        tk.Label(f, text="⚡", font=("Segoe UI", 32),
                 bg=COLORS["bg_surface"], fg=COLORS["accent"]).pack(anchor="center")
        if msg:
            tk.Label(f, text=msg, font=FONTS["h3"],
                     bg=COLORS["bg_surface"], fg=COLORS["text_primary"],
                     justify="center").pack(anchor="center", pady=(6, 0))
        else:
            tk.Label(f, text="Open a video to get started", font=FONTS["h3"],
                     bg=COLORS["bg_surface"], fg=COLORS["text_primary"],
                     justify="center").pack(anchor="center", pady=(6, 0))
            tk.Label(f, text="ClipCraft will automatically\nfind your best viral moments",
                     font=FONTS["small"], bg=COLORS["bg_surface"],
                     fg=COLORS["text_muted"], justify="center"
                     ).pack(anchor="center", pady=(4, 0))

    def _show_clip_panel_processing(self, msg: str = "Transcribing…"):
        """Show a processing state in the clip panel while transcription runs."""
        for w in self.clip_frame.winfo_children():
            w.destroy()
        self.clip_cards = []
        f = tk.Frame(self.clip_frame, bg=COLORS["bg_surface"])
        f.pack(fill="x", expand=True, pady=60, padx=20)
        tk.Label(f, text="⏳", font=("Segoe UI", 28),
                 bg=COLORS["bg_surface"], fg=COLORS["accent"]).pack(anchor="center")
        tk.Label(f, text=msg, font=FONTS["h3"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"],
                 justify="center").pack(anchor="center", pady=(8, 0))
        tk.Label(f, text="Clips will appear here when ready",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"], justify="center"
                 ).pack(anchor="center", pady=(4, 0))

    def _open_plugins(self):
        """Plugin manager panel — see loaded plugins and open plugins folder."""
        win = tk.Toplevel(self)
        win.transient(self)
        win.title("🧩 Plugins")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("500x520")
        win.resizable(False, True)

        # Header
        hdr = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr, text="🧩  Plugin Manager", font=FONTS["h1"],
                 bg=COLORS["bg_surface"], fg=COLORS["text_primary"]).pack(anchor="w")
        tk.Label(hdr, text="Add .py files to the plugins/ folder to extend ClipCraft.",
                 font=FONTS["small"], bg=COLORS["bg_surface"],
                 fg=COLORS["text_muted"]).pack(anchor="w", pady=(2, 0))
        tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x")

        # Plugin list
        list_frame = tk.Frame(win, bg=COLORS["bg_primary"], padx=16, pady=12)
        list_frame.pack(fill="both", expand=True)

        plugins = self._plugins.plugins if self._plugins else []
        errors  = self._plugins._errors  if self._plugins else {}

        if not plugins and not errors:
            tk.Label(list_frame,
                     text="No plugins loaded.\n\nAdd a .py file to the plugins/ folder\nto get started.",
                     font=FONTS["body"], bg=COLORS["bg_primary"],
                     fg=COLORS["text_muted"], justify="center").pack(pady=40)
        else:
            for p in plugins:
                card = tk.Frame(list_frame, bg=COLORS["bg_card"],
                                padx=12, pady=8)
                card.pack(fill="x", pady=4)
                r1 = tk.Frame(card, bg=COLORS["bg_card"])
                r1.pack(fill="x")
                tk.Label(r1, text=p.NAME, font=FONTS["h3"],
                         bg=COLORS["bg_card"], fg=COLORS["text_primary"]).pack(side="left")
                tk.Label(r1, text=f" v{p.VERSION} ",
                         font=FONTS["micro"], bg=COLORS["accent_glow"],
                         fg=COLORS["accent_light"], padx=4).pack(side="left", padx=4)
                tk.Label(r1, text=p.AUTHOR, font=FONTS["micro"],
                         bg=COLORS["bg_card"], fg=COLORS["text_disabled"]).pack(side="right")
                tk.Label(card, text=p.DESCRIPTION, font=FONTS["small"],
                         bg=COLORS["bg_card"], fg=COLORS["text_muted"],
                         justify="left").pack(anchor="w", pady=(3, 0))

            for name, err in errors.items():
                card = tk.Frame(list_frame, bg=COLORS["danger_dim"],
                                padx=12, pady=8)
                card.pack(fill="x", pady=4)
                tk.Label(card, text=f"❌  {name}.py — failed to load",
                         font=FONTS["h3"], bg=COLORS["danger_dim"],
                         fg=COLORS["danger"]).pack(anchor="w")
                tk.Label(card, text=err[:120], font=FONTS["micro"],
                         bg=COLORS["danger_dim"], fg=COLORS["text_muted"],
                         wraplength=440, justify="left").pack(anchor="w")

        # Bottom buttons
        tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x")
        btn_row = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=10)
        btn_row.pack(fill="x")

        def open_folder():
            import platform as _plat
            plugins_dir = str(Path(__file__).parent / "plugins")
            try:
                p = _plat.system()
                if p == "Windows":   os.startfile(plugins_dir)
                elif p == "Darwin":  __import__("subprocess").run(["open", plugins_dir])
                else:                __import__("subprocess").run(["xdg-open", plugins_dir])
            except Exception:
                pass

        def reload_plugins():
            if self._plugins:
                # Unload existing
                for p in self._plugins.plugins:
                    try: p.on_unload()
                    except Exception: pass
                self._plugins.plugins.clear()
                self._plugins._errors.clear()
                count = self._plugins.load_all()
                self._update_plugin_badge()
                win.destroy()
                Toast.show(self, f"Reloaded {count} plugin(s)", "success")

        self._make_btn(btn_row, "📂 Open Plugins Folder",
                       open_folder).pack(side="left", padx=(0, 8))
        self._make_btn(btn_row, "🔄 Reload Plugins",
                       reload_plugins, accent=True).pack(side="left")
        self._make_btn(btn_row, "📖 View Example",
                       lambda: self._show_plugin_example()).pack(side="right")

    def _show_plugin_example(self):
        """Show the example plugin code in a read-only text window."""
        win = tk.Toplevel(self)
        win.transient(self)
        win.title("Example Plugin — plugins/example_boost_plugin.py")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("600x480")
        txt = tk.Text(win, font=FONTS["mono"], bg="#080812",
                      fg=COLORS["accent_light"], insertbackground="white",
                      padx=16, pady=12, state="normal")
        txt.pack(fill="both", expand=True)
        try:
            code = open(Path(__file__).parent / "plugins" / "example_boost_plugin.py",
                        encoding="utf-8").read()
            txt.insert("1.0", code)
        except Exception:
            txt.insert("1.0", "# Plugin example file not found in plugins/ folder")
        txt.configure(state="disabled")

    def _update_plugin_badge(self):
        """Update the plugin count badge in the topbar."""
        try:
            count = self._plugins.count if self._plugins else 0
            if count > 0:
                self._plugin_badge.configure(
                    text=f"🧩 {count} plugin{'s' if count != 1 else ''}")
            else:
                self._plugin_badge.configure(text="")
        except Exception:
            pass

    def _on_error(self, msg: str):
        self._busy = False
        self._set_status(f"❌ {msg}", 0)
        self._show_clip_panel_idle(f"Error — {msg[:60]}")
        messagebox.showerror("Error", msg)
        self.transcribe_btn.configure(
            state="normal" if self.video_path else "disabled")
        self.analyze_btn.configure(
            state="normal" if self.transcript else "disabled")

    # ── AI Tools: Enhance Speech ─────────────────────────────────────────── #

    def _run_enhance_speech(self):
        if not self.video_path or self._busy:
            Toast.show(self, "Load a video first", "warning")
            return
        self._busy = True
        self.enhance_btn.configure(state="disabled")
        self._enhance_status.configure(text="Processing…")

        out_dir  = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem     = Path(self.video_path).stem
        out_path = os.path.join(out_dir, f"{stem}_enhanced.mp4")
        nr_val   = self._speech_nr_var.get()
        norm_val = self._speech_normalize_var.get()

        def do():
            try:
                def prog(pct, msg):
                    self.after(0, lambda p=pct, m=msg: (
                        self._set_status(m, p),
                        self._enhance_status.configure(text=m)
                    ))
                ok = vp().enhance_speech(self.video_path, out_path,
                                         noise_reduction=nr_val,
                                         normalize=norm_val,
                                         progress_cb=prog)
                if ok:
                    self.after(0, lambda: (
                        self._enhance_status.configure(
                            text=f"✅ Saved: {Path(out_path).name}"),
                        Toast.show(self, "Speech enhanced!", "success")
                    ))
                else:
                    self.after(0, lambda: self._enhance_status.configure(
                        text="❌ FFmpeg error — check terminal"))
            except Exception as e:
                self.after(0, lambda err=str(e): (
                    self._enhance_status.configure(text=f"❌ {err[:60]}"),
                    Toast.show(self, f"Enhance failed: {err[:50]}", "error")
                ))
            finally:
                self.after(0, lambda: (
                    setattr(self, "_busy", False),
                    self.enhance_btn.configure(state="normal")
                ))

        threading.Thread(target=do, daemon=True).start()

    # ── AI Tools: AI Hook ────────────────────────────────────────────────── #

    def _find_ai_hook(self):
        if not self.transcript:
            Toast.show(self, "Transcribe the video first", "warning")
            return
        hook = vp().detect_hook_moment(self.transcript, max_duration=8.0)
        if not hook:
            Toast.show(self, "No strong hook found in this video", "info")
            return
        self._current_hook = hook
        preview = hook["text"][:120] + ("…" if len(hook["text"]) > 120 else "")
        m1, s1 = int(hook["start"])//60, int(hook["start"])%60
        m2, s2 = int(hook["end"])//60, int(hook["end"])%60
        self._hook_result_lbl.configure(
            text=f"Hook found ({m1}:{s1:02d}→{m2}:{s2:02d}, {hook['duration']:.0f}s):\n\n\"{preview}\"")
        self.export_hook_btn.configure(state="normal")
        Toast.show(self, f"Hook found at {m1}:{s1:02d} — score {hook['score']:.2f}", "success")

    def _export_hook(self):
        if not hasattr(self, "_current_hook") or not self._current_hook:
            Toast.show(self, "Find the AI hook first", "warning")
            return
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning")
            return
        hook    = self._current_hook
        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem    = Path(self.video_path).stem
        out     = os.path.join(out_dir, f"{stem}_hook_{hook['start']:.0f}s.mp4")

        def do():
            try:
                ok = vp().extract_clip_range(self.video_path, out,
                                              hook["start"], hook["end"])
                if ok:
                    self.after(0, lambda: Toast.show(
                        self, f"Hook exported: {Path(out).name}", "success"))
                else:
                    self.after(0, lambda: Toast.show(
                        self, "Hook export failed", "error"))
            except Exception as e:
                self.after(0, lambda err=str(e): Toast.show(
                    self, f"Export error: {err[:60]}", "error"))

        threading.Thread(target=do, daemon=True).start()

    # ── AI Tools: B-Roll ─────────────────────────────────────────────────── #

    def _add_broll(self):
        paths = filedialog.askopenfilenames(
            title="Select B-Roll Clips",
            filetypes=[("Video", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v")]
        )
        for p in paths:
            if p not in self._broll_paths:
                self._broll_paths.append(p)
        if self._broll_paths:
            names = [Path(p).name for p in self._broll_paths]
            self._broll_list_var.set(
                f"{len(names)} clip(s):\n" + "\n".join(f"• {n}" for n in names[:4]))
        Toast.show(self, f"Added {len(paths)} B-roll clip(s)", "success")

    def _clear_broll(self):
        self._broll_paths.clear()
        self._broll_list_var.set("No B-roll clips added")
        Toast.show(self, "B-roll list cleared", "info")

    def _apply_broll(self):
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning")
            return
        if not self._broll_paths:
            Toast.show(self, "Add B-roll clips first using '+ Add B-Roll'", "warning")
            return
        if not self.clips:
            Toast.show(self, "Find clips first so B-roll knows where to cut", "warning")
            return
        if self._busy:
            return

        # Auto-schedule B-roll at 25%, 50%, 75% of the selected (or first) clip
        clip = self.selected_clip or self.clips[0]
        dur  = clip.end - clip.start
        cut_times = []
        for frac in [0.25, 0.50, 0.75]:
            t = clip.start + dur * frac
            cut_times.append((round(t, 2), round(t + 3.0, 2)))
        # Use available B-roll clips, cycling if fewer than cut points
        broll_for_cuts = [self._broll_paths[i % len(self._broll_paths)]
                          for i in range(len(cut_times))]

        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem    = Path(self.video_path).stem
        out     = os.path.join(out_dir, f"{stem}_clip{clip.id:02d}_broll.mp4")
        self._busy = True
        self._set_status("Applying B-roll…", 0.2)

        def do():
            try:
                # First extract the base clip
                _fd4, tmp = tempfile.mkstemp(suffix=".mp4"); os.close(_fd4)
                vp().extract_clip_range(self.video_path, tmp, clip.start, clip.end)
                # Adjust cut times relative to clip start
                rel_cuts = [(s - clip.start, e - clip.start) for s, e in cut_times]
                ok = vp().insert_broll_cuts(tmp, out, broll_for_cuts, rel_cuts)
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                if ok:
                    self.after(0, lambda: Toast.show(
                        self, f"B-roll applied: {Path(out).name}", "success"))
                else:
                    self.after(0, lambda: Toast.show(
                        self, "B-roll insertion failed — check terminal", "error"))
            except Exception as e:
                self.after(0, lambda err=str(e): Toast.show(
                    self, f"B-roll error: {err[:60]}", "error"))
            finally:
                self.after(0, lambda: (
                    setattr(self, "_busy", False),
                    self._set_status("Ready")
                ))

        threading.Thread(target=do, daemon=True).start()

    # ── AI Tools: Hook Overlay ───────────────────────────────────────────── #

    def _burn_hook_overlay(self):
        clip = self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip first", "warning"); return
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning"); return

        hook_text = (clip.ai_hook or clip.ai_title or
                     clip.text[:80].split('.')[0])
        if not hook_text:
            Toast.show(self, "No hook text — run AI Write first", "warning"); return

        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem    = Path(self.video_path).stem
        # First export the clip, then burn text on it
        _fd, tmp_clip = tempfile.mkstemp(suffix=".mp4"); os.close(_fd)
        out     = os.path.join(out_dir,
                    f"{stem}_clip{clip.id:02d}_hook.mp4")
        style   = getattr(self, '_hook_style_var',
                          tk.StringVar(value="bold_white")).get()
        self._set_status("Exporting clip for hook overlay…", 0.1)

        def do():
            try:
                # Step 1: export base clip
                ok1 = vp().extract_clip_range(self.video_path, tmp_clip,
                                               clip.start, clip.end)
                if not ok1:
                    raise RuntimeError("Clip export failed")
                self.after(0, lambda: self._set_status("Burning hook text…", 0.5))
                # Step 2: burn hook text
                ok2 = vp().burn_hook_text(tmp_clip, out, hook_text, style=style)
                try: os.remove(tmp_clip)
                except OSError: pass
                if ok2:
                    self.after(0, lambda: Toast.show(
                        self, f"Hook overlay saved: {Path(out).name}", "success"))
                else:
                    self.after(0, lambda: Toast.show(
                        self, "Hook overlay failed — check FFmpeg", "error"))
            except Exception as e:
                self.after(0, lambda err=str(e): Toast.show(
                    self, f"Error: {err[:60]}", "error"))
            finally:
                self.after(0, lambda: self._set_status("Ready"))

        threading.Thread(target=do, daemon=True).start()

    # ── AI Tools: Speed Ramp ─────────────────────────────────────────────── #

    def _run_speed_ramp(self):
        clip = self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip first", "warning"); return
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning"); return

        speed   = getattr(self, '_speed_var', tk.DoubleVar(value=1.0)).get()
        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem    = Path(self.video_path).stem
        speed_s = f"{speed:.2f}".rstrip('0').rstrip('.')
        _fd, tmp = tempfile.mkstemp(suffix=".mp4"); os.close(_fd)
        out  = os.path.join(out_dir,
                 f"{stem}_clip{clip.id:02d}_{speed_s}x.mp4")
        self._set_status(f"Exporting {speed_s}x clip…", 0.1)

        def do():
            try:
                ok1 = vp().extract_clip_range(self.video_path, tmp,
                                               clip.start, clip.end)
                if not ok1: raise RuntimeError("Clip export failed")
                self.after(0, lambda: self._set_status(f"Applying {speed_s}x speed…", 0.5))

                def prog(pct, msg):
                    self.after(0, lambda p=pct, m=msg: self._set_status(m, p))

                ok2 = vp().apply_speed_ramp(tmp, out, speed=speed, progress_cb=prog)
                try: os.remove(tmp)
                except OSError: pass
                if ok2:
                    self.after(0, lambda: Toast.show(
                        self, f"Speed ramp done: {Path(out).name}", "success"))
                else:
                    self.after(0, lambda: Toast.show(
                        self, "Speed ramp failed", "error"))
            except Exception as e:
                self.after(0, lambda err=str(e): Toast.show(
                    self, f"Error: {err[:60]}", "error"))
            finally:
                self.after(0, lambda: self._set_status("Ready"))

        threading.Thread(target=do, daemon=True).start()

    # ── AI Tools: Thumbnail Generator ────────────────────────────────────── #

    def _generate_thumbnail(self):
        clip = self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip first", "warning"); return
        if not self.video_path:
            Toast.show(self, "Load a video first", "warning"); return

        title   = getattr(self, '_thumb_title_var',
                          tk.StringVar()).get().strip()
        title   = title or clip.ai_title or clip.label or f"Clip #{clip.id}"
        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem    = Path(self.video_path).stem
        out     = os.path.join(out_dir,
                    f"{stem}_clip{clip.id:02d}_thumb.jpg")
        thumb_t = clip.start + clip.duration * 0.15
        self._set_status("Generating thumbnail…", 0.2)

        def do():
            try:
                ok = vp().generate_thumbnail(
                    self.video_path, out,
                    title_text=title,
                    score=clip.virality_score,
                    tier=clip.tier,
                    thumb_time=thumb_t,
                    size=(1280, 720),
                )
                if ok:
                    self.after(0, lambda: Toast.show(
                        self, f"Thumbnail saved: {Path(out).name}", "success"))
                    # Show it in preview canvas
                    self.after(100, lambda t=out, c=clip:
                        self._show_clip_thumbnail(t, c))
                else:
                    self.after(0, lambda: Toast.show(
                        self, "Thumbnail generation failed", "error"))
            except Exception as e:
                self.after(0, lambda err=str(e): Toast.show(
                    self, f"Error: {err[:60]}", "error"))
            finally:
                self.after(0, lambda: self._set_status("Ready"))

        threading.Thread(target=do, daemon=True).start()

    # ── AI Tools: Chapter Markers ─────────────────────────────────────────── #

    def _generate_chapters(self):
        if not self.clips:
            Toast.show(self, "Find clips first", "warning"); return
        dur = self.video_info.get("duration", 0) if self.video_info else 0
        text = vp().generate_chapter_markers(self.clips, dur)
        try:
            self._chapters_text.configure(state="normal")
            self._chapters_text.delete("1.0", "end")
            self._chapters_text.insert("1.0", text)
            self._chapters_text.configure(state="disabled")
            Toast.show(self, f"Generated {len(self.clips)} chapter markers", "success")
        except Exception:
            pass

    def _copy_chapters(self):
        try:
            text = self._chapters_text.get("1.0", "end").strip()
            if text:
                self.clipboard_clear()
                self.clipboard_append(text)
                Toast.show(self, "Chapter markers copied to clipboard!", "success")
            else:
                Toast.show(self, "Generate chapters first", "warning")
        except Exception:
            pass

    def _on_close(self):
        s = self._collect_settings()
        settings_manager.save(s)
        self.destroy()

    def _show_why_this_clip(self, clip: ClipSuggestion = None):
        """Show detailed score breakdown explaining why this clip was chosen."""
        clip = clip or self.selected_clip
        if not clip:
            Toast.show(self, "Select a clip first", "warning")
            return

        win = tk.Toplevel(self)
        win.transient(self)
        win.title(f"Why Clip #{clip.id} scored {clip.virality_score:.0f}/100?")
        win.configure(bg=COLORS["bg_primary"])
        win.geometry("520x560")
        win.resizable(False, True)

        TIER_COLORS = {"S":"#F59E0B","A":"#10B981","B":"#3B82F6","C":"#6D28D9","D":"#5A5A80"}
        tc = TIER_COLORS.get(clip.tier, COLORS["accent"])

        # Tier header
        hdr = tk.Frame(win, bg=tc, padx=16, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr,
                 text=f"Clip #{clip.id}  ·  {clip.tier}-Tier  ·  {clip.virality_score:.0f} / 100",
                 font=FONTS["h1"], bg=tc, fg="white").pack(anchor="w")
        tk.Label(hdr,
                 text=f"{clip.timecode}  ·  {clip.duration:.0f}s  ·  Genre: {clip.genre}",
                 font=FONTS["small"], bg=tc, fg="white").pack(anchor="w")

        body = tk.Frame(win, bg=COLORS["bg_primary"], padx=20, pady=12)
        body.pack(fill="both", expand=True)

        def score_bar(parent, label, score, weight, desc):
            """Render a labeled score bar."""
            row = tk.Frame(parent, bg=COLORS["bg_primary"])
            row.pack(fill="x", pady=3)

            tk.Label(row, text=label, font=FONTS["small"], width=14, anchor="w",
                     bg=COLORS["bg_primary"], fg=COLORS["text_secondary"]).pack(side="left")

            # Bar background
            bar_bg = tk.Frame(row, bg=COLORS["bg_card"], height=14, width=200)
            bar_bg.pack(side="left", padx=(0, 8))
            bar_bg.pack_propagate(False)

            # Bar fill — coloured by score level
            pct  = score / 100.0
            color = tc if pct > 0.6 else COLORS["warning"] if pct > 0.35 else COLORS["danger"]
            fill_w = max(2, int(200 * pct))
            tk.Frame(bar_bg, bg=color, height=14, width=fill_w).place(x=0, y=0)

            tk.Label(row, text=f"{score:.0f}", font=FONTS["mono"], width=4,
                     bg=COLORS["bg_primary"], fg=COLORS["text_primary"],
                     anchor="e").pack(side="left")
            tk.Label(row, text=f"×{weight:.2f}", font=FONTS["micro"], width=5,
                     bg=COLORS["bg_primary"], fg=COLORS["text_muted"]).pack(side="left")
            if desc:
                tk.Label(row, text=desc, font=FONTS["micro"],
                         bg=COLORS["bg_primary"], fg=COLORS["text_disabled"],
                         wraplength=140).pack(side="left", padx=(6,0))

        tk.Label(body, text="Score Breakdown", font=FONTS["h3"],
                 bg=COLORS["bg_primary"], fg=COLORS["accent_light"]).pack(anchor="w", pady=(0,6))

        score_bar(body, "🎣 Hook",       clip.hook_score,     0.28,
                  "Opening hook strength, question words, power phrases")
        score_bar(body, "⚡ Energy",     clip.energy_score,   0.23,
                  "Emotion, exclamation, caps, energy markers")
        score_bar(body, "📊 Density",    clip.density_score,  0.19,
                  "Words per second vs genre target, vocabulary variety")
        score_bar(body, "✅ Completeness",clip.complete_score, 0.15,
                  "Complete sentence, target duration match")
        score_bar(body, "💬 Sentiment",  clip.sentiment_score,0.10,
                  "Positive/negative emotional intensity")

        # Total calculation
        tk.Frame(body, bg=COLORS["border"], height=1).pack(fill="x", pady=8)
        tk.Label(body,
                 text=f"Weighted total: {clip.virality_score:.1f}/100  →  {clip.label}",
                 font=FONTS["h3"], bg=COLORS["bg_primary"],
                 fg=tc).pack(anchor="w")

        # AI title if available
        if clip.ai_title:
            tk.Frame(body, bg=COLORS["border"], height=1).pack(fill="x", pady=8)
            tk.Label(body, text="AI Title", font=FONTS["h3"],
                     bg=COLORS["bg_primary"], fg=COLORS["accent_light"]).pack(anchor="w")
            tk.Label(body, text=clip.ai_title, font=FONTS["small"],
                     bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                     wraplength=460, justify="left",
                     padx=12, pady=8).pack(fill="x", pady=4)

        # Clip text
        tk.Frame(body, bg=COLORS["border"], height=1).pack(fill="x", pady=8)
        tk.Label(body, text="Transcript", font=FONTS["h3"],
                 bg=COLORS["bg_primary"], fg=COLORS["accent_light"]).pack(anchor="w")
        txt = tk.Text(body, height=4, font=FONTS["small"],
                      bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
                      relief="flat", wrap="word", padx=8, pady=6,
                      state="normal")
        txt.insert("1.0", clip.text)
        txt.configure(state="disabled")
        txt.pack(fill="x", pady=4)

        # Buttons
        tk.Frame(win, bg=COLORS["border"], height=1).pack(fill="x")
        btn_row = tk.Frame(win, bg=COLORS["bg_surface"], padx=16, pady=10)
        btn_row.pack(fill="x")
        self._make_btn(btn_row, "▶ Preview",
                       lambda: self._open_preview_player(clip)).pack(side="left", padx=(0,8))
        self._make_btn(btn_row, "⬇ Export",
                       lambda: (win.destroy(), self._export_clip(clip))
                       ).pack(side="left")
        self._make_btn(btn_row, "Close", win.destroy).pack(side="right")
        def section(title, content, color=COLORS["text_primary"]):
            tk.Label(scroll_frame, text=title, font=FONTS["h3"],
                     bg=COLORS["bg_primary"], fg=COLORS["accent_light"]).pack(anchor="w", pady=(10,2))
            tk.Frame(scroll_frame, bg=COLORS["border"], height=1).pack(fill="x")
            tk.Label(scroll_frame, text=content, font=FONTS["small"],
                     bg=COLORS["bg_primary"], fg=color,
                     wraplength=480, justify="left").pack(anchor="w", pady=(4,0))

        # Score breakdown
        scores = [
            ("🎣 Hook Strength",    clip.hook_score,     "How compelling the opening line is — questions, power words, numbers"),
            ("⚡ Energy Level",     clip.energy_score,   "Exclamations, caps, emotional intensity markers"),
            ("📊 Content Density",  clip.density_score,  "Words per second, vocabulary variety — information richness"),
            ("🔄 Flow & Pacing",    clip.complete_score, "Starts/ends cleanly, tight pacing, right duration for platform"),
            ("💬 Sentiment Power",  clip.sentiment_score,"Emotional polarity — strong positive or negative feelings"),
        ]

        tk.Label(scroll_frame, text="📊 Score Breakdown",
                 font=FONTS["h3"], bg=COLORS["bg_primary"],
                 fg=COLORS["accent_light"]).pack(anchor="w", pady=(10,2))
        tk.Frame(scroll_frame, bg=COLORS["border"], height=1).pack(fill="x")

        for name, score, desc in scores:
            row = tk.Frame(scroll_frame, bg=COLORS["bg_card"], padx=10, pady=6)
            row.pack(fill="x", pady=2)
            # Score bar
            bar_row = tk.Frame(row, bg=COLORS["bg_card"])
            bar_row.pack(fill="x")
            score_color = ("#10B981" if score >= 70 else "#F59E0B" if score >= 40 else "#EF4444")
            tk.Label(bar_row, text=f"{name}", font=FONTS["small"],
                     bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                     width=22, anchor="w").pack(side="left")
            track = tk.Frame(bar_row, bg=COLORS["border"], height=6, width=180)
            track.pack(side="left", padx=6)
            track.update_idletasks()
            fill_w = max(4, int(180 * score / 100))
            tk.Frame(track, bg=score_color, height=6, width=fill_w).place(x=0, y=0)
            tk.Label(bar_row, text=f"{score:.0f}",
                     font=("Segoe UI", 10, "bold"),
                     bg=COLORS["bg_card"], fg=score_color).pack(side="left")
            tk.Label(row, text=desc, font=FONTS["micro"],
                     bg=COLORS["bg_card"], fg=COLORS["text_muted"],
                     wraplength=460, justify="left").pack(anchor="w")

        # What makes it good / what could be better
        strengths, weaknesses = [], []
        if clip.hook_score >= 60:  strengths.append("Strong opening line that grabs attention")
        else:                       weaknesses.append("Weak opener — starts with filler words or no hook")
        if clip.energy_score >= 60: strengths.append("High energy delivery with emotional punch")
        else:                       weaknesses.append("Low energy — consider clips with more emphasis")
        if clip.complete_score >= 60: strengths.append("Clean in/out points, good duration for the platform")
        else:                          weaknesses.append("Awkward cut — try the Trim editor (Ctrl+T) to fix")
        if clip.sentiment_score >= 50: strengths.append("Strong emotional content — positive or negative")
        else:                           weaknesses.append("Emotionally neutral — may not drive engagement")
        if clip.keywords:
            strengths.append(f"Key topics: {', '.join('#'+k for k in clip.keywords[:4])}")

        if strengths:
            section("✅ Strengths", "\n".join(f"• {s}" for s in strengths), COLORS["success"])
        if weaknesses:
            section("⚠️  Could be better", "\n".join(f"• {w}" for w in weaknesses), COLORS["warning"])

        # Transcript
        section("📝 Transcript", clip.text)

        # Close button
        self._make_btn(win, "Close", win.destroy).pack(pady=12)

    def _export_metadata_csv(self):
        """Export all clip metadata to CSV — great for analysis and content planning."""
        if not self.clips:
            Toast.show(self, "Find clips first", "warning")
            return

        out_dir = self.out_dir_var.get()
        os.makedirs(out_dir, exist_ok=True)
        stem = Path(self.video_path).stem if self.video_path else "clips"
        csv_path = os.path.join(out_dir, f"{stem}_clips.csv")

        import csv
        fields = ["id","tier","virality_score","hook_score","energy_score",
                  "density_score","complete_score","sentiment_score",
                  "start","end","duration","genre","timecode",
                  "ai_title","ai_description","ai_hook","text"]

        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for c in self.clips:
                w.writerow({k: getattr(c, k, "") for k in fields})

        Toast.show(self, f"CSV exported → {Path(csv_path).name}", "success")
        try:
            import subprocess, platform as _plat
            if _plat.system() == "Windows":
                os.startfile(csv_path)
        except Exception:
            pass

    def _apply_ttk_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        # ── Progressbar — thin, modern ────────────────────────────────────
        style.configure("Horizontal.TProgressbar",
            background=COLORS["accent"],
            troughcolor=COLORS["bg_card"],
            bordercolor=COLORS["bg_primary"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            thickness=3)

        # ── Notebook — pill-style tabs ────────────────────────────────────
        style.configure("TNotebook",
            background=COLORS["bg_primary"],
            borderwidth=0,
            tabmargins=[0, 0, 0, 0])

        style.configure("TNotebook.Tab",
            background=COLORS["bg_primary"],
            foreground=COLORS["text_muted"],
            padding=[16, 8],
            borderwidth=0,
            focuscolor=COLORS["bg_primary"],
            font=("Segoe UI", 9, "bold"))

        style.map("TNotebook.Tab",
            background=[("selected", COLORS["bg_card"]),
                        ("active",   COLORS["bg_card_hover"])],
            foreground=[("selected", COLORS["text_primary"]),
                        ("active",   COLORS["text_secondary"])],
            padding=[("selected", [16, 8])])

        # ── Scrollbar — minimal, thin ─────────────────────────────────────
        style.configure("Vertical.TScrollbar",
            background=COLORS["bg_card"],
            troughcolor=COLORS["bg_primary"],
            bordercolor=COLORS["bg_primary"],
            arrowcolor=COLORS["text_muted"],
            width=6)

        style.map("Vertical.TScrollbar",
            background=[("active", COLORS["text_muted"]),
                        ("pressed", COLORS["accent"])])

        # ── Scale ─────────────────────────────────────────────────────────
        style.configure("TScale",
            background=COLORS["bg_surface"],
            troughcolor=COLORS["bg_card"])

        # ── Separator ─────────────────────────────────────────────────────
        style.configure("TSeparator",
            background=COLORS["border"])


# ── Entry ─────────────────────────────────────────────────────────────────── #

def main():
    app = ClipCraftApp()
    app.mainloop()


if __name__ == "__main__":
    main()