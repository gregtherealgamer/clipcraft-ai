#!/bin/bash
echo "==========================================="
echo "  ⚡ ClipCraft AI v2  —  The Opus Killer"
echo "==========================================="

command -v python3 &>/dev/null || { echo "❌ Python 3 required"; exit 1; }
command -v ffmpeg  &>/dev/null || echo "⚠️  FFmpeg not found. Mac: brew install ffmpeg | Linux: sudo apt install ffmpeg"

[ ! -f .deps_ok ] && pip3 install -r requirements.txt --quiet && touch .deps_ok

python3 main.py
