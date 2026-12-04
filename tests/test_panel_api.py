import json
import urllib.request
from types import SimpleNamespace

import config
import panel_api


def call(server, name, *args, token=None):
    req = urllib.request.Request(server.url.split("?")[0] + "api/" + name, data=json.dumps(args).encode(),
                                 headers={"X-Tron-Token": token or server.token}, method="POST")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=10).read())
    except urllib.error.HTTPError as exc:
        return exc.code


def test_the_page_and_api_need_the_launch_token(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    server = panel_api.Server(panel_api.Api())
    page = urllib.request.urlopen(server.url, timeout=10).read().decode()
    assert "window.TRON_TOKEN" in page and "Find anything" in page
    assert call(server, "status", token="wrong") == 403          # a web page can't drive TRON through localhost
    assert call(server, "_act_restart") == 403                   # private methods aren't reachable
    try:
        urllib.request.urlopen(server.url.split("?")[0], timeout=10)
        assert False, "the page must not be served without the token"
    except urllib.error.HTTPError as exc:
        assert exc.code == 404


def test_settings_save_only_what_changed_and_never_send_keys(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"gemini_api_key": "secret", "voice_name": "Puck", "brain": "gemini"}), encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setattr(panel_api.Api, "_ollama_models", staticmethod(lambda: []))
    server = panel_api.Server(panel_api.Api())
    shown = call(server, "settings")
    assert "secret" not in json.dumps(shown) and shown["values"]["gemini_api_key_set"] is True
    result = call(server, "save_settings", {"voice_name": "Puck", "camera_enabled": True, "gemini_api_key": ""})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert result["ok"] and saved["camera_enabled"] is True
    assert saved["gemini_api_key"] == "secret"                   # an empty key box keeps the saved key
    assert "active_assistant" not in saved


def test_every_page_loads_on_an_empty_install(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(panel_api.Api, "_ollama_models", staticmethod(lambda: []))
    server = panel_api.Server(panel_api.Api())
    for name in ("status", "overview", "conversations", "memory", "people", "words", "settings"):
        assert not isinstance(call(server, name), int), name
    assert call(server, "conversation", "0") == []
    assert call(server, "status")["state"] == "OFF"


def test_restart_switch_and_talk_reach_tron(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    asked = []
    machine = SimpleNamespace(state=SimpleNamespace(name="IDLE"), dictation=None, hotkey=lambda: asked.append("talk"))
    api = panel_api.Api(machine, on_restart=lambda: asked.append("restart"))
    assert api.action("talk")["ok"] and api.action("restart")["ok"]
    import time
    time.sleep(0.8)
    assert sorted(asked) == ["restart", "talk"]
    assert api.switch_assistant("friday")["ok"] and api.status()["who"] == "friday"
    assert api.action("no_such_thing")["ok"] is False


LOG = """
===== 2026-11-11 03:25:00 =====
YOU:  motherchod
DID:  not_for_me() -> ok, silent

===== 2026-11-11 03:30:00 =====
YOU:  It run.
TRON: Running, sir.
DID:  open_target(name="x") -> opened
"""


def test_delete_a_whole_conversation_or_one_line(tmp_path, monkeypatch):
    import convo_log
    log = tmp_path / "conversation_log.txt"
    log.write_text(LOG, encoding="utf-8")
    monkeypatch.setattr(convo_log, "path", lambda: log)
    api = panel_api.Api()
    assert [c["id"] for c in api.conversations()] == ["2026-11-11 03:30:00", "2026-11-11 03:25:00"]

    assert api.delete_line("2026-11-11 03:30:00", 1)["ok"]                 # "TRON: Running, sir."
    assert api.conversation("2026-11-11 03:30:00") == [["you", "It run."], ["did", 'open_target(name="x") -> opened']]

    assert api.delete_conversation("2026-11-11 03:25:00")["ok"]
    assert "motherchod" not in log.read_text(encoding="utf-8")
    assert [c["id"] for c in api.conversations()] == ["2026-11-11 03:30:00"]   # the other one is untouched

    assert api.delete_conversation("2026-11-11 03:25:00")["ok"] is False      # already gone: said, not faked
    assert api.delete_line("2026-11-11 03:30:00", 9)["ok"] is False

    convo_log.write([("user", "next one")])                                   # TRON keeps logging afterwards
    assert "next one" in log.read_text(encoding="utf-8")


def test_intelligence_reports_each_brain_without_sending_keys(tmp_path, monkeypatch):
    import latency
    import local_brain
    import openrouter
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"gemini_api_key": "g-secret", "openrouter_api_key": "or-secret", "brain": "gemini"}),
                    encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setattr(local_brain, "server_up", lambda timeout=2.0: False)
    monkeypatch.setattr(panel_api.Api, "_ollama_models", staticmethod(lambda: []))
    monkeypatch.setattr(openrouter, "key_problem", lambda key: "rejected")
    monkeypatch.setattr(latency, "PATH", tmp_path / "latency.jsonl")
    (tmp_path / "latency.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {"at": "2026-12-05T10:00:00", "kind": "response", "brain": "gemini", "us": 1_900_000},
        {"at": "2026-12-05T10:00:01", "kind": "response", "brain": "gemini", "us": 80_000})), encoding="utf-8")
    shown = panel_api.Api().intelligence()
    assert shown["openrouter"] == "rejected" and shown["gemini_key"] and shown["ollama"] is False
    assert shown["reply"]["gemini"] == 1.9                      # the bogus 0.08 s reading is left out
    assert "secret" not in json.dumps(shown)


def test_usage_counts_requests_actions_and_reply_times(tmp_path, monkeypatch):
    import datetime
    import convo_log
    import latency
    import memory
    today = datetime.datetime.now()
    stamp = today.strftime("%Y-%m-%d %H:%M:%S")
    log = tmp_path / "log.txt"
    log.write_text(f"\n===== {stamp} =====\nYOU:  open spotify\nDID:  open_target() -> opened\nYOU:  pause\n", encoding="utf-8")
    monkeypatch.setattr(convo_log, "path", lambda: log)
    acts = tmp_path / "activity.jsonl"
    utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    acts.write_text("\n".join(json.dumps({"tool": t, "result": r, "at": utc}) for t, r in (
        ("open_target", "opened Spotify, sir"), ("open_target", "I couldn't find Valorant"), ("set_volume", "done"))),
        encoding="utf-8")
    monkeypatch.setattr(memory, "_LOG_PATH", acts)
    monkeypatch.setattr(latency, "PATH", tmp_path / "latency.jsonl")
    (tmp_path / "latency.jsonl").write_text(json.dumps(
        {"at": today.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "response", "brain": "gemini", "us": 2_000_000}), encoding="utf-8")
    u = panel_api.Api().usage()
    day = u["totals"][0]
    assert (day["label"], day["conversations"], day["requests"], day["actions"], day["worked"], day["reply"]) == \
        ("today", 1, 2, 3, 67, 2.0)
    assert u["top"][0] == ["open_target", 2, 1] and u["days"][-1]["requests"] == 2 and len(u["days"]) == 7


def test_a_listing_that_mentions_error_is_not_a_failed_action():
    assert not panel_api._failed("screen_elements", 'Window "Claude":\n25. Button "Tron project error analysis"')
    assert not panel_api._failed("open_target", 'opened "Notepad"\n(the last one couldn\'t start)')
    assert panel_api._failed("open_target", 'could not find anything called "Zee5", sir')
