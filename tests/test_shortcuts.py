import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import local_brain
import shortcuts
import tools


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """Shortcuts kept in a temp file, and tools that record what ran instead of touching the PC."""
    monkeypatch.setattr(shortcuts, "PATH", tmp_path / "shortcuts.json")
    ran = []

    def fake(name, result):
        monkeypatch.setitem(tools.TOOL_DISPATCH, name, lambda args, cfg=None: ran.append((name, args)) or result)
    fake("close_app", "closed Slack, sir")
    fake("open_target", "opened Notion, sir")
    fake("set_volume", "volume is at 30 percent, sir")
    return SimpleNamespace(ran=ran, fake=fake)


STEPS = json.dumps([{"tool": "close_app", "args": {"name": "Slack"}}, {"tool": "open_target", "args": {"name": "Notion"}}])


def test_a_taught_shortcut_replays_every_step_without_the_model(pc):
    assert "saved" in shortcuts.save_shortcut({"name": "Focus Mode!", "steps_json": STEPS})
    assert '"focus mode": close app (Slack), then open target (Notion)' in shortcuts.context()
    reply = shortcuts.run_shortcut({"name": "focus mode"})
    assert pc.ran == [("close_app", {"name": "Slack"}), ("open_target", {"name": "Notion"})]
    assert reply.endswith("All done.") and "closed Slack" in reply
    assert shortcuts.all_shortcuts()["focus mode"]["runs"] == 1


def test_replay_stops_at_the_first_failure_and_hands_back(pc):
    shortcuts.save_shortcut({"name": "focus mode", "steps_json": STEPS})
    pc.fake("close_app", "I couldn't find Slack, sir")
    reply = shortcuts.run_shortcut({"name": "focus mode"})
    assert pc.ran == [("close_app", {"name": "Slack"})]                  # Notion never opened
    assert "Step 1" in reply and "couldn't find Slack" in reply and "yourself" in reply


def test_steps_that_need_a_yes_are_never_saved_or_replayed(pc, monkeypatch):
    for tool in ("send_email", "shutdown_pc", "forget_fact", "run_shortcut", "not_a_tool"):
        bad = json.dumps([{"tool": tool, "args": {}}])
        assert shortcuts.save_shortcut({"name": "x", "steps_json": bad}).startswith(("not saved", "a shortcut")), tool
    assert shortcuts.all_shortcuts() == {}
    shortcuts.save_shortcut({"name": "night", "steps_json": STEPS})
    data = json.loads(shortcuts.PATH.read_text(encoding="utf-8"))   # a rule changed after it was saved
    data["shortcuts"]["night"]["steps"].append({"tool": "shutdown_pc", "args": {}})
    shortcuts.PATH.write_text(json.dumps(data), encoding="utf-8")
    shutdown = MagicMock()
    monkeypatch.setitem(tools.TOOL_DISPATCH, "shutdown_pc", shutdown)
    assert "Stopped before step 3" in shortcuts.run_shortcut({"name": "night"})
    shutdown.assert_not_called()


def test_the_same_request_done_the_same_way_twice_becomes_a_shortcut(pc):
    calls = [("close_app", {"name": "Slack"}, "closed Slack, sir"), ("open_target", {"name": "Notion"}, "opened Notion")]
    assert shortcuts.observe("Hey Tron, close Slack and open Notion please", calls) == ""
    assert shortcuts.all_shortcuts() == {}                                 # once is not a habit
    assert shortcuts.observe("close slack and open notion", calls) == "close slack and open notion"
    assert "close slack and open notion" in shortcuts.context()


def test_only_clean_replayable_multi_step_turns_are_learned(pc):
    ok = ("close_app", {"name": "Slack"}, "closed")
    for calls in ([ok],                                                    # one step: nothing to save
                  [ok, ("open_target", {"name": "Notion"}, "I couldn't open Notion")],   # a step failed
                  [ok, ("open_target", {"name": "Notion"}, None)],         # a step crashed
                  [ok, ("send_email", {"to": "a@b.c"}, "sent")],           # needs a yes
                  [("current_time", {}, "it's 9"), ("battery_status", {}, "80%")]):   # only questions
        shortcuts.observe("do the thing", calls)
        shortcuts.observe("do the thing", calls)
    assert shortcuts.all_shortcuts() == {}


def test_the_fast_path_takes_only_whole_simple_commands():
    assert shortcuts.fast_command("open spotify") == ("open_target", {"name": "spotify"})
    assert shortcuts.fast_command("volume to 30") == ("set_volume", {"level": 30})
    assert shortcuts.fast_command("what time is it")[0] == "current_time"
    for sentence in ("open LinkedIn and search for founder's office jobs", "open youtube with lo-fi music",
                     "shut down the computer", "summarise this episode", "close the window on the left side now"):
        assert shortcuts.fast_command(sentence) is None, sentence


def test_the_local_brain_answers_a_simple_command_without_its_model(pc, monkeypatch):
    heard = iter(["volume to 30"])
    spoken = []
    model = MagicMock()
    session = local_brain.LocalSession(SimpleNamespace(mic_device=None), hear=lambda: next(heard, None),
                                       speak=spoken.append, local_brain=model)
    monkeypatch.setattr("winsound.PlaySound", lambda *a: None)
    session.run()
    model.reply.assert_not_called()
    assert pc.ran == [("set_volume", {"level": 30})] and spoken == ["volume is at 30 percent, sir"]
