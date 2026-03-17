"""
ClipCraft AI — Brand Template Manager
Save your brand identity once. Apply it to every clip automatically.
"""

import json
import os
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, List

BRAND_FILE = Path.home() / ".clipcraft_brands.json"


@dataclass
class BrandTemplate:
    name:          str  = "My Brand"
    logo_path:     str  = ""        # PNG path
    primary_color: str  = "#7C3AED"
    text_color:    str  = "#FFFFFF"
    font:          str  = "Arial"
    caption_style: str  = "TikTok Bold"
    intro_path:    str  = ""        # Video clip path
    outro_path:    str  = ""        # Video clip path
    watermark_pos: str  = "bottom_right"  # bottom_right/bottom_left/top_right/top_left
    watermark_size:int  = 80        # px
    show_username: bool = False
    username:      str  = ""
    active:        bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class BrandManager:
    def __init__(self):
        self.templates: List[BrandTemplate] = []
        self._load()

    def _load(self):
        if BRAND_FILE.exists():
            try:
                with open(BRAND_FILE) as f:
                    data = json.load(f)
                self.templates = [BrandTemplate(**t) for t in data]
            except Exception:
                self.templates = []
        if not self.templates:
            self.templates = [BrandTemplate(name="Default", active=True)]

    def save(self):
        with open(BRAND_FILE, "w") as f:
            json.dump([t.to_dict() for t in self.templates], f, indent=2)

    def get_active(self) -> Optional[BrandTemplate]:
        for t in self.templates:
            if t.active:
                return t
        return self.templates[0] if self.templates else None

    def set_active(self, name: str):
        for t in self.templates:
            t.active = (t.name == name)
        self.save()

    def add_template(self, template: BrandTemplate):
        # Deactivate others if this is active
        if template.active:
            for t in self.templates:
                t.active = False
        self.templates.append(template)
        self.save()

    def update_template(self, name: str, **kwargs):
        for t in self.templates:
            if t.name == name:
                for k, v in kwargs.items():
                    if hasattr(t, k):
                        setattr(t, k, v)
        self.save()

    def delete_template(self, name: str):
        self.templates = [t for t in self.templates if t.name != name]
        if not any(t.active for t in self.templates) and self.templates:
            self.templates[0].active = True
        self.save()

    @property
    def names(self) -> List[str]:
        return [t.name for t in self.templates]
