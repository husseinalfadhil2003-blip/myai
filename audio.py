"""
Sain's ears and mouth.

Mouth: natural speech with Piper (https://github.com/OHF-Voice/piper1-gpl).
       Voices download once into data/voices.
Ears:  Silero voice detection (from openWakeWord) decides when you start and
       stop talking, Whisper (faster-whisper) turns it into text, and
       openWakeWord listens for the wake word if a wake word model is available.
"""

import glob
import os
import threading
import time

import numpy as np

SAMPLE_RATE = 16000
FRAME = 1280  # 80 ms, what openWakeWord expects

# Voices you can pick in the app (all free, from the Piper voice library)
VOICES = {
    "Ryan (US male)": "en_US-ryan-high",
    "Alan (UK male)": "en_GB-alan-medium",
    "Northern (UK male)": "en_GB-northern_english_male-medium",
    "Joe (US male)": "en_US-joe-medium",
    "Lessac (US female)": "en_US-lessac-high",
    "Jenny (UK female)": "en_GB-jenny_dioco-medium",
    "Kareem (Arabic)": "ar_JO-kareem-medium",
}


# ----------------------------------------------------------------------------
# Mouth
# ----------------------------------------------------------------------------
class Mouth:
    def __init__(self, data_dir, voice="en_US-ryan-high", speed=1.0):
        import sounddevice as sd
        self.sd = sd
        self.dir = os.path.join(data_dir, "voices")
        os.makedirs(self.dir, exist_ok=True)
        self.voice = None
        self.voice_name = None
        self.speed = speed
        self.stopped = False
        self.playing_until = 0.0
        self.lock = threading.Lock()
        self.load(voice)

    def load(self, name):
        """Load a Piper voice, downloading it the first time (~60-110 MB)."""
        from piper_tts import PiperVoice
        from piper_tts.download_voices import download_voice
        path = os.path.join(self.dir, name + ".onnx")
        if not os.path.exists(path):
            download_voice(name, self.dir)
        self.voice = PiperVoice.load(path)
        self.voice_name = name

    def synth(self, text):
        from piper_tts.config import SynthesisConfig
        cfg = SynthesisConfig(length_scale=1.0 / max(0.5, self.speed))
        chunks = list(self.voice.synthesize(text, syn_config=cfg))
        if not chunks:
            return None, 22050
        audio = np.concatenate([c.audio_float_array for c in chunks])
        return audio, chunks[0].sample_rate

    def say(self, text):
        """Start speaking `text`. Returns as soon as playback has started, so the
        next sentence can be prepared while this one plays."""
        if self.stopped:
            return
        audio, sr = self.synth(text)
        if audio is None:
            return
        self.wait()
        if self.stopped:
            return
        audio = np.concatenate([audio, np.zeros(int(sr * 0.12), dtype=audio.dtype)])
        with self.lock:
            self.sd.play(audio, sr)
            self.playing_until = time.time() + len(audio) / sr

    def wait(self):
        """Block until the current sentence has finished (or stop() was called)."""
        while time.time() < self.playing_until and not self.stopped:
            time.sleep(0.02)
        if self.stopped:
            self.sd.stop()

    def stop(self):
        self.stopped = True
        self.playing_until = 0
        try:
            self.sd.stop()
        except Exception:
            pass

    def busy(self):
        return time.time() < self.playing_until

    def chime(self):
        """Short two-tone 'I'm listening' sound."""
        sr = 22050
        def tone(f, d):
            t = np.linspace(0, d, int(sr * d), False)
            env = np.minimum(1, np.minimum(t / 0.01, (d - t) / 0.04))
            return 0.25 * np.sin(2 * np.pi * f * t) * env
        self.sd.play(np.concatenate([tone(880, 0.09), tone(1320, 0.12)]).astype(np.float32), sr)
        self.sd.wait()


# ----------------------------------------------------------------------------
# Ears
# ----------------------------------------------------------------------------
class Ears:
    def __init__(self, data_dir, whisper_model="small.en", language="en",
                 wake_model="", name_hint="Sain"):
        import sounddevice as sd
        from faster_whisper import WhisperModel
        import openwakeword
        from openwakeword import utils as oww_utils
        from openwakeword.vad import VAD

        self.sd = sd
        self.language = language or None
        self.name_hint = name_hint

        # Models openWakeWord needs (small, downloaded once from GitHub)
        res = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models")
        needed = ["silero_vad.onnx", "melspectrogram.onnx", "embedding_model.onnx"]
        pretrained = wake_model if wake_model and not wake_model.endswith(".onnx") else None
        if not all(os.path.exists(os.path.join(res, n)) for n in needed) or \
                (pretrained and not glob.glob(os.path.join(res, pretrained + "*.onnx"))):
            oww_utils.download_models(model_names=[pretrained] if pretrained else ["alexa"])
        self.vad = VAD()

        # Wake word: a model in data/wakewords (yours) or wakewords (shipped with
        # Sain) is used automatically; otherwise the wake_model setting
        app_dir = os.path.dirname(os.path.abspath(__file__))
        custom = sorted(glob.glob(os.path.join(data_dir, "wakewords", "*.onnx"))) + \
            sorted(glob.glob(os.path.join(app_dir, "wakewords", "*.onnx")))
        target = custom[0] if custom else (wake_model or "")
        self.oww = None
        self.wake_name = ""
        if target:
            from openwakeword.model import Model
            self.oww = Model(wakeword_models=[target], inference_framework="onnx")
            self.wake_name = os.path.splitext(os.path.basename(target))[0]

        self.whisper = WhisperModel(whisper_model, device="cpu", compute_type="int8")

    @property
    def has_wake_model(self):
        return self.oww is not None

    def _stream(self):
        return self.sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                   blocksize=FRAME)

    def wait_for_wake_word(self, should_stop=None, on_level=None, threshold=0.5,
                           confirm_words=None):
        """Listen until the wake word model fires. Returns True, or False if stopped.

        If confirm_words is given, a quick Whisper check of the last two seconds
        must hear one of them too, which removes most false wake-ups."""
        self.oww.reset()
        recent = []
        with self._stream() as stream:
            while True:
                data, _ = stream.read(FRAME)
                frame = data[:, 0].copy()
                recent = (recent + [frame])[-25:]  # last 2 seconds
                if on_level:
                    on_level(min(1.0, float(np.abs(frame).mean()) / 1500))
                scores = self.oww.predict(frame)
                if max(scores.values()) >= threshold:
                    self.oww.reset()
                    if not confirm_words or self._heard_any(recent, confirm_words):
                        return True
                    recent = []
                if should_stop and should_stop():
                    return False

    def _heard_any(self, frames, words):
        audio = np.concatenate(frames).astype(np.float32) / 32768.0
        segments, _ = self.whisper.transcribe(
            audio, language=self.language, beam_size=1, vad_filter=False,
            initial_prompt=f"Hey {self.name_hint}." if self.name_hint else None,
            condition_on_previous_text=False)
        text = " ".join(s.text for s in segments).lower()
        return any(w in text for w in words)

    def record(self, should_stop=None, on_level=None, on_start=None,
               silence_seconds=0.9, max_seconds=25, wait_seconds=None):
        """Record one sentence: waits for you to start talking (Silero VAD),
        stops when you pause. Returns 16 kHz float audio, or None."""
        self.vad.reset_states()
        pre, frames = [], []
        started, quiet, t_start = False, 0.0, time.time()
        with self._stream() as stream:
            while True:
                data, _ = stream.read(FRAME)
                frame = data[:, 0].copy()
                if on_level:
                    on_level(min(1.0, float(np.abs(frame).mean()) / 1500))
                speech = self.vad.predict(frame, frame_size=640) > 0.5
                if not started:
                    pre = (pre + [frame])[-5:]  # keep 0.4 s before you start
                    if speech:
                        started, frames, t_talk = True, list(pre), time.time()
                        if on_start:
                            on_start()
                    elif should_stop and should_stop():
                        return None
                    elif wait_seconds and time.time() - t_start > wait_seconds:
                        return None
                    continue
                frames.append(frame)
                quiet = 0.0 if speech else quiet + 0.08
                if quiet >= silence_seconds or time.time() - t_talk > max_seconds:
                    break
        audio = np.concatenate(frames).astype(np.float32) / 32768.0
        return audio if len(audio) > SAMPLE_RATE * 0.35 else None

    def transcribe(self, audio):
        if audio is None:
            return ""
        segments, _ = self.whisper.transcribe(
            audio, language=self.language, beam_size=5, vad_filter=True,
            initial_prompt=f"{self.name_hint}, " if self.name_hint else None,
            condition_on_previous_text=False)
        text = " ".join(s.text for s in segments).strip()
        # Whisper sometimes "hears" these in silence
        if text.lower().strip(" .!?") in ("", "you", "thank you", "thanks for watching"):
            return ""
        return text
