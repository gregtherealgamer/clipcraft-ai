"""
ClipCraft AI v2 — Example Plugin: Keyword Booster
===================================================
This plugin boosts clips that contain specific keywords.
Rename this file or copy it to create your own plugin.
Set ENABLED = False to disable without deleting the file.
"""
from plugins.plugin_base import ClipCraftPlugin


class KeywordBoosterPlugin(ClipCraftPlugin):
    NAME        = "Keyword Booster (Example)"
    DESCRIPTION = "Boosts virality score for clips containing power keywords"
    VERSION     = "1.0.0"
    AUTHOR      = "ClipCraft AI"
    ENABLED     = False   # ← Set True to enable this example plugin

    BOOST_KEYWORDS = [
        "exclusive", "never before", "first time", "breaking",
        "you won't believe", "insane", "shocking", "revealed"
    ]
    BOOST_AMOUNT = 8   # points added per keyword hit

    def on_clips_found(self, clips, transcript, video_path):
        for clip in clips:
            text_lower = clip.text.lower()
            hits = sum(1 for kw in self.BOOST_KEYWORDS if kw in text_lower)
            if hits:
                clip.virality_score = min(
                    clip.virality_score + hits * self.BOOST_AMOUNT, 100.0)
        return clips

    def get_toolbar_button(self):
        return ("🚀 Boost Keywords", self._show_info)

    def _show_info(self):
        if self.app:
            from tkinter import messagebox
            messagebox.showinfo(
                "Keyword Booster",
                f"Boosting clips with {len(self.BOOST_KEYWORDS)} power keywords.\n"
                f"Each hit adds {self.BOOST_AMOUNT} virality points."
            )
