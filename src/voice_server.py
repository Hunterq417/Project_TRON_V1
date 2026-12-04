# voice_server.py
"""TRON's offline voice: Kyutai Pocket TTS speaking in the SAME voice as online (Gemini's Orus, Charon, Aoede).

Runs in its own Python (models: dist/voice_engine/.venv, made by `TRON.exe --setup-offline-voice` or by hand),
not inside TRON.exe: PyTorch would double the exe and the 40 s it takes to unpack at every start.
tts.py starts this as a child process and talks to it over pipes:

    stdin:  one JSON line per sentence  {"text": "...", "voice": "orus"}
    stdout: "READY\n" once, then per sentence a JSON header line {"n": samples, "sr": 24000, "kind": "clone"}
            followed by n float32 samples (or a header {"error": "..."} and nothing else)

Voices, best first, from models/voice_clone/ next to TRON:
    <voice>.safetensors   the cloned voice, saved once (fast to load, works offline)
    <voice>.wav           a recording of the online voice; cloned and saved on first use. Cloning needs Kyutai's
                          cloning weights, which their Hugging Face page gates behind accepting their terms.
    a built-in voice      the closest stand-in (picked by voiceprint) until the clone exists

`python voice_server.py --export orus charon` clones and saves voices, then exits (run while online).
"""
import json
import sys
from pathlib import Path

CLONES = Path(__file__).resolve().parent.parent / "models" / "voice_clone"
# Closest built-in voices by TRON's own voiceprint model (models/voices/campplus.onnx), measured 2026-12-05.
STAND_IN = {"orus": "michael", "charon": "charles", "aoede": "eponine", "puck": "michael", "kore": "eponine",
            "fenrir": "charles", "leda": "eponine", "zephyr": "eponine"}
CATALOG = {"cosette", "marius", "javert", "alba", "jean", "anna", "vera", "fantine", "charles", "paul", "eponine",
           "azelma", "george", "mary", "jane", "michael", "eve", "bill_boerst", "peter_yearsley", "stuart_bell",
           "caro_davy"}


def clone(model, name: str):
    """The cloned voice's state, saving it on first use; None if it can't be cloned (yet)."""
    from pocket_tts import export_model_state
    saved, recording = CLONES / f"{name}.safetensors", CLONES / f"{name}.wav"
    if saved.exists():
        return model.get_state_for_audio_prompt(str(saved))
    if not recording.exists():
        return None
    try:
        state = model.get_state_for_audio_prompt(str(recording))
    except ValueError:      # no cloning weights: Kyutai's terms not accepted, or offline before they were fetched
        return None
    export_model_state(state, str(saved))
    return state


def stand_in(name: str) -> str:
    return name if name in CATALOG else STAND_IN.get(name, "michael")


def serve() -> None:
    from pocket_tts import TTSModel
    model = TTSModel.load_model()
    states = {}
    out = sys.stdout.buffer
    out.write(b"READY\n")
    out.flush()
    for line in sys.stdin:
        try:
            request = json.loads(line)
            name = str(request.get("voice") or "orus").lower()
            if name not in states:
                state = clone(model, name)
                states[name] = (state, "clone") if state is not None else \
                    (model.get_state_for_audio_prompt(stand_in(name)), "stand-in")
            state, kind = states[name]
            audio = model.generate_audio(state, str(request["text"])).numpy().astype("float32").reshape(-1)
            out.write(json.dumps({"n": len(audio), "sr": model.sample_rate, "kind": kind}).encode() + b"\n")
            out.write(audio.tobytes())
        except Exception as exc:   # one bad sentence must not end the voice
            out.write(json.dumps({"error": f"{type(exc).__name__}: {exc}"[:300]}).encode() + b"\n")
        out.flush()


def phrase_name(text: str) -> str:
    import hashlib
    return hashlib.sha1(text.strip().lower().encode("utf-8")).hexdigest()[:16] + ".wav"


def render(name: str, folder: str) -> int:
    """Speak each sentence (a JSON list on stdin) to <folder>/<hash>.wav: TRON's fixed offline lines, made while
    online so they play at once while this engine takes its ~12 s to load (PyTorch alone is most of it)."""
    import wave
    from pocket_tts import TTSModel
    model = TTSModel.load_model()
    state = clone(model, name) or model.get_state_for_audio_prompt(stand_in(name))
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    for text in json.loads(sys.stdin.read()):
        audio = model.generate_audio(state, text).numpy().reshape(-1)
        pcm = (audio.clip(-1, 1) * 32767).astype("int16").tobytes()
        with wave.open(str(out / phrase_name(text)), "wb") as f:
            f.setnchannels(1), f.setsampwidth(2), f.setframerate(model.sample_rate)
            f.writeframes(pcm)
    return 0


def export(names) -> int:
    from pocket_tts import TTSModel
    model = TTSModel.load_model()
    failed = 0
    for name in names:
        ok = clone(model, name.lower()) is not None
        failed += not ok
        print(f"{name}: {'cloned' if ok else 'not cloned (no recording, or the cloning weights are not available)'}")
    return 1 if failed else 0


if __name__ == "__main__":
    if "--export" in sys.argv:
        sys.exit(export(sys.argv[sys.argv.index("--export") + 1:]))
    if "--render" in sys.argv:
        at = sys.argv.index("--render")
        sys.exit(render(sys.argv[at + 1], sys.argv[at + 2]))
    serve()
