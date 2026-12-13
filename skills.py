"""
Sain's skills: web search, reading web pages, opening sites, and WhatsApp.

Each skill is a plain function. TOOLS describes them to the Gemma model so it
can decide when to use them.
"""

import datetime
import json
import html
import os
import re
import webbrowser
from html.parser import HTMLParser

import requests

HERE = os.path.dirname(os.path.abspath(__file__))


# ----------------------------------------------------------------------------
# Web
# ----------------------------------------------------------------------------
def web_search(query, max_results=5):
    from ddgs import DDGS
    try:
        results = DDGS().text(query, max_results=max_results)
    except Exception as e:
        return f"Search failed: {e}"
    if not results:
        return "No results found."
    return "\n\n".join(f"{r.get('title')}\n{r.get('href')}\n{r.get('body')}"
                       for r in results)


class _TextOnly(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def read_webpage(url, max_chars=6000):
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
    except requests.RequestException as e:
        return f"Could not open the page: {e}"
    p = _TextOnly()
    p.feed(r.text)
    text = html.unescape("".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()
    return text[:max_chars] or "The page had no readable text."


def open_website(url_or_search):
    target = url_or_search.strip()
    if not re.match(r"^https?://", target):
        if "." in target and " " not in target:
            target = "https://" + target
        else:
            target = "https://www.google.com/search?q=" + requests.utils.quote(target)
    webbrowser.open(target)
    return f"Opened {target} in the browser."


def current_time():
    return datetime.datetime.now().strftime("%A %d %B %Y, %H:%M")


# ----------------------------------------------------------------------------
# WhatsApp (through WhatsApp Web in its own browser window)
# ----------------------------------------------------------------------------
class WhatsApp:
    """Drives WhatsApp Web in a separate Edge/Chrome window that keeps you
    logged in (the login is saved in data/whatsapp_profile).

    WhatsApp changes its website from time to time; if a skill stops working,
    the selectors below are the place to fix."""

    def __init__(self, profile_folder, notify):
        self.PROFILE = profile_folder
        self.notify = notify   # function to show a status message in the window
        self.pw = None
        self.page = None

    # -- connection -------------------------------------------------------
    def connect(self):
        if self.page is not None:
            try:
                self.page.title()
                return
            except Exception:
                self.page = None
        from playwright.sync_api import sync_playwright
        if self.pw is None:
            self.pw = sync_playwright().start()
        ctx = None
        for channel in ("msedge", "chrome", None):
            try:
                kw = {"channel": channel} if channel else {}
                ctx = self.pw.chromium.launch_persistent_context(
                    self.PROFILE, headless=False, viewport=None,
                    args=["--window-size=1100,800"], **kw)
                break
            except Exception:
                continue
        if ctx is None:
            raise RuntimeError("Couldn't open a browser for WhatsApp. "
                               "Please install Microsoft Edge or Google Chrome.")
        self.page = ctx.pages[0] if ctx.pages else ctx.new_page()
        self.page.goto("https://web.whatsapp.com")
        try:
            self.page.wait_for_selector("#pane-side", timeout=20000)
        except Exception:
            self.notify("Scan the QR code in the WhatsApp window with your phone\n"
                        "(WhatsApp > Settings > Linked devices). I'll wait.")
            self.page.wait_for_selector("#pane-side", timeout=180000)
        self.page.wait_for_timeout(1500)

    # -- helpers ----------------------------------------------------------
    def _open_chat(self, name):
        p = self.page
        box = p.locator('#side div[contenteditable="true"]').first
        box.click()
        p.keyboard.press("Control+A")
        p.keyboard.press("Backspace")
        box.type(name, delay=30)
        p.wait_for_timeout(1500)
        # pick the first chat in the results
        p.keyboard.press("Enter")
        try:
            p.wait_for_selector("#main", timeout=8000)
        except Exception:
            raise RuntimeError(f"I couldn't find a chat called {name}.")
        p.wait_for_timeout(1000)
        title = p.evaluate("""() => {
            const h = document.querySelector('#main header');
            if (!h) return '';
            const s = h.querySelector('span[dir=auto], span[title]');
            return s ? (s.getAttribute('title') || s.innerText) : h.innerText.split('\\n')[0];
        }""")
        return title or name

    # -- skills -----------------------------------------------------------
    def unread(self, limit=10):
        self.connect()
        rows = self.page.evaluate("""(limit) => {
            const out = [];
            const items = document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]');
            for (const it of items) {
                const badge = it.querySelector('[aria-label*="unread"]');
                if (!badge) continue;
                const t = it.querySelector('span[title]');
                const lines = it.innerText.split('\\n').map(s => s.trim()).filter(Boolean);
                out.push({
                    chat: t ? t.getAttribute('title') : lines[0],
                    unread: badge.innerText || badge.getAttribute('aria-label'),
                    preview: lines.slice(2, -1).join(' ') || lines.slice(1).join(' '),
                });
                if (out.length >= limit) break;
            }
            return out;
        }""", limit)
        if not rows:
            return "No unread WhatsApp chats."
        return "\n".join(f"{r['chat']} ({r['unread']} unread): {r['preview']}" for r in rows)

    def read_chat(self, name, count=15):
        self.connect()
        title = self._open_chat(name)
        msgs = self.page.evaluate("""(count) => {
            const nodes = [...document.querySelectorAll('#main [data-pre-plain-text]')].slice(-count);
            return nodes.map(n => {
                const meta = n.getAttribute('data-pre-plain-text') || '';
                const txt = (n.querySelector('.selectable-text') || n).innerText;
                return meta.trim() + ' ' + txt.trim();
            });
        }""", count)
        if not msgs:
            return f"Opened the chat with {title}, but I couldn't read any text messages."
        return f"Last messages with {title}:\n" + "\n".join(msgs)

    def send(self, name, message):
        self.connect()
        title = self._open_chat(name)
        box = self.page.locator('footer div[contenteditable="true"]').last
        box.click()
        lines = message.split("\n")
        for i, line in enumerate(lines):
            box.type(line, delay=10)
            if i < len(lines) - 1:
                self.page.keyboard.press("Shift+Enter")
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(800)
        return f"Sent to {title}."


# ----------------------------------------------------------------------------
# What the model is told about the skills
# ----------------------------------------------------------------------------
def _tool(_name, _description, **params):
    required = [k for k, v in params.items() if not v.pop("optional", False)]
    return {"type": "function", "function": {
        "name": _name, "description": _description,
        "parameters": {"type": "object", "properties": params, "required": required}}}


TOOLS = [
    _tool("web_search", "Search the internet for up-to-date information, news, "
          "prices, weather, facts you are not sure about.",
          query={"type": "string", "description": "what to search for"}),
    _tool("read_webpage", "Read the text of a web page, e.g. a search result, to get details.",
          url={"type": "string", "description": "full https:// address"}),
    _tool("open_website", "Open a website or a Google search in the user's browser "
          "so they can see it on screen.",
          url_or_search={"type": "string", "description": "a web address, or words to search"}),
    _tool("whatsapp_unread", "List WhatsApp chats that have unread messages, with a preview."),
    _tool("whatsapp_read_chat", "Read the latest messages in one WhatsApp chat.",
          name={"type": "string", "description": "contact or group name as saved in WhatsApp"},
          count={"type": "integer", "description": "how many messages, default 15", "optional": True}),
    _tool("whatsapp_send", "Send a WhatsApp message on the user's behalf. Write it the way "
          "the user would write it, in first person. The user is asked to confirm first.",
          name={"type": "string", "description": "contact or group name as saved in WhatsApp"},
          message={"type": "string", "description": "the exact message text to send"}),
]


# ----------------------------------------------------------------------------
# Long-term memory: what Sain learns about you, kept in data/memory.json
# ----------------------------------------------------------------------------
class Memory:
    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, "memory.json")
        self.facts = []
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    self.facts = json.load(f)
            except (OSError, ValueError):
                self.facts = []

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.facts, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def remember(self, fact):
        fact = fact.strip()
        if not fact:
            return "Nothing to remember."
        if any(f["fact"].lower() == fact.lower() for f in self.facts):
            return "I already knew that."
        self.facts.append({"fact": fact, "added": datetime.date.today().isoformat()})
        self.save()
        return f"Remembered: {fact}"

    def forget(self, about):
        words = [w for w in re.findall(r"\w+", about.lower()) if len(w) > 2]
        keep, gone = [], []
        for f in self.facts:
            low = f["fact"].lower()
            (gone if words and all(w in low for w in words) else keep).append(f)
        self.facts = keep
        self.save()
        return f"Forgot {len(gone)} thing(s)." if gone else "I had nothing saved about that."

    def as_text(self):
        return "\n".join(f"- {f['fact']}" for f in self.facts[-300:])


TOOLS += [
    _tool("remember", "Save a lasting fact about the user so you know it in future "
          "conversations: their name, preferences, people in their life, plans, how they "
          "like to write messages, corrections they give you. Use it on your own whenever "
          "you learn something worth keeping.",
          fact={"type": "string", "description": "one short fact, e.g. 'Ahmed is the user's brother'"}),
    _tool("forget", "Delete saved facts about something when the user asks you to forget it "
          "or a fact is wrong.",
          about={"type": "string", "description": "words that identify the fact(s)"}),
]
