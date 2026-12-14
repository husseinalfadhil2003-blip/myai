"""
SAIN - your personal voice assistant, running on your own computer.

It listens to your microphone, turns your speech into text (faster-whisper),
thinks with the Gemma model in your own Ollama, can search the web, read and
reply to WhatsApp, remembers what it learns about you, and speaks its answers.

Your settings live in data/settings.json and survive updates.
"""

import datetime
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

import requests

import skills

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
SAMPLE_RATE = 16000

# ----------------------------------------------------------------------------
# Settings (edit data/settings.json, or use the Settings button in the app)
# ----------------------------------------------------------------------------
DEFAULT_SETTINGS = {
    "your_name": "",              # how Sain should call you; empty = "sir"
    "ollama_url": "http://localhost:11434",
    "model": "",                  # empty = pick your Gemma model automatically
    "whisper_model": "small.en",  # "base.en" faster, "medium.en" most accurate,
                                  # "small" for languages other than English
    "language": "en",             # the language you speak: "en", "ar", ...
    "wake_words": ["sain", "sane", "sayin", "sein", "saint", "sayne", "sign"],
    "wake_threshold": 0.5,        # openWakeWord sensitivity: lower = easier to wake
    "wake_model": "",             # openWakeWord model: a file in data/wakewords
                                  # is used automatically; or e.g. "hey_jarvis"
    "voice": "en_US-ryan-high",   # Piper voice, pick it in the app
    "voice_speed": 1.0,
    "silence_seconds": 0.9,
    "confirm_before_sending": True,  # read WhatsApp replies to you before sending
    "auto_update": True,
    "personality": (
        "You are witty, calm and loyal, in the style of the AI butler from Iron Man."
    ),
}


def load_settings():
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, "settings.json")
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(path, encoding="utf-8") as f:
            settings.update(json.load(f))
    except (OSError, ValueError):
        pass
    if settings.get("settings_version", 1) < 2:   # upgrade older installs
        if settings.get("whisper_model") == "base.en":
            settings["whisper_model"] = "small.en"
        settings.pop("voice_rate", None)
        if settings.get("silence_seconds") == 1.0:
            settings["silence_seconds"] = 0.9
    settings["settings_version"] = 2
    save_settings(settings)
    return settings


def save_settings(settings):
    path = os.path.join(DATA, "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)


S = load_settings()


def system_prompt(memory_text):
    who = S["your_name"] or "sir"
    return (
        f"You are SAIN, a personal AI assistant running on the user's own computer. "
        f"{S['personality']} Address the user as '{who}'.\n"
        f"Right now it is {skills.current_time()}.\n\n"
        "Your answers are spoken out loud, so keep them short (one to three sentences "
        "unless asked for more), natural, and never use markdown, lists, links, code "
        "blocks or emojis.\n\n"
        "You have tools. Use web_search for anything current or that you are unsure of, "
        "then answer from the results. Use open_website when the user wants to see "
        "something on screen. For WhatsApp, use whatsapp_unread to check new messages, "
        "whatsapp_read_chat before replying so you understand the conversation, and "
        "whatsapp_send to reply, written as the user in their own style and language. "
        "When summarising messages, say who wrote and what they want, briefly.\n\n"
        "You keep learning: whenever you learn something lasting about the user "
        "(people in their life, preferences, routines, how they write, corrections), "
        "call remember with one short fact. Don't announce it every time.\n\n"
        "What you already know about the user:\n"
        + (memory_text or "- nothing yet")
    )


# ----------------------------------------------------------------------------
# Talking to Ollama
# ----------------------------------------------------------------------------
def pick_model():
    try:
        tags = requests.get(f"{S['ollama_url']}/api/tags", timeout=5).json()
    except requests.RequestException:
        raise RuntimeError("I can't reach Ollama.\nPlease open the Ollama app, I'll keep trying.")
    names = [m["name"] for m in tags.get("models", [])]
    if S["model"]:
        return S["model"]
    if not names:
        raise RuntimeError("Ollama has no models yet. Run:  ollama pull gemma4")
    gemma = [n for n in names if "gemma" in n.lower()]
    gemma.sort(key=lambda n: ("gemma4" not in n.lower(), n))
    return (gemma or names)[0]


class NoToolSupport(Exception):
    pass


def stream_chat(model, messages, tools, tool_calls_out):
    """Stream one answer from Ollama. Yields finished sentences as they arrive
    and puts any tool calls the model makes into tool_calls_out."""
    body = {"model": model, "messages": messages, "stream": True}
    if tools:
        body["tools"] = tools
    buffer = ""
    with requests.post(f"{S['ollama_url']}/api/chat", json=body,
                       stream=True, timeout=600) as r:
        if r.status_code == 400 and "tool" in r.text.lower():
            raise NoToolSupport(r.text)
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                raise RuntimeError(chunk["error"])
            msg = chunk.get("message", {})
            tool_calls_out.extend(msg.get("tool_calls") or [])
            buffer += msg.get("content", "")
            while True:
                m = re.search(r"[.!?](\s|$)", buffer)
                if not m or (m.end() == len(buffer) and not chunk.get("done")):
                    break
                yield buffer[:m.end()].strip()
                buffer = buffer[m.end():]
            if chunk.get("done"):
                break
    if buffer.strip():
        yield buffer.strip()


# ----------------------------------------------------------------------------
# Speaking
# ----------------------------------------------------------------------------
def clean_for_speech(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)   # markdown links
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`>~|]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FFFF☀-➿]", "", text)
    return text.strip()


def speak_basic(text):
    """Fallback robot voice (Windows built-in), only used if Piper can't load."""
    text = clean_for_speech(text)
    if not text:
        return
    import pyttsx3
    engine = pyttsx3.init()  # a fresh engine each time avoids a Windows hang
    engine.say(text)
    engine.runAndWait()
    engine.stop()


def strip_wake_word(text):
    """Return (heard_wake_word, rest_of_sentence)."""
    low = text.lower()
    for w in S["wake_words"]:
        m = re.search(r"\b" + re.escape(w.lower()) + r"\b", low)
        if m:
            return True, text[m.end():].lstrip(" ,.!?:;-")
    return False, text


YES = re.compile(r"\b(yes|yeah|yep|sure|send|send it|go ahead|do it|ok|okay|correct|confirm)\b", re.I)
NO = re.compile(r"\b(no|nope|don'?t|cancel|stop|wait|change)\b", re.I)


# ----------------------------------------------------------------------------
# The brain: runs in the background and tells the window what is happening
# ----------------------------------------------------------------------------
class Brain(threading.Thread):
    def __init__(self, ui_queue):
        super().__init__(daemon=True)
        self.ui = ui_queue
        self.typed = queue.Queue()
        self.answers = queue.Queue()   # Send / Don't send button presses
        self.wake_word = True
        self.mic_on = True
        self.voice_on = True
        self.ears = None
        self.mouth = None
        self.interrupted = False
        self.model = None
        self.tools_ok = True
        self.memory = skills.Memory(DATA)
        self.whatsapp = skills.WhatsApp(os.path.join(DATA, "whatsapp_profile"),
                                        lambda t: self.state("working", t))
        self.history_path = os.path.join(DATA, "history.json")
        self.history = self.load_history()
        self.last_update_check = time.time()

    # -- talking to the window --------------------------------------------
    def state(self, name, text):
        self.ui.put(("state", name, text))

    def log(self, who, text):
        self.ui.put(("log", who, text))

    def idle_text(self):
        if not self.ears or not self.mic_on:
            return "Ready. Type a message below."
        if not self.wake_word:
            return "Listening. Just talk."
        if self.ears.has_wake_model:
            return f'Say "{self.ears.wake_name.replace("_", " ").title()}" to wake me.'
        return 'Listening. Say "Sain" and your question.'

    def say(self, text):
        """Start saying a sentence (returns while it plays, see finish_speaking)."""
        if not self.voice_on or self.interrupted:
            return
        try:
            if self.mouth:
                self.mouth.say(clean_for_speech(text))
            else:
                speak_basic(text)
        except Exception as e:  # never let the voice crash the app
            self.log("sys", f"Voice problem: {e}")
            self.voice_on = False

    def finish_speaking(self):
        if self.mouth:
            self.mouth.wait()

    def interrupt(self):
        """Stop talking right now (click the core, or press Esc)."""
        self.interrupted = True
        if self.mouth:
            self.mouth.stop()

    def load_voice(self, name):
        self.state("boot", "Loading my voice...\nThe first time, this downloads about 100 MB.")
        try:
            import audio
            if self.mouth is None:
                self.mouth = audio.Mouth(DATA, name, S["voice_speed"])
            else:
                self.mouth.load(name)
            S["voice"] = name
            save_settings(S)
            return True
        except Exception as e:
            self.log("sys", f"Couldn't load the voice {name} ({e}). "
                            "Using the basic Windows voice for now.")
            return False

    # -- conversation history (kept between restarts) ---------------------
    def load_history(self):
        try:
            with open(self.history_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def save_history(self):
        h = self.history[-30:]
        while h and h[0].get("role") != "user":  # start at a question
            h = h[1:]
        self.history = h
        try:
            with open(self.history_path, "w", encoding="utf-8") as f:
                json.dump(h, f, ensure_ascii=False)
        except OSError:
            pass

    # -- main loop --------------------------------------------------------
    def run(self):
        try:  # Windows voices need this in a background thread
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass

        self.state("boot", "Connecting to Ollama...")
        while self.model is None:
            try:
                self.model = pick_model()
            except RuntimeError as e:
                self.state("error", str(e))
                time.sleep(3)
        self.log("sys", f"Connected to Ollama, using {self.model}. "
                        f"I know {len(self.memory.facts)} thing(s) about you.")

        self.load_voice(S["voice"])

        self.state("boot", "Loading speech recognition...\n"
                           "The first time, this downloads about 500 MB.")
        try:
            import audio
            self.ears = audio.Ears(DATA, S["whisper_model"], S["language"], S["wake_model"])
            if self.ears.has_wake_model:
                self.log("sys", f"Wake word ready: {self.ears.wake_name}")
        except Exception as e:
            self.ears = None
            self.log("sys", f"Microphone not available ({e}). You can still type.")

        greet = f"At your service, {S['your_name'] or 'sir'}."
        self.state("speaking", "Speaking  (click the circle to stop me)")
        self.log("sain", greet)
        self.say(greet)
        self.finish_speaking()

        while True:
            self.maybe_update()
            text = self.next_input()
            if not text:
                continue
            if text == "__whatsapp__":
                self.connect_whatsapp()
            elif text.startswith("__voice__:"):
                if self.load_voice(text.split(":", 1)[1]):
                    self.interrupted = False
                    if self.mouth:
                        self.mouth.stopped = False
                    self.state("speaking", "Speaking  (click the circle to stop me)")
                    self.say("Hello. This is how I sound now.")
                    self.finish_speaking()
            elif not self.handle(text):
                break
        self.ui.put(("quit",))

    def maybe_update(self):
        if not S["auto_update"] or time.time() - self.last_update_check < 3600:
            return
        self.last_update_check = time.time()
        try:
            import updater
            if updater.update_now():
                self.ui.put(("updated",))
        except Exception:
            pass

    def connect_whatsapp(self):
        self.state("working", "Opening WhatsApp...")
        try:
            self.whatsapp.connect()
            self.log("sys", "WhatsApp is connected.")
        except Exception as e:
            self.log("sys", f"WhatsApp problem: {e}")

    def listen_once(self, should_stop=None, status=None, wait_seconds=None):
        """Record one sentence and return its text."""
        self.finish_speaking()
        level = lambda v: self.ui.put(("level", v))
        heard = lambda: self.state("hearing", "Hearing you...")
        if status:
            self.state("listening", status)
        audio_in = self.ears.record(should_stop, level, heard,
                                    silence_seconds=S["silence_seconds"],
                                    wait_seconds=wait_seconds)
        if audio_in is None:
            return ""
        self.state("thinking", "Understanding...")
        return self.ears.transcribe(audio_in)

    def wake_chime(self):
        try:
            if self.mouth and self.voice_on:
                self.mouth.chime()
        except Exception:
            pass

    def next_input(self):
        try:
            return self.typed.get_nowait()
        except queue.Empty:
            pass
        if not self.ears or not self.mic_on:
            self.state("idle", self.idle_text())
            try:
                return self.typed.get(timeout=0.5)
            except queue.Empty:
                return ""
        stop = lambda: (not self.typed.empty()) or not self.mic_on
        try:
            self.finish_speaking()
            if self.wake_word and self.ears.has_wake_model:
                # openWakeWord listens for the wake word, then we record the question
                self.state("listening", self.idle_text())
                if not self.ears.wait_for_wake_word(stop, lambda v: self.ui.put(("level", v)),
                                                    threshold=S["wake_threshold"],
                                                    confirm_words=S["wake_words"]):
                    return ""
                self.wake_chime()
                text = self.listen_once(None, "Yes? I'm listening...", wait_seconds=6)
                if not text:
                    return ""
                text = strip_wake_word(text)[1]
            else:
                text = self.listen_once(stop, self.idle_text())
                if not text:
                    return ""
                if self.wake_word:
                    heard, text = strip_wake_word(text)
                    if not heard:
                        return ""
                    if not text:  # just "Sain": chime, then wait for the question
                        self.wake_chime()
                        text = self.listen_once(None, "Yes? I'm listening...", wait_seconds=6)
                        if not text:
                            return ""
        except Exception as e:
            self.log("sys", f"Microphone problem: {e}. You can still type.")
            self.ears = None
            return ""
        self.log("you", text)  # typed messages are shown by the window itself
        return text

    def confirm(self, question):
        """Ask yes/no by voice and with buttons. Returns True for yes."""
        while not self.answers.empty():
            self.answers.get_nowait()
        self.ui.put(("confirm", True))
        self.state("confirm", "Send it?  Say yes or no, or use the buttons.")
        self.log("sain", question)
        self.say(question)
        self.finish_speaking()
        deadline = time.time() + 90
        try:
            while time.time() < deadline:
                try:
                    return self.answers.get_nowait()
                except queue.Empty:
                    pass
                if self.ears and self.mic_on:
                    stop = lambda: (not self.answers.empty()) or time.time() > deadline
                    text = self.listen_once(stop, "Send it?  Say yes or no, or use the buttons.")
                    if text:
                        self.log("you", text)
                        if NO.search(text):
                            return False
                        if YES.search(text):
                            return True
                        self.say("Sorry, yes or no?")
                        self.finish_speaking()
                else:
                    try:
                        return self.answers.get(timeout=0.5)
                    except queue.Empty:
                        pass
            return False
        finally:
            self.ui.put(("confirm", False))

    # -- tools ------------------------------------------------------------
    def run_tool(self, name, args):
        a = args if isinstance(args, dict) else {}
        status = {
            "web_search": f"Searching the web for \"{a.get('query', '')}\"",
            "read_webpage": "Reading a web page",
            "open_website": "Opening the browser",
            "whatsapp_unread": "Checking WhatsApp",
            "whatsapp_read_chat": f"Reading WhatsApp chat with {a.get('name', '')}",
            "whatsapp_send": f"Preparing a WhatsApp message to {a.get('name', '')}",
            "remember": f"Remembering: {a.get('fact', '')}",
            "forget": f"Forgetting: {a.get('about', '')}",
        }.get(name, f"Using {name}")
        self.state("working", status + "...")
        self.log("sys", status)
        try:
            if name == "web_search":
                return skills.web_search(a["query"])
            if name == "read_webpage":
                return skills.read_webpage(a["url"])
            if name == "open_website":
                return skills.open_website(a["url_or_search"])
            if name == "whatsapp_unread":
                return self.whatsapp.unread()
            if name == "whatsapp_read_chat":
                return self.whatsapp.read_chat(a["name"], int(a.get("count") or 15))
            if name == "whatsapp_send":
                to, msg = a["name"], a["message"]
                if S["confirm_before_sending"]:
                    self.ui.put(("draft", to, msg))
                    if not self.confirm(f"Here's my reply to {to}: {msg}. Shall I send it?"):
                        return ("The user did NOT approve, so nothing was sent. Ask what "
                                "they want to change.")
                self.state("working", f"Sending to {to}...")
                return self.whatsapp.send(to, msg)
            if name == "remember":
                return self.memory.remember(a["fact"])
            if name == "forget":
                return self.memory.forget(a["about"])
            return f"Unknown tool {name}."
        except KeyError as e:
            return f"Missing information for {name}: {e}"
        except Exception as e:
            return f"{name} failed: {e}"

    # -- answering --------------------------------------------------------
    def handle(self, text):
        self.interrupted = False
        if self.mouth:
            self.mouth.stopped = False
        low = text.lower().strip(" .!?")
        if re.fullmatch(r"(goodbye|bye|shut down|exit|quit)( sain)?", low):
            self.state("speaking", "Speaking  (click the circle to stop me)")
            self.log("sain", "Goodbye.")
            self.say("Goodbye.")
            self.finish_speaking()
            return False
        if low in ("forget this conversation", "new conversation", "clear the chat"):
            self.history = []
            self.save_history()
            self.log("sain", "Fresh start.")
            self.say("Fresh start.")
            return True

        self.history.append({"role": "user", "content": text})
        spoke_any = False
        try:
            for _ in range(8):  # up to 8 tool steps for one question
                messages = [{"role": "system",
                             "content": system_prompt(self.memory.as_text())}] + self.history
                tools = skills.TOOLS if self.tools_ok else None
                calls, said = [], []
                self.state("thinking", "Thinking...")
                started = False
                try:
                    for sentence in stream_chat(self.model, messages, tools, calls):
                        sentence = clean_for_speech(sentence)
                        if not sentence:
                            continue
                        if not started:
                            self.ui.put(("log_start", "sain"))
                            started = True
                        self.ui.put(("log_more", sentence + " "))
                        said.append(sentence)
                        spoke_any = True
                        if self.interrupted:
                            break
                        self.state("speaking", "Speaking  (click the circle to stop me)")
                        self.say(sentence)
                except NoToolSupport:
                    self.tools_ok = False
                    self.log("sys", "This model doesn't support tools in your Ollama "
                                    "version, so web search, WhatsApp and memory are off. "
                                    "Updating Ollama usually fixes this.")
                    continue
                entry = {"role": "assistant", "content": " ".join(said)}
                if calls:
                    entry["tool_calls"] = calls
                self.history.append(entry)
                if not calls or self.interrupted:
                    break
                self.finish_speaking()
                for call in calls:
                    fn = call.get("function", {})
                    args = fn.get("arguments") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except ValueError:
                            args = {}
                    result = self.run_tool(fn.get("name", ""), args)
                    self.history.append({"role": "tool", "tool_name": fn.get("name", ""),
                                         "content": str(result)[:8000]})
            if not spoke_any and not self.interrupted:
                self.log("sain", "Done.")
                self.say("Done.")
            self.finish_speaking()
            if self.interrupted:
                self.log("sys", "Stopped.")
        except (requests.RequestException, RuntimeError) as e:
            self.log("sys", f"Problem talking to Ollama: {e}")
        self.save_history()
        return True


# ----------------------------------------------------------------------------
# The window
# ----------------------------------------------------------------------------
BG = "#070b10"
PANEL = "#0d141c"
TEXT = "#cfe8f2"
DIM = "#6b8796"
COLORS = {
    "boot": "#3a6f86",
    "idle": "#2a8fb0",
    "listening": "#00d9ff",
    "hearing": "#00ffd0",
    "thinking": "#ffb020",
    "working": "#ffb020",
    "speaking": "#5cc8ff",
    "confirm": "#b98cff",
    "error": "#ff5050",
}


def blend(c1, c2, t):
    """Mix two #rrggbb colours (t=0 gives c1, t=1 gives c2)."""
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def open_file(path):
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])


class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.brain = Brain(self.q)
        self.mode = "boot"
        self.level = 0.0
        self.angle = 0.0
        self.t0 = time.time()

        root.title("Sain")
        root.configure(bg=BG)
        root.geometry("600x840")
        root.minsize(460, 640)
        ico = os.path.join(HERE, "sain.ico")
        if os.path.exists(ico):
            try:
                root.iconbitmap(ico)
            except tk.TclError:
                pass

        self.f_big = tkfont.Font(family="Segoe UI", size=20, weight="bold")
        self.f_mid = tkfont.Font(family="Segoe UI", size=12)
        self.f_bold = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self.f_small = tkfont.Font(family="Segoe UI", size=10)

        # update banner (hidden until an update arrives)
        self.banner = tk.Frame(root, bg="#14324a")
        tk.Label(self.banner, text="Sain was updated.", fg=TEXT, bg="#14324a",
                 font=self.f_small).pack(side="left", padx=10, pady=6)
        self.button(self.banner, "Restart now", self.restart).pack(side="right", padx=8, pady=4)

        tk.Label(root, text="S  A  I  N", fg=TEXT, bg=BG, font=self.f_big).pack(pady=(12, 0))
        self.canvas = tk.Canvas(root, width=320, height=290, bg=BG, highlightthickness=0)
        self.canvas.pack()
        self.status = tk.Label(root, text="Starting up...", fg=TEXT, bg=BG,
                               font=self.f_mid, wraplength=520, justify="center")
        self.status.pack(pady=(0, 8))

        # chat log
        box = tk.Frame(root, bg=PANEL)
        box.pack(fill="both", expand=True, padx=16)
        self.log = tk.Text(box, bg=PANEL, fg=TEXT, font=self.f_mid, wrap="word",
                           relief="flat", padx=12, pady=10, height=8,
                           state="disabled", cursor="arrow")
        sb = tk.Scrollbar(box, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("you", foreground="#ffffff", spacing1=8)
        self.log.tag_configure("sain", foreground="#5cd6ff", spacing1=8)
        self.log.tag_configure("sys", foreground=DIM, font=self.f_small, spacing1=6)
        self.log.tag_configure("who", font=self.f_bold)

        # send / don't send (hidden until a WhatsApp reply needs approval)
        self.confirm_bar = tk.Frame(root, bg=BG)
        self.button(self.confirm_bar, "Send it", lambda: self.brain.answers.put(True),
                    bg="#2e7d4f").pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.button(self.confirm_bar, "Don't send", lambda: self.brain.answers.put(False),
                    bg="#8a2f2f").pack(side="left", expand=True, fill="x")

        # typing row
        self.row = tk.Frame(root, bg=BG)
        self.row.pack(fill="x", padx=16, pady=(10, 4))
        self.entry = tk.Entry(self.row, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                              relief="flat", font=self.f_mid)
        self.entry.pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        self.entry.bind("<Return>", self.send)
        self.button(self.row, "Send", self.send).pack(side="right")

        # switches and tools
        opts = tk.Frame(root, bg=BG)
        opts.pack(fill="x", padx=16, pady=(4, 4))
        self.toggle(opts, "Mic", lambda on: setattr(self.brain, "mic_on", on))
        self.toggle(opts, 'Wake word', lambda on: setattr(self.brain, "wake_word", on))
        self.toggle(opts, "Voice", lambda on: setattr(self.brain, "voice_on", on))

        # voice picker (Piper voices)
        import audio
        names = list(audio.VOICES)
        current = next((k for k, v in audio.VOICES.items() if v == S["voice"]), names[0])
        self.voice_var = tk.StringVar(value=current)
        pick = tk.OptionMenu(opts, self.voice_var, *names, command=self.pick_voice)
        pick.configure(bg="#2a333b", fg="white", activebackground="#3a454f",
                       activeforeground="white", relief="flat", font=self.f_small,
                       highlightthickness=0, bd=0)
        pick["menu"].configure(bg=PANEL, fg=TEXT, font=self.f_small)
        pick.pack(side="right")
        more = tk.Frame(root, bg=BG)
        more.pack(fill="x", padx=16, pady=(4, 14))
        self.button(more, "Connect WhatsApp", lambda: self.brain.typed.put("__whatsapp__"),
                    small=True).pack(side="left", padx=(0, 8))
        self.button(more, "What Sain knows", lambda: self.open_data("memory.json"),
                    small=True).pack(side="left", padx=(0, 8))
        self.button(more, "Settings", lambda: self.open_data("settings.json"),
                    small=True).pack(side="left")

        # click the glowing core (or press Esc) to make Sain stop talking
        self.canvas.bind("<Button-1>", lambda e: self.brain.interrupt())
        root.bind("<Escape>", lambda e: self.brain.interrupt())
        self.canvas.configure(cursor="hand2")

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.brain.start()
        self.pump()
        self.animate()

    # -- widgets ------------------------------------------------------------
    def button(self, parent, text, command, bg="#1b6f8f", small=False):
        return tk.Button(parent, text=text, command=command, bg=bg, fg="white",
                         activebackground=blend(bg, "#ffffff", 0.15),
                         activeforeground="white", relief="flat",
                         font=self.f_small if small else self.f_mid,
                         padx=10 if small else 16, pady=4)

    def toggle(self, parent, label, callback):
        btn = tk.Button(parent, relief="flat", font=self.f_small, padx=10, pady=4,
                        fg="white", activeforeground="white")
        state = {"on": True}

        def paint():
            on = state["on"]
            btn.configure(text=f"{label}: {'ON' if on else 'OFF'}",
                          bg="#1b6f8f" if on else "#2a333b",
                          activebackground="#2390b8" if on else "#3a454f")

        def click():
            state["on"] = not state["on"]
            paint()
            callback(state["on"])

        btn.configure(command=click)
        paint()
        btn.pack(side="left", padx=(0, 8))

    def pick_voice(self, label):
        import audio
        self.write("sys", f"Switching voice to {label}...")
        self.brain.interrupt()
        self.brain.typed.put("__voice__:" + audio.VOICES[label])

    def open_data(self, name):
        path = os.path.join(DATA, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write("[]")
        open_file(path)
        if name == "settings.json":
            self.write("sys", "Settings opened. Save the file, then restart Sain.")

    def send(self, _event=None):
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.write("you", text)
        if self.confirm_bar.winfo_ismapped():
            low = text.lower()
            if NO.search(low) or YES.search(low):
                self.brain.answers.put(bool(YES.search(low)) and not NO.search(low))
                return
        self.brain.typed.put(text)

    def write(self, who, text, new_line=True):
        self.log.configure(state="normal")
        if new_line:
            if self.log.index("end-1c") != "1.0":
                self.log.insert("end", "\n")
            if who in ("you", "sain"):
                self.log.insert("end", "You   " if who == "you" else "Sain   ", ("who", who))
        self.log.insert("end", text, who)
        self.log.configure(state="disabled")
        self.log.see("end")

    def restart(self):
        subprocess.Popen([sys.executable, os.path.join(HERE, "sain.py")], cwd=HERE)
        self.close()

    def close(self):
        try:
            self.root.destroy()
        finally:
            os._exit(0)

    # -- messages from the brain ---------------------------------------------
    def pump(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "state":
                    self.mode = msg[1]
                    accent = self.mode in ("error", "thinking", "working", "hearing", "confirm")
                    self.status.configure(text=msg[2], fg=COLORS[self.mode] if accent else TEXT)
                elif kind == "level":
                    self.level = max(msg[1], self.level)
                elif kind == "log":
                    self.write(msg[1], msg[2])
                elif kind == "log_start":
                    self.write(msg[1], "")
                elif kind == "log_more":
                    self.write("sain", msg[1], new_line=False)
                elif kind == "confirm":
                    if msg[1]:
                        self.confirm_bar.pack(fill="x", padx=16, pady=(10, 0), before=self.row)
                        self.root.after(50, lambda: self.log.see("end"))
                    else:
                        self.confirm_bar.pack_forget()
                elif kind == "draft":
                    self.write("sys", f"Draft to {msg[1]}:")
                    self.write("you", msg[2])
                elif kind == "updated":
                    self.banner.pack(fill="x", before=self.root.winfo_children()[1])
                elif kind == "quit":
                    self.root.after(600, self.close)
        except queue.Empty:
            pass
        self.root.after(40, self.pump)

    # -- the animated core -----------------------------------------------------
    def animate(self):
        c = self.canvas
        c.delete("all")
        t = time.time() - self.t0
        cx, cy = 160, 145
        col = COLORS.get(self.mode, COLORS["idle"])
        self.level *= 0.85

        speed = {"thinking": 6.0, "working": 6.0, "speaking": 2.0,
                 "hearing": 3.0, "boot": 3.0}.get(self.mode, 0.8)
        self.angle = (self.angle + speed) % 360

        if self.mode == "speaking":
            pulse = 0.5 + 0.5 * abs(math.sin(t * 7)) * (0.6 + 0.4 * math.sin(t * 2.3))
        elif self.mode in ("listening", "hearing", "confirm"):
            pulse = 0.15 + 0.85 * self.level
        elif self.mode in ("thinking", "working"):
            pulse = 0.35 + 0.15 * math.sin(t * 4)
        elif self.mode == "error":
            pulse = 0.3 + 0.3 * abs(math.sin(t * 3))
        else:
            pulse = 0.2 + 0.1 * math.sin(t * 1.5)

        glow_r = 70 + 45 * pulse
        for i in range(10, 0, -1):
            r = glow_r * i / 10
            c.create_oval(cx - r, cy - r, cx + r, cy + r,
                          fill=blend(BG, col, 0.05 + 0.04 * (10 - i) * (0.4 + pulse)),
                          outline="")
        for i in range(6):
            c.create_arc(cx - 128, cy - 128, cx + 128, cy + 128,
                         start=self.angle + i * 60, extent=38,
                         style="arc", outline=col, width=4)
        c.create_oval(cx - 108, cy - 108, cx + 108, cy + 108,
                      outline=blend(BG, col, 0.5), width=1)
        for i in range(24):
            a = math.radians(-self.angle * 0.6 + i * 15)
            r1, r2 = (100, 108) if i % 3 else (92, 108)
            c.create_line(cx + r1 * math.cos(a), cy + r1 * math.sin(a),
                          cx + r2 * math.cos(a), cy + r2 * math.sin(a),
                          fill=blend(BG, col, 0.7), width=2)
        if self.mode in ("thinking", "working", "boot"):
            c.create_arc(cx - 82, cy - 82, cx + 82, cy + 82, start=-self.angle * 2,
                         extent=90, style="arc", outline=col, width=3)
        r = 36 + 22 * pulse
        c.create_oval(cx - r, cy - r, cx + r, cy + r,
                      fill=blend(BG, col, 0.35), outline=col, width=3)
        r2 = r * 0.55
        c.create_oval(cx - r2, cy - r2, cx + r2, cy + r2,
                      fill=blend(col, "#ffffff", 0.2 + 0.5 * pulse), outline="")

        self.root.after(33, self.animate)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
