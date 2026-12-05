import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "training"))
import export_dataset as ex   # noqa: E402

LOG = """
===== 2026-12-05 03:10:00 =====
YOU:  open spotify and play karan aujla
DID:  open_target(name="Spotify") -> opened "Spotify"
DID:  play_music(query="Karan Aujla, Softly", service="spotify") -> playing "Softly" by Karan Aujla
TRON: Playing Karan Aujla, sir.
YOU:  mail rahul@example.com at +91 98765 43210
TRON: Done.
YOU:  close the omen hub
DID:  close_app(name="Omen") -> closed "OMEN Gaming Hub", sir
TRON: Closed it.
YOU:  You're wrong. I meant the mini tray.
"""


def test_tool_lines_parse_with_commas_and_quotes_in_values():
    assert ex.parse_call('play_music(query="Karan Aujla, Softly", n=2) -> playing "x", sir') == \
        ("play_music", {"query": "Karan Aujla, Softly", "n": 2}, 'playing "x", sir')
    assert ex.parse_call("look_at_screen() -> here's what I see") == ("look_at_screen", {}, "here's what I see")


def test_examples_keep_good_turns_mask_contacts_and_drop_corrected_ones():
    decls = {n: {"name": n, "description": n} for n in ("open_target", "play_music", "close_app", "set_volume")}
    rows = [r for group in ex.examples(ex.sessions(LOG), decls, 1, random.Random(1)) for r in group]
    users = [[m["content"] for m in json.loads(r["messages_json"]) if m["role"] == "user"][-1] for r in rows]
    assert users == ["open spotify and play karan aujla", "mail <email> at <phone>"]   # "close the omen hub" was corrected
    first = json.loads(rows[0]["messages_json"])
    calls = [m["tool_calls"][0]["function"]["name"] for m in first if m.get("tool_calls")]
    assert calls == ["open_target", "play_music"] and first[-1]["content"] == "Playing Karan Aujla, sir."
    assert {"open_target", "play_music"} <= {t["function"]["name"] for t in json.loads(rows[0]["tools_json"])}
