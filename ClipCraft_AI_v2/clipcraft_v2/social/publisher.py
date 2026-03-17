"""
ClipCraft AI v2 — Publisher
Orchestrates uploading one clip to multiple platforms simultaneously.
"""
import threading
from typing import List, Optional, Callable, Dict
from social.platforms import ALL_PLATFORMS, UploadResult, BasePlatform


class PublishJob:
    """Represents one publish operation across multiple platforms."""

    def __init__(self, video_path: str, title: str, description: str,
                 tags: List[str], platforms: List[str],
                 privacy: str = "public",
                 on_platform_done: Optional[Callable] = None,
                 on_all_done: Optional[Callable] = None):
        self.video_path       = video_path
        self.title            = title
        self.description      = description
        self.tags             = tags
        self.platforms        = platforms   # list of platform names
        self.privacy          = privacy
        self.on_platform_done = on_platform_done  # (platform_name, result)
        self.on_all_done      = on_all_done        # (results_dict)

        self.results: Dict[str, UploadResult] = {}
        self._lock   = threading.Lock()
        self._done   = 0

    def run(self):
        """Upload to all platforms concurrently (one thread per platform)."""
        active = [p for p in ALL_PLATFORMS
                  if p.NAME in self.platforms and p.is_connected()]

        if not active:
            if self.on_all_done:
                self.on_all_done({})
            return

        total = len(active)

        def upload_one(platform: BasePlatform):
            def prog(pct, msg):
                if self.on_platform_done:
                    self.on_platform_done(platform.NAME,
                                          UploadResult(False, platform=platform.NAME),
                                          pct, msg)

            result = platform.upload(
                self.video_path, self.title,
                self.description, self.tags,
                progress_cb=prog,
                privacy=self.privacy,
            )

            with self._lock:
                self.results[platform.NAME] = result
                self._done += 1
                if self.on_platform_done:
                    self.on_platform_done(platform.NAME, result, 1.0,
                                          "Done" if result.success else result.error)
                if self._done >= total and self.on_all_done:
                    self.on_all_done(dict(self.results))

        threads = [
            threading.Thread(target=upload_one, args=(p,), daemon=True)
            for p in active
        ]
        for t in threads:
            t.start()
