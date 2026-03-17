"""
ClipCraft AI v2 — Plugin Base Class
=====================================
To create a plugin:

1. Create a .py file in the plugins/ folder
2. Define a class that inherits from ClipCraftPlugin
3. Implement the methods you want to hook into

Example (plugins/my_plugin.py):

    from plugins.plugin_base import ClipCraftPlugin

    class MyPlugin(ClipCraftPlugin):
        NAME        = "My Plugin"
        DESCRIPTION = "Does something cool"
        VERSION     = "1.0.0"
        AUTHOR      = "Your Name"

        def on_clips_found(self, clips, transcript, video_path):
            # Called after clip detection — can modify the clips list
            for clip in clips:
                if "money" in clip.text.lower():
                    clip.virality_score = min(clip.virality_score + 10, 100)
            return clips

        def on_export_done(self, clip, output_path):
            # Called after each clip is exported
            print(f"Exported: {output_path}")

        def get_toolbar_button(self):
            # Return (label, callback) to add a button to the AI Tools panel
            return ("💰 Boost Money Clips", self.boost_money_clips)

        def boost_money_clips(self):
            print("Boosting money clips!")

All hooks are optional — only implement the ones you need.
"""

class ClipCraftPlugin:
    NAME        = "Unnamed Plugin"
    DESCRIPTION = "No description"
    VERSION     = "1.0.0"
    AUTHOR      = "Unknown"
    ENABLED     = True

    def __init__(self, app=None):
        """app is the ClipCraftApp instance — gives access to everything."""
        self.app = app

    # ── Clip Detection Hooks ─────────────────────────────────────────────── #

    def on_clips_found(self, clips: list, transcript: dict, video_path: str) -> list:
        """Called after clip detection. Can filter, boost, or add clips.
        Must return the (possibly modified) clips list."""
        return clips

    def on_clip_scored(self, clip, score: float) -> float:
        """Called for each clip during scoring. Can adjust the score.
        Must return the (possibly modified) score."""
        return score

    # ── Export Hooks ─────────────────────────────────────────────────────── #

    def on_export_start(self, clips: list, output_dir: str):
        """Called before exporting clips."""
        pass

    def on_export_done(self, clip, output_path: str):
        """Called after each individual clip is exported."""
        pass

    def on_all_exports_done(self, success: int, total: int, output_dir: str):
        """Called after all clips are exported."""
        pass

    # ── Transcript Hooks ─────────────────────────────────────────────────── #

    def on_transcript_ready(self, transcript: dict, video_path: str) -> dict:
        """Called after transcription. Can modify the transcript.
        Must return the (possibly modified) transcript dict."""
        return transcript

    # ── UI Hooks ─────────────────────────────────────────────────────────── #

    def get_toolbar_button(self):
        """Return (label, callback) to add a button in AI Tools, or None."""
        return None

    def get_menu_items(self):
        """Return list of (label, callback) for extra menu items, or []."""
        return []

    # ── Lifecycle ─────────────────────────────────────────────────────────── #

    def on_load(self):
        """Called when the plugin is loaded."""
        pass

    def on_unload(self):
        """Called when the plugin is unloaded."""
        pass
