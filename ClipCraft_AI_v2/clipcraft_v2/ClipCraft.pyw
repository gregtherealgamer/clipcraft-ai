"""
ClipCraft AI v2 — Silent launcher (no console window).
Double-click this file on Windows to launch without a terminal.
Requires pythonw.exe (ships with every Python install).

Errors are logged to: %USERPROFILE%\ClipCraft_error.log
"""
import sys
import os
import traceback

# Run from the script's own directory
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

log_path = os.path.join(os.path.expanduser("~"), "ClipCraft_error.log")

try:
    # Redirect stderr to log file — pythonw has no console
    sys.stderr = open(log_path, "w", encoding="utf-8", buffering=1)

    from main import main
    main()

except Exception:
    with open(log_path, "a", encoding="utf-8") as f:
        f.write("\n\n=== CRASH ===\n")
        traceback.print_exc(file=f)
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "ClipCraft — Startup Error",
            f"ClipCraft failed to start.\n\nError log saved to:\n{log_path}"
        )
        root.destroy()
    except Exception:
        pass
