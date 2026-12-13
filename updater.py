"""
Keeps Sain up to date from its GitHub repository.

Only the program files are replaced. Everything in the 'data' folder (your
settings, memory, chat history and WhatsApp login) is never touched.
"""

import hashlib
import io
import os
import shutil
import subprocess
import sys
import zipfile

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
VERSION_FILE = os.path.join(DATA, "version.txt")
TOKEN_FILE = os.path.join(DATA, "github_token.txt")   # only for a private repo
SOURCE_FILE = os.path.join(HERE, "update_source.txt")  # e.g. "username/sain"
BRANCH = "main"
KEEP = {"data", ".venv", ".git", "__pycache__"}


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _headers():
    h = {"Accept": "application/vnd.github+json", "User-Agent": "sain-updater"}
    token = _read(TOKEN_FILE)
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _hash(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def check():
    """Return the newest version id if there is an update, otherwise None."""
    repo = _read(SOURCE_FILE)
    if not repo or "/" not in repo:
        return None
    r = requests.get(f"https://api.github.com/repos/{repo}/commits/{BRANCH}",
                     headers=_headers(), timeout=10)
    r.raise_for_status()
    sha = r.json()["sha"]
    return None if sha == _read(VERSION_FILE) else sha


def apply(sha):
    """Download version `sha` and put its files in place. Returns True if done."""
    repo = _read(SOURCE_FILE)
    r = requests.get(f"https://api.github.com/repos/{repo}/zipball/{sha}",
                     headers=_headers(), timeout=120)
    r.raise_for_status()
    old_req = _hash(os.path.join(HERE, "requirements.txt"))
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = z.namelist()
        root = names[0].split("/")[0] + "/"
        for name in names:
            rel = name[len(root):]
            if not rel or name.endswith("/"):
                continue
            if rel.split("/")[0] in KEEP:
                continue
            target = os.path.join(HERE, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp = target + ".new"
            with z.open(name) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.replace(tmp, target)
    if _hash(os.path.join(HERE, "requirements.txt")) != old_req:
        install_requirements()
    os.makedirs(DATA, exist_ok=True)
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        f.write(sha)
    return True


def install_requirements():
    py = sys.executable
    if py.lower().endswith("pythonw.exe"):
        py = py[:-len("pythonw.exe")] + "python.exe"
    flags = 0x08000000 if os.name == "nt" else 0  # no black window on Windows
    subprocess.run([py, "-m", "pip", "install", "-q", "-r",
                    os.path.join(HERE, "requirements.txt")],
                   creationflags=flags, check=False)


def update_now():
    """Check and apply. Returns a short message, or None if nothing changed."""
    try:
        sha = check()
        if sha and apply(sha):
            return "Sain was updated to the newest version."
    except Exception:  # no internet etc.: just carry on with this version
        return None
    return None
