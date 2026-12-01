import json
from types import SimpleNamespace

import pytest

import bluetooth_devices as bt
import dictation
import objects
import offline
import openrouter
import radio_control

NOISE, ONEPLUS, STONE = "08e4df994c27", "0812878482cb", "744fc9b4cb10"
PAIRED = {NOISE: "Noise Buds Venus", ONEPLUS: "OnePlus Nord Buds 3", STONE: "Stone 352"}


# --------------------------------------------------------------------------- batteries and names
def test_only_connected_devices_report_a_battery(monkeypatch):
    """Windows keeps a device's last level after it disconnects: the OnePlus buds' old 90% must not be said."""
    monkeypatch.setattr(bt, "connected", lambda: {STONE: "Stone 352", "aabbccddeeff": "Mouse"})
    monkeypatch.setattr(bt, "_battery_nodes", lambda: [
        (f"BTHENUM\\{{0000111E}}\\7&0&{ONEPLUS.upper()}_C00000000", 90),
        (f"BTHENUM\\{{0000111E}}\\7&0&{STONE.upper()}_C00000000", 50)])
    assert bt.describe_connected() == "Stone 352 (battery 50%) and Mouse"


def test_names_match_the_product_and_generic_words_match_every_fit():
    names = lambda query: [PAIRED[a] for a in bt.match(query, PAIRED)]
    assert names("one plus") == names("connect my OnePlus earbuds") == ["OnePlus Nord Buds 3"]
    assert names("my earbuds") == names("my headphones") == ["Noise Buds Venus", "OnePlus Nord Buds 3"]
    assert names("the stone speaker") == ["Stone 352"] and names("iphone") == []


# --------------------------------------------------------------------------- connecting
@pytest.fixture
def pc(monkeypatch):
    """A PC where only the devices in pc.reachable answer a connect request."""
    pc = SimpleNamespace(on={}, reachable=set(), asked=[], radio="Bluetooth is on")
    monkeypatch.setattr(bt, "audio_devices", lambda: PAIRED)
    monkeypatch.setattr(bt, "connected", lambda: dict(pc.on))
    monkeypatch.setattr(bt, "_CONNECT_WAIT", 0)
    monkeypatch.setattr(bt, "_wait_until", lambda address, want: (address in pc.on) == want)
    monkeypatch.setattr(bt.time, "sleep", lambda s: None)
    monkeypatch.setattr(radio_control, "radio_status", lambda: pc.radio)

    def request(address, connect):
        pc.asked.append((address, connect))
        if not connect:
            pc.on.pop(address, None)
        elif address in pc.reachable:
            pc.on[address] = PAIRED[address]
    monkeypatch.setattr(bt, "_request", request)
    return pc


def test_my_earbuds_turns_bluetooth_on_and_tries_each_until_one_connects(pc, monkeypatch):
    pc.radio, pc.reachable = "Bluetooth is off", {ONEPLUS}
    monkeypatch.setattr(radio_control, "set_radio", lambda kind, on: "Bluetooth is on, sir")
    reply = bt.connect_device({"name": "my earbuds"})
    assert pc.asked == [(NOISE, True), (ONEPLUS, True)]
    assert "turned it on" in reply and reply.endswith("OnePlus Nord Buds 3 is connected, sir")


def test_it_never_claims_a_connection_windows_does_not_show(pc):
    reply = bt.connect_device({"name": "oneplus"})
    assert "couldn't connect OnePlus Nord Buds 3" in reply
    assert pc.asked == [(ONEPLUS, True)]          # naming one device never touches another


def test_disconnecting_touches_only_the_connected_match(pc):
    pc.on = {STONE: "Stone 352"}
    assert bt.connect_device({"name": "stone"}) == "Stone 352 is already connected, sir" and pc.asked == []
    assert "isn't connected" in bt.connect_device({"name": "oneplus", "connect": False}) and pc.asked == []
    assert bt.connect_device({"name": "stone", "connect": False}) == "Stone 352 is disconnected, sir"
    pc.on = {NOISE: "Noise Buds Venus", ONEPLUS: "OnePlus Nord Buds 3"}
    assert bt.connect_device({"name": "my earbuds", "connect": False}).startswith("which one")


def test_an_unknown_device_lists_what_is_paired(pc):
    assert "Stone 352" in bt.connect_device({"name": "iphone"}) and pc.asked == []


# --------------------------------------------------------------------------- Wi-Fi
def test_fix_wifi_tries_saved_networks_when_windows_hides_the_ones_in_range(monkeypatch):
    """With Location off the scan is refused; that was told to the user as "none are in range"."""
    sent = []

    def netsh(*args):
        sent.append(args)
        if args == ("show", "profiles"):
            return "    All User Profile     : Home\n    All User Profile     : iPhone\n"
        return "needs location permission ... start ms-settings:privacy-location" if args[0] == "show" else ""
    monkeypatch.setattr(offline, "_netsh", netsh)
    monkeypatch.setattr(offline, "online", lambda: ("connect", "name=iPhone") in sent)
    monkeypatch.setattr(offline.time, "sleep", lambda s: None)
    monkeypatch.setattr(radio_control, "radio_status", lambda: "Wi-Fi is on")
    assert offline.fix_wifi() == (True, "Connected to iPhone, sir. We're back online.")


# --------------------------------------------------------------------------- OpenRouter
class Reply:
    def __init__(self, status, body):
        self.status_code, self.ok, self._body, self.text = status, status < 400, body, json.dumps(body)

    def json(self):
        return self._body


def test_only_free_models_and_no_provider_that_keeps_pictures(monkeypatch):
    sent = {}
    monkeypatch.setattr(openrouter.requests, "post", lambda url, **kw: sent.update(kw["json"]) or Reply(
        200, {"choices": [{"message": {"content": " A mouse. "}}]}))
    assert openrouter.describe_image(b"jpeg", "what is this", "k") == "A mouse."
    assert all(model.endswith(":free") for model in sent["models"]) and len(sent["models"]) <= 3
    assert sent["provider"] == {"data_collection": "deny"}


def test_openrouter_failures_say_why_and_never_show_the_key(monkeypatch):
    for reply, reason in ((Reply(401, {"error": {"message": "User not found."}}), "rejects the saved key"),
                          (Reply(404, {"error": {"message": "No endpoints found"}}), "No endpoints found"),
                          (Reply(200, {"error": {"message": "model overloaded"}}), "model overloaded"),
                          (Reply(200, {"choices": []}), "no answer")):
        monkeypatch.setattr(openrouter.requests, "post", lambda url, r=reply, **kw: r)
        with pytest.raises(RuntimeError, match=reason) as failed:
            openrouter.describe_image(b"jpeg", "q", "sk-or-secret")
        assert "sk-or-secret" not in str(failed.value)


def test_a_bad_key_is_reported_but_being_offline_is_not_a_bad_key(monkeypatch):
    monkeypatch.setattr(openrouter.requests, "get", lambda url, **kw: Reply(401, {}))
    assert "rejects this key" in openrouter.key_problem("k")
    monkeypatch.setattr(openrouter.requests, "get", lambda url, **kw: Reply(200, {}))
    assert openrouter.key_problem("k") == ""

    def down(url, **kw):
        raise openrouter.requests.ConnectionError()
    monkeypatch.setattr(openrouter.requests, "get", down)
    assert openrouter.key_problem("k") == ""


def test_openrouter_answers_only_when_gemini_cannot(monkeypatch):
    asked = []
    monkeypatch.setattr(openrouter, "describe_image", lambda jpeg, prompt, key: asked.append(key) or "A mouse.")

    def gemini(outcome):
        def generate_content(**kw):
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(text=outcome)
        return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    assert objects.describe(b"j", "", "g", gemini("A keyboard."), "or") == "A keyboard." and asked == []
    assert objects.describe(b"j", "", "g", gemini(RuntimeError("429 quota")), "or") == "A mouse."
    assert objects.describe(b"j", "", "", openrouter_key="or") == "A mouse." and asked == ["or", "or"]
    assert "429 quota" in objects.describe(b"j", "", "g", gemini(RuntimeError("429 quota")))


def test_dictation_stops_trying_a_rejected_openrouter_key(monkeypatch):
    tried = []

    def rejected(wav):
        tried.append(1)
        raise RuntimeError("OpenRouter said 401: User not found.")
    monkeypatch.setattr(dictation, "openrouter_transcriber", lambda key: rejected)
    monkeypatch.setattr(dictation, "gemini_transcriber", lambda key: lambda wav: "hello")
    transcribe = dictation.best_transcriber("g", "or")
    assert [transcribe(b"1"), transcribe(b"2")] == ["hello", "hello"] and len(tried) == 1
