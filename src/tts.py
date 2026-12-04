# tts.py
"""TRON's own voice, generated on this PC: Kokoro-82M, the engine inside Voicebox.

Voicebox was tested here first (its PyTorch Kokoro, 2.6x real time on this CPU). Running the whole Voicebox
app as a server just to reach that engine would mean a second program, its own Python 3.12 and several GB
of dependencies; kokoro-onnx runs the same model and voices inside TRON. Measured on this laptop: about a
second per sentence (2.4x real time). The int8 build was slower here (0.6x) and isn't used.

TRON's default voice is Windows' own Microsoft David (SAPI, rendered to memory so it plays through the same
speaker and stops on the same hotkey); set VOICE to a Kokoro voice name such as "am_michael" to use Kokoro.

Long replies are spoken sentence by sentence, so the first words play while the rest is still being made.
"""
import re
import threading

import config

VOICE = "online"         # "online": the online voice itself, cloned (voice_server.py); or a Windows/Kokoro voice
ONLINE_VOICE = "orus"    # the Gemini voice TRON uses online (cfg.voice_name), which "online" speaks in
FEMALE = {"aoede", "kore", "leda", "zephyr", "callirrhoe", "autonoe", "despina", "erinome", "laomedeia",
          "achernar", "gacrux", "pulcherrima", "vindemiatrix", "sulafat"}
WINDOWS_VOICES = ("david", "zira", "hazel")   # installed with Windows; anything else is a Kokoro voice
KOKORO_VOICES = ("am_michael", "am_adam", "bm_george", "bm_lewis", "af_heart", "bf_emma")
SPEED = 1.05
_sapi = threading.local()   # SAPI is a COM object: one per thread
_engine = None
_lock = threading.Lock()


def engine():
    global _engine
    with _lock:
        if _engine is None:
            from kokoro_onnx import Kokoro
            folder = config.app_dir() / "models" / "kokoro"
            _engine = Kokoro(str(folder / "kokoro-v1.0.onnx"), str(folder / "voices-v1.0.bin"))
    return _engine


def _windows_voice(sentence: str, name: str):
    import comtypes
    import comtypes.client
    import numpy as np
    if not hasattr(_sapi, "voice"):
        comtypes.CoInitialize()
        _sapi.voice, _sapi.name = comtypes.client.CreateObject("SAPI.SpVoice"), None
    if _sapi.name != name:
        for token in _sapi.voice.GetVoices():
            if name in token.GetDescription().lower():
                _sapi.voice.Voice = token
                break
        _sapi.name = name
    stream = comtypes.client.CreateObject("SAPI.SpMemoryStream")
    stream.Format.Type = 22                  # SAFT22kHz16BitMono
    _sapi.voice.AudioOutputStream = stream
    _sapi.voice.Speak(sentence)
    return np.frombuffer(bytes(stream.GetData()), dtype=np.int16).astype(np.float32) / 32768, 22050


def use(cfg) -> None:
    """Speak as this identity: its offline voice setting and the online voice it should sound like."""
    global VOICE, ONLINE_VOICE
    VOICE = getattr(cfg, "local_voice", None) or VOICE
    ONLINE_VOICE = str(getattr(cfg, "voice_name", None) or ONLINE_VOICE).lower()


# --------------------------------------------------------------------------- the online voice, offline
def clone_dir():
    return config.app_dir() / "models" / "voice_clone"


def _engine_python():
    return config.app_dir() / "voice_engine" / ".venv" / "Scripts" / "python.exe"


def _server_script():
    """voice_server.py beside the engine: copied there, since a packed exe has no .py files to point at."""
    import sys
    from pathlib import Path
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    source, target = base / "voice_server.py", config.app_dir() / "voice_engine" / "server.py"
    text = source.read_text(encoding="utf-8")
    if not target.exists() or target.read_text(encoding="utf-8") != text:
        target.write_text(text, encoding="utf-8")
    return target


def _engine_env(offline: bool) -> dict:
    import os
    from pathlib import Path
    env = {**os.environ, "HF_HOME": str(config.app_dir() / "voice_engine" / "hf"), "PYTHONIOENCODING": "utf-8"}
    token = Path.home() / ".cache" / "huggingface" / "token"     # where `hf auth login` saves it
    if token.exists():
        env["HF_TOKEN_PATH"] = str(token)
    if offline:
        env["HF_HUB_OFFLINE"] = "1"   # the model is on disk: never wait on a network that is down
    return env


class _Pocket:
    """The voice_server.py child process. One sentence at a time; any failure retires it (callers fall back)."""

    def __init__(self):
        import subprocess
        log = open(config.app_dir() / "voice_engine" / "server.log", "a", encoding="utf-8")
        self.proc = subprocess.Popen([str(_engine_python()), str(_server_script())], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=log, env=_engine_env(offline=True),
                                     creationflags=0x08000000)
        self.lock = threading.Lock()
        if self.proc.stdout.readline().strip() != b"READY":
            self.proc.kill()
            raise RuntimeError("the offline voice engine didn't start (voice_engine/server.log)")

    def speak(self, text: str, voice: str):
        import json
        import numpy as np
        with self.lock:
            self.proc.stdin.write((json.dumps({"text": text, "voice": voice}) + "\n").encode())
            self.proc.stdin.flush()
            header = json.loads(self.proc.stdout.readline() or b"{}")
            if "n" not in header:
                raise RuntimeError(header.get("error", "the offline voice engine stopped"))
            raw = self.proc.stdout.read(header["n"] * 4)
        return np.frombuffer(raw, dtype=np.float32), header["sr"]


_pocket = []
_starting = threading.Event()   # set while the engine loads (~12 s: PyTorch), so a sentence can wait for it
_used = [0.0]
IDLE_SECONDS = 600              # it holds ~840 MB: let go after 10 quiet minutes, unless the local brain is on
keep_engine = [False]


def pocket(wait: bool = True):
    """The running voice engine (started on first use); None when it isn't installed or won't start.
    wait=False starts it in the background and returns at once."""
    import time
    if _pocket and _pocket[0].proc.poll() is None:
        _used[0] = time.monotonic()
        return _pocket[0]
    if not _engine_python().exists():
        return None
    if not _starting.is_set():
        _starting.set()
        threading.Thread(target=_start, daemon=True, name="tron-voice-engine").start()
    if not wait:
        return None
    deadline = time.monotonic() + 30
    while _starting.is_set() and time.monotonic() < deadline:
        time.sleep(0.1)
    return _pocket[0] if _pocket and _pocket[0].proc.poll() is None else None


def _start() -> None:
    import time
    try:
        engine = _Pocket()
        _pocket[:] = [engine]
        _used[0] = time.monotonic()
        threading.Thread(target=_release_when_idle, args=(engine,), daemon=True).start()
    except Exception:
        _pocket.clear()
    finally:
        _starting.clear()


def _release_when_idle(engine) -> None:
    import time
    while engine.proc.poll() is None:
        time.sleep(30)
        if not keep_engine[0] and time.monotonic() - _used[0] > IDLE_SECONDS:
            release()
            return


def release() -> None:
    """Stop the voice engine and free its memory (the whole process tree)."""
    engine = _pocket[0] if _pocket else None
    _pocket.clear()
    if engine is None:
        return
    try:
        import psutil
        parent = psutil.Process(engine.proc.pid)
        for proc in parent.children(recursive=True) + [parent]:
            proc.kill()
    except Exception:
        pass


def _phrase(sentence: str):
    """A pre-made recording of this exact sentence in the online voice, if there is one."""
    import wave
    import numpy as np
    import voice_server
    path = clone_dir() / "phrases" / ONLINE_VOICE / voice_server.phrase_name(sentence)
    if not path.exists():
        return None
    with wave.open(str(path)) as f:
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768, f.getframerate()


def synth(sentence: str):
    """(audio, sample_rate) for one sentence in TRON's voice."""
    if VOICE == "online":
        ready = _phrase(sentence)
        if ready is not None:
            pocket(wait=False)            # warm up behind the pre-made lines
            return ready
        engine = pocket()
        if engine is not None:
            try:
                return engine.speak(sentence, ONLINE_VOICE)
            except Exception:
                release()                 # restarted on the next sentence
        return _windows_voice(sentence, "zira" if ONLINE_VOICE in FEMALE else "david")
    if VOICE in WINDOWS_VOICES:
        return _windows_voice(sentence, VOICE)
    return engine().create(sentence, voice=VOICE, speed=SPEED, lang="en-us")


# What TRON says when the internet goes, before the voice engine has loaded: recorded ahead of time.
OFFLINE_LINES = (
    "I can't reach the internet, sir. Trying to reconnect.", "Checking the Wi-Fi radio.", "We're online, sir.",
    "Wi-Fi was switched off. It's back on and we're online, sir.",
    "This PC has no saved Wi-Fi networks, sir, so I can't reconnect on my own.",
    "None of your saved Wi-Fi networks are in range, sir.", "Fixed it by clearing the DNS cache, sir. We're online.",
    "I'll carry on with my offline brain, sir.", "Until then I'm in offline mode. What do you need?",
    "Okay, I won't.", "Good morning, sir. How may I help?", "Good afternoon, sir. How may I help?",
    "Good evening, sir. How may I help?", "This is how I sound, sir.")

SAMPLE_TEXT = ("Say in a calm, confident, warm assistant voice, natural pace: Good evening, sir. I've checked your "
               "calendar, and you're free until seven. The download finished a few minutes ago, and your earbuds "
               "are at eighty percent. Shall I play something while you work? Just say the word, and I'll take "
               "care of it.")


def prepare_online_voice(cfg) -> str:
    """While online: record ~14 s of the online voice from Gemini's speech model (same voices as Live), then
    clone it for offline use. Cloning is retried at most daily (it needs Kyutai's gated weights). Never raises."""
    import datetime
    import subprocess
    import wave
    voice = str(getattr(cfg, "voice_name", "") or "").lower()
    key = str(getattr(cfg, "gemini_api_key", "") or "")
    if not voice or getattr(cfg, "local_voice", "online") != "online":
        return "not needed"
    folder = clone_dir()
    folder.mkdir(parents=True, exist_ok=True)
    recording, saved = folder / f"{voice}.wav", folder / f"{voice}.safetensors"
    try:
        if not recording.exists() and key and "YOUR_" not in key:
            from google import genai
            from google.genai import types
            reply = genai.Client(api_key=key).models.generate_content(
                model="gemini-2.5-flash-preview-tts", contents=SAMPLE_TEXT,
                config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice.capitalize())))))
            with wave.open(str(recording), "wb") as out:
                out.setnchannels(1), out.setsampwidth(2), out.setframerate(24000)
                out.writeframes(reply.candidates[0].content.parts[0].inline_data.data)
        if not _engine_python().exists():
            return "no offline voice engine"
        quiet = 0x08000000 | 0x00004000    # no window, below-normal priority: never slows a game
        tried = folder / f"{voice}.tried"
        recent = tried.exists() and datetime.datetime.now().timestamp() - tried.stat().st_mtime < 86400
        if not saved.exists() and recording.exists() and not recent:
            tried.touch()
            subprocess.run([str(_engine_python()), str(_server_script()), "--export", voice], env=_engine_env(False),
                           capture_output=True, timeout=600, creationflags=quiet)
        phrases = folder / "phrases" / voice
        made = phrases / ("clone" if saved.exists() else "stand-in")
        if not made.exists():
            import json
            import shutil
            shutil.rmtree(phrases, ignore_errors=True)
            lines = sorted({s for text in OFFLINE_LINES for s in sentences(text)})
            subprocess.run([str(_engine_python()), str(_server_script()), "--render", voice, str(phrases)],
                           input=json.dumps(lines).encode(), env=_engine_env(True), capture_output=True,
                           timeout=900, creationflags=quiet)
            made.parent.mkdir(parents=True, exist_ok=True)
            made.touch()
        return "cloned" if saved.exists() else "stand-in voice until cloning access"
    except Exception as exc:
        return f"failed: {type(exc).__name__}"


def sentences(text: str) -> list:
    """Splits on sentence ends; tiny fragments ride along with the next sentence."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    merged = []
    for part in parts:
        if merged and len(merged[-1]) < 12:
            merged[-1] += " " + part
        else:
            merged.append(part)
    return merged


def say(text: str, device=None, stop: threading.Event = None) -> None:
    """Speaks text through `device` (None follows Windows' current output). Returns when done, or as soon
    as `stop` is set — the next sentence is never started after an interruption."""
    import queue
    import sounddevice as sd
    import audio_io
    clips: queue.Queue = queue.Queue(maxsize=2)

    def make():
        for sentence in sentences(text):
            if stop is not None and stop.is_set():
                break
            clips.put(synth(sentence))
        clips.put(None)

    threading.Thread(target=make, daemon=True).start()
    output = audio_io.resolve_output(device)
    while True:
        clip = clips.get()
        if clip is None or (stop is not None and stop.is_set()):
            sd.stop()
            return
        sd.play(clip[0], clip[1], device=output)
        sd.wait()
