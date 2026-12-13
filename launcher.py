"""What the desktop icon starts: update Sain if there is a new version, then open it."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
    import json
    with open(os.path.join(HERE, "data", "settings.json"), encoding="utf-8") as f:
        auto = json.load(f).get("auto_update", True)
except (OSError, ValueError):
    auto = True

if auto:
    try:
        import updater
        updater.update_now()
    except Exception:
        pass

subprocess.Popen([sys.executable, os.path.join(HERE, "sain.py")], cwd=HERE)
