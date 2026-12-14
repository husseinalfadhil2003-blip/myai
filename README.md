# Sain

Your personal voice assistant, running on your own Windows PC with Ollama.

* **Talk to it:** say **"Hey Sain"**, wait for the chime, then ask. Or type in the box. It answers in a natural
  voice (Piper), and you can pick the voice in the app. Click the glowing circle, or press Esc,
  to make it stop talking.
* **Hears you properly:** Silero voice detection notices when you start and stop talking, and
  Whisper (small.en) writes down what you said. The "Hey Sain" wake word is a custom
  openWakeWord model trained for Sain (see `.github/workflows/train-wakeword.yml`), double-checked
  by Whisper so random sounds don't wake it. If it wakes too easily or not easily enough, change
  `wake_threshold` in Settings (lower = easier).
* **Web:** it searches the internet, reads pages, and opens sites in your browser.
* **WhatsApp:** it tells you who messaged, reads chats, and writes replies for you.
  It always reads the reply to you and waits for your yes before sending.
* **Keeps learning:** it remembers what it learns about you, such as people, preferences and
  how you write. Click **What Sain knows** to see or edit that list.
* **Updates itself:** whenever the code here on GitHub changes, Sain updates the next time
  you open it, and checks every hour while it's running.

Your conversations, memory, settings and WhatsApp login stay on your PC (in
`%LOCALAPPDATA%\Sain\data`). They are never uploaded anywhere. The model runs in your own Ollama.

## Install (once)

1. Make sure **Ollama** is installed and has your Gemma model (`ollama list`).
2. Download this project: the green **Code** button, then **Download ZIP**, then unzip it.
3. Double-click **`Install Sain.bat`**. It installs Python if needed, sets everything up
   (a few minutes), and puts a **Sain** icon on your Desktop and in the Start menu.

From then on, just double-click **Sain** on your Desktop.

## Using it

| Say or type | What happens |
| --- | --- |
| "Hey Sain" ... (chime) ... "what's the weather in Dubai?" | searches the web and answers |
| "Sain, open YouTube" | opens it in your browser |
| "Sain, any new WhatsApp messages?" | lists unread chats with a short summary |
| "Sain, what did Ahmed say?" | reads the chat with Ahmed |
| "Sain, tell Ahmed I'll be there at 8" | drafts the reply, reads it out, sends after your "yes" |
| "Sain, remember that my gym is at 6pm" | saves it to its memory |
| "Goodbye Sain" | closes the app |

**WhatsApp, first time:** click **Connect WhatsApp**. A browser window opens with a QR code.
On your phone open WhatsApp > Settings > Linked devices > Link a device, and scan it.
Leave that window open (you can minimise it). The login is remembered.

> WhatsApp doesn't officially allow automating personal accounts. Sain only acts when you
> ask and sends one message at a time after you approve it, which keeps the risk low, but
> a ban is possible in theory. Don't use it for bulk messages.

**Buttons at the bottom:** turn the microphone, the wake word, or the voice on and off, and
pick a voice from the list on the right. A new voice downloads once (about 60-110 MB).
**Settings** opens `settings.json`, where you can set your name, the language you speak,
the model, and whether Sain must ask before sending WhatsApp replies. Save it and restart Sain.

## If something goes wrong

* **"I can't reach Ollama"**: open the Ollama app. Sain keeps retrying by itself.
* **It doesn't hear you**: Windows Settings > Privacy & security > Microphone, allow
  desktop apps. Stay quiet for the first second after it starts, while it measures room noise.
* **It hears noise or itself**: keep "Wake word" ON, or use headphones.
* **The first start after an update is slow**: it is downloading the new voice and speech
  models once. After that it starts quickly.
* **Web search, WhatsApp and memory are off**: your Ollama is too old for tools; update Ollama.
* **WhatsApp stopped working**: WhatsApp sometimes changes its website. Ask Claude to fix
  `skills.py`; the fix reaches your PC automatically.

## Files

* `sain.py`: the app window and thinking
* `audio.py`: the ears (Silero VAD, openWakeWord, Whisper) and the voice (Piper)
* `skills.py`: web search, web pages, WhatsApp, memory
* `updater.py` / `launcher.py`: self-update, then start the app
* `Install Sain.bat` / `make_shortcut.py`: the one-time installer
