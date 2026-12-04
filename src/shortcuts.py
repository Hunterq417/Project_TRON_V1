# shortcuts.py
"""Learned shortcuts: a name for a fixed list of tool calls, replayed by code with no model in between.

From Atticus (SaarthurR/atticus-mac, MIT): "ask once and it works out the steps; ask again and it runs in a
blink". A request that needed several model round trips becomes one call to run_shortcut, then every step runs
straight from the list, and the first failure stops it and is reported so the model can take over.

They come about two ways:
* taught: "when I say focus mode, close Slack and open my to-do list", or "save that as focus mode";
* noticed: the same multi-step request, done the same way, twice. That one is saved under the request's words.

Never in a shortcut: a step that needs the user's spoken yes (sending, shutting down, deleting). Replay can't
ask, so those are refused when saving and again when running, in case the rules changed in between.
"""
import json
import re
import threading
import time

import config

PATH = config.app_dir() / "memory" / "shortcuts.json"
_lock = threading.Lock()
SEEN_TO_LEARN = 2   # the same request done the same way this many times becomes a shortcut
# A result that says it didn't work: the replay stops there.
FAILED = re.compile(r"\b(fail\w*|couldn'?t|could not|can'?t|cannot|isn'?t (open|running|connected)|not found|"
                    r"no tool|error|refused|not done)\b", re.I)
_FILLER = re.compile(r"\b(hey|tron|friday|jarvis|please|can you|could you|would you|for me|now|just|okay|ok)\b", re.I)


def _normal(text: str) -> str:
    return " ".join(_FILLER.sub(" ", re.sub(r"[^\w\s]", " ", text.lower())).split())


def _load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PATH)


def _unsafe(tool: str) -> str:
    """Why this tool can't be in a shortcut, or ""."""
    import tool_registry
    import tools
    if tool not in tools.TOOL_DISPATCH:
        return f"there's no tool called {tool}"
    meta = tool_registry.TOOLS.get(tool)
    if meta is None or meta.requires_confirmation or meta.category in ("DELETE", "SEND"):
        return f"{tool} needs the user's yes each time, so it can't be replayed"
    if tool in ("run_shortcut", "save_shortcut", "forget_shortcut"):
        return "a shortcut can't contain another shortcut"
    return ""


def all_shortcuts() -> dict:
    return _load().get("shortcuts", {})


def context() -> str:
    """A block for the system prompt: what the user can say, and to call run_shortcut for it."""
    saved = all_shortcuts()
    if not saved:
        return ""
    lines = [f'- "{name}": ' + ", then ".join(_step_words(s) for s in item["steps"]) for name, item in saved.items()]
    return ("Learned shortcuts. When the user asks for one of these, by name or the same request, call run_shortcut "
            "with its name instead of doing the steps yourself:\n" + "\n".join(lines[:40]))


def _step_words(step: dict) -> str:
    args = ", ".join(f"{v}" for v in step.get("args", {}).values() if v not in ("", None))
    return f"{step['tool'].replace('_', ' ')}" + (f" ({args})" if args else "")


def save_shortcut(args, cfg=None) -> str:
    """Tool: save a named list of steps. steps_json: [{"tool": "...", "args": {...}}, ...]."""
    name = _normal(str((args or {}).get("name", "")))
    try:
        steps = json.loads(str((args or {}).get("steps_json") or "[]"))
        steps = [{"tool": str(s["tool"]), "args": dict(s.get("args") or {})} for s in steps]
    except (ValueError, TypeError, KeyError, AttributeError):
        return 'steps_json must be a JSON list like [{"tool": "close_app", "args": {"name": "Slack"}}]'
    if not name or not steps:
        return "a shortcut needs a name and at least one step"
    for step in steps:
        problem = _unsafe(step["tool"])
        if problem:
            return f"not saved: {problem}"
    with _lock:
        data = _load()
        data.setdefault("shortcuts", {})[name] = {"steps": steps, "taught": True, "made": time.strftime("%Y-%m-%d")}
        _save(data)
    return f'saved. Saying "{name}" will now do: ' + ", then ".join(_step_words(s) for s in steps)


def run_shortcut(args, cfg=None) -> str:
    """Tool: replay a saved shortcut step by step, stopping at the first failure."""
    import tools
    name = _normal(str((args or {}).get("name", "")))
    item = all_shortcuts().get(name)
    if item is None:
        known = ", ".join(all_shortcuts()) or "none yet"
        return f'there\'s no shortcut called "{name}". Saved ones: {known}'
    done = []
    for i, step in enumerate(item["steps"], 1):
        problem = _unsafe(step["tool"])
        if problem:
            return _report(done, f"stopped before step {i}: {problem}. Do the rest yourself if they still want it")
        try:
            result = str(tools.TOOL_DISPATCH[step["tool"]](step["args"], cfg))
        except Exception as exc:
            result = f"failed: {type(exc).__name__}: {exc}"
        if FAILED.search(result):
            return _report(done, f"step {i} ({_step_words(step)}) didn't work: {result}. Sort that out yourself, "
                                 "then do any remaining steps")
        done.append(f"{_step_words(step)}: {result}")
    with _lock:
        data = _load()
        if name in data.get("shortcuts", {}):
            data["shortcuts"][name]["runs"] = data["shortcuts"][name].get("runs", 0) + 1
            _save(data)
    return _report(done, "all done")


def _report(done: list, ending: str) -> str:
    # ending[:1].upper(), not capitalize(): that lowercases the rest, turning "Slack" into "slack"
    return ("Did: " + "; ".join(done) + ". " if done else "") + ending[:1].upper() + ending[1:] + "."


def forget_shortcut(args, cfg=None) -> str:
    name = _normal(str((args or {}).get("name", "")))
    with _lock:
        data = _load()
        if data.get("shortcuts", {}).pop(name, None) is None:
            return f'there\'s no shortcut called "{name}"'
        _save(data)
    return f'forgot the "{name}" shortcut'


def observe(request: str, calls: list) -> str:
    """After a turn: the request and its [(tool, args, result)]. Twice the same multi-step way: saved as a shortcut.
    Returns the new shortcut's name, or "". Only turns where every step worked and every step is replayable."""
    key = _normal(request)
    steps = [{"tool": tool, "args": dict(args or {})} for tool, args, _result in calls]
    if (not key or len(key.split()) > 14 or len(steps) < 2 or any(r is None or FAILED.search(str(r)) for *_x, r in calls)
            or any(_unsafe(s["tool"]) for s in steps)):
        return ""
    import tool_registry
    if not any(getattr(tool_registry.TOOLS.get(s["tool"]), "side_effect", False) for s in steps):
        return ""   # only questions were answered: nothing worth replaying
    with _lock:
        data = _load()
        if key in data.get("shortcuts", {}):
            return ""
        seen = data.setdefault("seen", {})
        entry = seen.get(key)
        if entry and entry["steps"] == steps:
            entry["count"] += 1
        else:
            seen[key] = entry = {"steps": steps, "count": 1}
        if entry["count"] < SEEN_TO_LEARN:
            if len(seen) > 200:   # keep the candidates small: drop the oldest
                seen.pop(next(iter(seen)))
            _save(data)
            return ""
        del seen[key]
        data.setdefault("shortcuts", {})[key] = {"steps": steps, "taught": False, "made": time.strftime("%Y-%m-%d")}
        _save(data)
    return key


DECLARATIONS = [
    {"name": "run_shortcut",
     "description": "Run one of the user's learned shortcuts (listed in your instructions) in one go. Use it whenever "
                    "they ask for one, instead of doing its steps yourself.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "save_shortcut",
     "description": "Save a shortcut when the user says 'when I say X, do A and B', 'remember how to X', or 'save "
                    "that as X' (then use the tool calls you just made). Steps are replayed exactly, so use the "
                    "same tools and arguments you would call yourself.",
     "parameters": {"type": "object", "properties": {
         "name": {"type": "string", "description": "the words they'll say"},
         "steps_json": {"type": "string",
                        "description": 'JSON list, e.g. [{"tool": "close_app", "args": {"name": "Slack"}}, '
                                       '{"tool": "open_target", "args": {"name": "Notion"}}]'}},
         "required": ["name", "steps_json"]}},
    {"name": "forget_shortcut", "description": "Delete a learned shortcut by name, when the user asks.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
]


# --------------------------------------------------------------------------- the local brain's fast path
FAST_TOOLS = {"open_target", "close_app", "set_volume", "change_volume", "set_mute", "current_time", "set_timer",
              "media_next", "media_previous", "media_play_pause", "battery_status", "radio_status", "lock_pc"}
_COMPOUND = re.compile(r"\b(and|then|after|search|with|for|in|on|to the|about|if|when|but)\b", re.I)


def fast_command(said: str):
    """(tool, args) for a sentence that is ONLY a simple command ("open spotify", "volume 30"), else None.
    Stricter than offline.understand on purpose: there it's the last resort, here it would skip the model, so
    "open LinkedIn and search jobs" must never become "open an app called 'LinkedIn and search jobs'"."""
    import offline
    found = offline.understand(said)
    if not found or found[0] not in FAST_TOOLS:
        return None
    tool, args = found
    if tool in ("open_target", "close_app"):
        name = str(args.get("name", ""))
        if len(name.split()) > 3 or _COMPOUND.search(name):
            return None
    return tool, args
