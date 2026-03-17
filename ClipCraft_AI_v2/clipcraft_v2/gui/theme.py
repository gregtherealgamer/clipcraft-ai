"""
ClipCraft AI — Design System v4
Dark, premium, professional. Inspired by CapCut / Linear / Vercel.
"""

# ── Core palette ──────────────────────────────────────────────────────────── #
COLORS = {
    # True black base — deep and premium
    "bg_primary":     "#080810",
    "bg_surface":     "#0D0D18",
    "bg_card":        "#111120",
    "bg_card_hover":  "#171728",
    "bg_input":       "#0A0A18",
    "bg_toast":       "#1A1A2E",
    "bg_hover":       "#171728",

    # Electric violet/purple accent — modern, distinct, not Opus-green
    "accent":         "#7C3AED",   # violet-700
    "accent_hover":   "#6D28D9",   # violet-800
    "accent_light":   "#A78BFA",   # violet-400
    "accent_glow":    "#13082A",   # violet-950 dark
    "accent_subtle":  "#1A0F38",
    "accent2":        "#06B6D4",   # cyan

    # Status — vivid
    "success":        "#10B981",   # emerald-500
    "success_dim":    "#022C22",
    "warning":        "#F59E0B",   # amber-500
    "warning_dim":    "#3D2800",
    "danger":         "#EF4444",   # red-500
    "danger_dim":     "#2D0A0A",
    "info":           "#3B82F6",   # blue-500

    # Text
    "text_primary":   "#FAFAFA",
    "text_secondary": "#71717A",   # zinc-500
    "text_muted":     "#3F3F5A",
    "text_disabled":  "#27272A",

    # Borders — ultra subtle
    "border":         "#1C1C2E",
    "border_focus":   "#7C3AED",

    # Score tiers
    "score_S": "#F59E0B",
    "score_A": "#10B981",
    "score_B": "#3B82F6",
    "score_C": "#7C3AED",
    "score_D": "#52525B",

    # Waveform
    "waveform_fill": "#7C3AED",
    "waveform_rms":  "#A78BFA",
    "playhead":      "#F59E0B",
    "selection":     "#13082A",
}

FONTS = {
    "logo":      ("Segoe UI", 14, "bold"),
    "h1":        ("Segoe UI", 15, "bold"),
    "h2":        ("Segoe UI", 11, "bold"),
    "h3":        ("Segoe UI", 10, "bold"),
    "body":      ("Segoe UI", 10),
    "small":     ("Segoe UI", 9),
    "micro":     ("Segoe UI", 8),
    "mono":      ("Consolas", 9),
    "score_big": ("Segoe UI", 20, "bold"),
    "tag":       ("Segoe UI", 7, "bold"),
}

RADIUS = 6
PAD    = 12
