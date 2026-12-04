# screen_vision.py
"""Find things on the screen by LOOKING, then click them or point at them (an idea from Clicky).

screen_elements reads Windows' accessibility list: exact when a control is listed, blind when an app lists
nothing (games, some web pages, TRON's own window) or when the user points by look ("the green icon"). Here a
screenshot goes to Gemini, which answers where the thing is (Gemini's 0-1000 grid, so the picture's size
doesn't matter), and TRON clicks there - or, in teach mode, shows a pulsing marker and says where to click.
"""
import ctypes
import json
import re
import subprocess
import sys
import time
from ctypes import wintypes

MODEL = "gemini-flash-latest"
LITE = "gemini-flash-lite-latest"
PROMPT = """This is a screenshot of a Windows PC. Find: {target}

Reply with JSON only: {{"found": true, "point": [y, x], "label": "the control's visible text or a 2-4 word
description"}} where y and x are the centre of that control on a 0-1000 grid (0,0 = top left). If it isn't
visible, or two different controls fit equally well, reply {{"found": false, "why": "short reason"}}."""

user32 = ctypes.windll.user32
_teach = [False]   # teach mode: point and explain instead of clicking
ui_call = None     # main.py sets this to the orb's run_on_ui; without it (tests, dev) a child process draws


def teaching() -> bool:
    return _teach[0]


def _screenshot():
    from PIL import ImageGrab
    import io
    image = ImageGrab.grab()          # primary screen, in real pixels (TRON is DPI aware)
    width, height = image.width, image.height
    # A 2560x1600 screenshot took a minute to upload on a slow line. The answer is on a 0-1000 grid, so a
    # smaller picture costs no precision in the mapping, only in how small a target the model can see.
    image.thumbnail((1440, 1440))
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="JPEG", quality=80)
    return buf.getvalue(), width, height


def parse(text: str, width: int, height: int):
    """((x, y), label) in screen pixels from the model's JSON, or (None, why it wasn't found)."""
    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except ValueError:
        data = {}
    point = data.get("point")
    if not data.get("found") or not isinstance(point, list) or len(point) != 2:
        return None, str(data.get("why") or "I couldn't see it on the screen")
    try:
        y, x = (min(max(float(v), 0.0), 1000.0) for v in point)
    except (TypeError, ValueError):
        return None, "I couldn't see it on the screen"
    return (round(x / 1000 * (width - 1)), round(y / 1000 * (height - 1))), str(data.get("label") or "it")[:60]


def locate(target: str, key: str, client=None):
    """((x, y), label) or (None, why)."""
    jpeg, width, height = _screenshot()
    from google import genai
    from google.genai import types
    # A click can't wait minutes: give up after 25 s rather than hang the conversation.
    client = client or genai.Client(api_key=key, http_options=types.HttpOptions(timeout=25_000))
    contents = [types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"), PROMPT.format(target=target)]
    config = types.GenerateContentConfig(response_mime_type="application/json", temperature=0)
    failure = None
    # Lite first: on this line it found the window's X in 3.7 s; full Flash took over 3 minutes for the same.
    for model in (LITE, MODEL):
        try:
            return parse(client.models.generate_content(model=model, contents=contents, config=config).text,
                         width, height)
        except Exception as exc:
            failure = exc
            if not any(code in str(exc) for code in ("429", "503", "UNAVAILABLE", "imeout", "DEADLINE")):
                break
    return None, f"the vision lookup failed ({type(failure).__name__}: {str(failure)[:100]})"


def _key(cfg) -> str:
    key = str(getattr(cfg, "gemini_api_key", "") or "")
    return "" if "YOUR_" in key else key


def _ready(args, cfg):
    """(target, key) or (None, the reason it can't look)."""
    target = str((args or {}).get("target", "")).strip()
    if not target:
        return None, "what should I look for, sir?"
    if not getattr(cfg, "screen_enabled", False):
        return None, "screen access is switched off in Settings, sir"
    key = _key(cfg)
    if not key:
        return None, "finding things by sight needs the Gemini key (Settings > Keys), sir"
    return target, key


def click(x: int, y: int) -> None:
    back = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(back))
    user32.SetCursorPos(x, y)
    time.sleep(0.2)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.04)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.15)
    user32.SetCursorPos(back.x, back.y)


def pointer_command(x: int, y: int, label: str) -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--pointer", str(x), str(y), label]
    from pathlib import Path
    return [sys.executable, str(Path(__file__).parent / "main.py"), "--pointer", str(x), str(y), label]


def point(x: int, y: int, label: str) -> None:
    """A pulsing ring at (x, y) for a few seconds. Drawn by TRON's own GUI loop when it runs: the packed exe
    takes 10-15 s to start a second copy of itself, far too late for "click here"."""
    if ui_call is not None:
        ui_call(lambda root: _draw_pointer(root, x, y, label))
        return
    subprocess.Popen(pointer_command(x, y, label), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _where(x: int, y: int) -> str:
    width, height = user32.GetSystemMetrics(0) or 1, user32.GetSystemMetrics(1) or 1
    row = "top" if y < height * 0.25 else "bottom" if y > height * 0.75 else "middle"
    col = "left" if x < width * 0.33 else "right" if x > width * 0.67 else "centre"
    return f"{row} {col}" if row != "middle" or col != "centre" else "middle"


def click_on_screen(args, cfg=None) -> str:
    """Tool: find something by how it looks and click it (in teach mode: point at it instead)."""
    target, key = _ready(args, cfg)
    if target is None:
        return key
    spot, label = locate(target, key)
    if spot is None:
        return f"{label}, sir. Describe it another way, or call screen_elements"
    if teaching() or (args or {}).get("point_only"):
        point(*spot, label)
        return (f'pointing at "{label}" ({_where(*spot)} of the screen) - teach mode, so I did not click. '
                "Tell the user where it is and what it does; they click it themselves")
    import brain
    if brain._RISKY_CLICK.search(label) and not brain._RISKY_CLICK.search(target):
        # The guard judged the request ("the blue button"); what was found turned out to be Delete or Send.
        return (f'that looks like "{label}", which can\'t be undone, so I did not click it. Ask the user; if '
                f'they say yes, call click_on_screen again with target "{label}"')
    click(*spot)
    return f'clicked "{label}" ({_where(*spot)} of the screen). Call look_at_screen if you need to check it worked'


def point_at(args, cfg=None) -> str:
    """Tool: show the user where something is, without clicking."""
    return click_on_screen({**(args or {}), "point_only": True}, cfg)


def teach_mode(args, cfg=None) -> str:
    _teach[0] = bool((args or {}).get("on", True))
    if _teach[0]:
        return ("teach mode is on: from now on I point at what to click and explain, instead of clicking it "
                "myself, until the user says to stop teaching")
    return "teach mode is off: I'll click things myself again"


def show_pointer(x: int, y: int, label: str, seconds: float = 6.0) -> None:
    """`TRON.exe --pointer x y label`: the marker in a process of its own (dev runs and tests)."""
    import tkinter as tk
    user32.SetProcessDPIAware()
    master = tk.Tk()
    master.withdraw()
    _draw_pointer(master, x, y, label, seconds, on_done=master.destroy)
    master.mainloop()


def _draw_pointer(master, x: int, y: int, label: str, seconds: float = 6.0, on_done=None) -> None:
    """A click-through ring and caption that pulse at (x, y) on a Toplevel of `master`, then go."""
    import tkinter as tk
    size, key = 140, "#010203"
    root = tk.Toplevel(master)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=key)
    root.attributes("-transparentcolor", key)
    width = max(size, 12 * len(label) + 40)
    root.geometry(f"{width}x{size + 34}+{x - width // 2}+{y - size // 2}")
    canvas = tk.Canvas(root, width=width, height=size + 34, bg=key, highlightthickness=0)
    canvas.pack()
    root.update_idletasks()
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    style = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20)   # layered + transparent: clicks pass through it
    cx, cy, start = width // 2, size // 2, time.monotonic()

    def frame():
        t = time.monotonic() - start
        if t > seconds:
            root.destroy()
            if on_done:
                on_done()
            return
        canvas.delete("all")
        r = 18 + 26 * ((t * 1.2) % 1.0)
        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#0A84FF", width=4)
        canvas.create_oval(cx - 9, cy - 9, cx + 9, cy + 9, fill="#0A84FF", outline="white", width=2)
        canvas.create_text(cx, size + 16, text=label, fill="white", font=("Segoe UI", 11, "bold"))
        root.after(33, frame)

    frame()


DECLARATIONS = [
    {"name": "click_on_screen",
     "description": ("Find something on screen by how it looks or what it says, and click it. Use when "
                     "screen_elements doesn't list it, the user points by colour, icon or place ('the green "
                     "icon', 'the gear at the top right'), or two listed items could be the one meant."),
     "parameters": {"type": "object", "properties": {
         "target": {"type": "string", "description": "What to click, as the user described it plus anything "
                                                     "you know, e.g. 'the green Jobs filter under the search box'"}},
         "required": ["target"]}},
    {"name": "point_at",
     "description": ("Show the user where something is on screen with a marker, without clicking: 'where is', "
                     "'show me', 'how do I', 'teach me'. Then explain what to click."),
     "parameters": {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}},
    {"name": "teach_mode",
     "description": ("Turn teach mode on or off. While on, every click (click_element, click_on_screen) points "
                     "at the spot and explains instead of clicking, so the user learns to do it. "
                     "'teach me how', 'let me do it' -> on; 'stop teaching', 'just do it' -> off."),
     "parameters": {"type": "object", "properties": {"on": {"type": "boolean"}}, "required": ["on"]}},
]
DISPATCH = {"click_on_screen": click_on_screen, "point_at": point_at, "teach_mode": teach_mode}
