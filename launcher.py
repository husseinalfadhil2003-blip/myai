"""What the desktop icon starts: update Sain if there is a new version, then open it."""
import json
import os
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def auto_update_on():
    try:
        with open(os.path.join(HERE, "data", "settings.json"), encoding="utf-8") as f:
            return json.load(f).get("auto_update", True)
    except (OSError, ValueError):
        return True


def update_with_splash():
    """Check for an update; if there is one, show a small window while installing it."""
    import updater
    try:
        sha = updater.check()
    except Exception:
        return
    if not sha:
        return
    import tkinter as tk
    root = tk.Tk()
    root.title("Sain")
    root.configure(bg="#070b10")
    root.geometry("420x150")
    root.resizable(False, False)
    try:
        root.iconbitmap(os.path.join(HERE, "sain.ico"))
    except Exception:
        pass
    tk.Label(root, text="Updating Sain...", fg="#cfe8f2", bg="#070b10",
             font=("Segoe UI", 16, "bold")).pack(pady=(28, 6))
    tk.Label(root, text="Installing the newest version. This can take a few minutes.",
             fg="#6b8796", bg="#070b10", font=("Segoe UI", 10)).pack()

    def work():
        try:
            updater.apply(sha)
        except Exception:
            pass
        root.after(0, root.destroy)

    threading.Thread(target=work, daemon=True).start()
    root.mainloop()


if auto_update_on():
    try:
        update_with_splash()
    except Exception:
        pass

subprocess.Popen([sys.executable, os.path.join(HERE, "sain.py")], cwd=HERE)
