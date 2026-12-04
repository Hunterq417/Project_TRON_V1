import wave
from types import SimpleNamespace

import numpy as np

import config
import tts
import voice_server


def test_offline_speech_uses_the_online_voice_then_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    tts.use(SimpleNamespace(local_voice="online", voice_name="Aoede"))
    assert (tts.VOICE, tts.ONLINE_VOICE) == ("online", "aoede")
    # a pre-made line plays as recorded
    folder = tmp_path / "models" / "voice_clone" / "phrases" / "aoede"
    folder.mkdir(parents=True)
    with wave.open(str(folder / voice_server.phrase_name("We're online, sir.")), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(24000)
        f.writeframes(np.zeros(2400, dtype=np.int16).tobytes())
    audio, rate = tts.synth("We're online, sir.")
    assert rate == 24000 and len(audio) == 2400
    # no engine installed: Windows' own voice, a woman's for a woman's online voice
    used = []
    monkeypatch.setattr(tts, "_windows_voice", lambda s, name: used.append(name) or (np.zeros(1), 22050))
    tts.synth("Something new.")
    assert used == ["zira"]


def test_a_dead_engine_is_released_and_the_sentence_still_spoken(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    tts.use(SimpleNamespace(local_voice="online", voice_name="Orus"))

    class Broken:
        proc = SimpleNamespace(poll=lambda: None, pid=-1)

        def speak(self, text, voice):
            raise RuntimeError("engine stopped")
    monkeypatch.setattr(tts, "pocket", lambda wait=True: Broken())
    monkeypatch.setattr(tts, "_windows_voice", lambda s, name: (np.zeros(3), 22050))
    assert len(tts.synth("Hello.")[0]) == 3


def test_offline_lines_are_hashed_the_same_however_they_are_cased():
    assert voice_server.phrase_name("We're online, sir.") == voice_server.phrase_name(" we're ONLINE, sir. ")
    assert voice_server.stand_in("orus") == "michael" and voice_server.stand_in("alba") == "alba"


def test_nothing_is_recorded_when_a_windows_voice_is_chosen():
    assert tts.prepare_online_voice(SimpleNamespace(voice_name="Orus", local_voice="david")) == "not needed"
