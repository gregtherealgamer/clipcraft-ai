"""
ClipCraft AI — Project Save/Load Manager
Save your work and continue later. Never lose a session.
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

PROJECTS_DIR = Path.home() / "ClipCraft Projects"


def _ensure_dir():
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)


def save_project(
    project_name: str,
    video_path:   str,
    transcript:   dict,
    clips:        list,
    settings:     dict,
) -> str:
    _ensure_dir()
    safe_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in project_name)
    path = PROJECTS_DIR / f"{safe_name}.clipcraft"
    data = {
        "version":    "2.0",
        "name":       project_name,
        "created":    datetime.now().isoformat(),
        "video_path": str(video_path),
        "transcript": transcript,
        "clips":      [c.to_dict() if hasattr(c, "to_dict") else c for c in clips],
        "settings":   settings,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return str(path)


def load_project(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def list_projects() -> list:
    _ensure_dir()
    projects = []
    for p in sorted(PROJECTS_DIR.glob("*.clipcraft"), key=os.path.getmtime, reverse=True):
        try:
            with open(p) as f:
                data = json.load(f)
            projects.append({
                "name":    data.get("name", p.stem),
                "path":    str(p),
                "created": data.get("created", ""),
                "video":   Path(data.get("video_path", "")).name,
                "clips":   len(data.get("clips", [])),
            })
        except Exception as e:
            import sys
            print(f"[ClipCraft] Skipping corrupt project {p.name}: {e}", file=sys.stderr)
    return projects


def delete_project(path: str):
    if os.path.exists(path):
        os.remove(path)
