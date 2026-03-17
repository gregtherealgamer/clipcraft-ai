"""
ClipCraft AI v2 — Plugin Manager
Loads all plugins from the plugins/ folder automatically at startup.
"""
import os
import sys
import importlib
import importlib.util
import traceback
from pathlib import Path
from typing import List

from plugins.plugin_base import ClipCraftPlugin


class PluginManager:
    def __init__(self, app=None):
        self.app     = app
        self.plugins: List[ClipCraftPlugin] = []
        self._errors = {}

    def load_all(self, plugins_dir: str = None) -> int:
        """Scan plugins/ folder and load every valid plugin. Returns count loaded."""
        if plugins_dir is None:
            plugins_dir = Path(__file__).parent

        loaded = 0
        for path in sorted(Path(plugins_dir).glob("*.py")):
            if path.stem in ("__init__", "plugin_base", "plugin_manager"):
                continue
            try:
                spec   = importlib.util.spec_from_file_location(path.stem, path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                # Find all ClipCraftPlugin subclasses in the module
                for name in dir(module):
                    obj = getattr(module, name)
                    if (isinstance(obj, type)
                            and issubclass(obj, ClipCraftPlugin)
                            and obj is not ClipCraftPlugin):
                        plugin = obj(app=self.app)
                        if plugin.ENABLED:
                            plugin.on_load()
                            self.plugins.append(plugin)
                            loaded += 1
                            print(f"[ClipCraft] Plugin loaded: {plugin.NAME} v{plugin.VERSION}")
            except Exception as e:
                self._errors[path.stem] = str(e)
                print(f"[ClipCraft] Plugin error ({path.stem}): {e}", file=sys.stderr)
        return loaded

    # ── Hook dispatchers ─────────────────────────────────────────────────── #

    def run_on_clips_found(self, clips, transcript, video_path):
        for p in self.plugins:
            try:
                clips = p.on_clips_found(clips, transcript, video_path)
            except Exception as e:
                print(f"[Plugin {p.NAME}] on_clips_found error: {e}", file=sys.stderr)
        return clips

    def run_on_transcript_ready(self, transcript, video_path):
        for p in self.plugins:
            try:
                transcript = p.on_transcript_ready(transcript, video_path)
            except Exception as e:
                print(f"[Plugin {p.NAME}] on_transcript_ready error: {e}", file=sys.stderr)
        return transcript

    def run_on_export_done(self, clip, output_path):
        for p in self.plugins:
            try:
                p.on_export_done(clip, output_path)
            except Exception as e:
                print(f"[Plugin {p.NAME}] on_export_done error: {e}", file=sys.stderr)

    def run_on_all_exports_done(self, success, total, output_dir):
        for p in self.plugins:
            try:
                p.on_all_exports_done(success, total, output_dir)
            except Exception as e:
                print(f"[Plugin {p.NAME}] on_all_exports_done error: {e}", file=sys.stderr)

    def get_toolbar_buttons(self):
        """Returns list of (label, callback) for all plugin toolbar buttons."""
        buttons = []
        for p in self.plugins:
            try:
                btn = p.get_toolbar_button()
                if btn:
                    buttons.append((p.NAME, btn[0], btn[1]))
            except Exception:
                pass
        return buttons

    @property
    def count(self):
        return len(self.plugins)

    @property
    def names(self):
        return [p.NAME for p in self.plugins]
