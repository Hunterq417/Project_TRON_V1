from types import SimpleNamespace

import computer
import desktop_control


class FakeElement:
    def __init__(self, name):
        self.CurrentName = name


def test_a_number_whose_control_changed_is_never_clicked(monkeypatch):
    """LinkedIn redrew: #20 had been "Clear Selection", was blank by the second click, and the click landed
    elsewhere. Now that's refused and a fresh list is required."""
    element = FakeElement("Clear Selection")
    computer._elements.clear(); computer._listed_names.clear()
    computer._elements[20], computer._listed_names[20] = element, "Clear Selection"
    element.CurrentName = ""                                   # the page re-rendered
    clicked = []
    monkeypatch.setattr(computer, "_real_click", lambda el, double=False: clicked.append(el))
    monkeypatch.setattr(computer, "_rescan", lambda: None)     # the fresh list no longer has it
    reply = computer.click_element({"number": 20})
    assert "screen changed" in reply and clicked == [] and 20 not in computer._elements


def _fresh_list(monkeypatch, names):
    def rescan():
        computer._elements.clear(); computer._listed_names.clear()
        for i, name in enumerate(names, 1):
            computer._elements[i], computer._listed_names[i] = FakeElement(name), name
    monkeypatch.setattr(computer, "_rescan", rescan)


def test_a_stale_number_is_clicked_by_its_name_on_a_fresh_list(monkeypatch):
    """The log: "click_element(number=22) -> that number isn't on the list any more" while the user said
    "just click on the next button". Now the old list's name is looked up on a fresh list."""
    computer._elements.clear(); computer._listed_names.clear()
    computer._listed_names[22] = "Next"                        # listed earlier; a click since emptied _elements
    _fresh_list(monkeypatch, ["Back", "Email", "Next"])
    clicked = []
    monkeypatch.setattr(computer, "_real_click", lambda el, double=False: clicked.append(el.CurrentName))
    assert computer.click_element({"number": 22}).startswith('clicked "Next"') and clicked == ["Next"]
    _fresh_list(monkeypatch, ["Next", "Next page"])            # two exact-ish matches: one exact wins
    assert computer.click_element({"name": "next"}).startswith('clicked "Next"')
    _fresh_list(monkeypatch, ["Next step", "Next page"])       # truly ambiguous: never guess
    assert "don't see" in computer.click_element({"name": "next"}) and clicked == ["Next", "Next"]


def test_a_by_name_delete_still_needs_a_spoken_yes():
    import brain
    guard = brain.Guard()
    guard.user_said("go to the next page")
    assert 'click "Delete"' in guard.check("click_element", {"name": "Delete"})


def test_what_am_i_watching_reads_other_browsers_when_the_tron_browser_is_closed(monkeypatch):
    import browser_intel
    monkeypatch.setattr(desktop_control, "_open_windows", lambda: [
        (1, "Watch Demon Slayer · Miruro - Brave", "brave.exe"), (2, "Inbox - Mail", "olk.exe")])
    said = browser_intel.watching_elsewhere()
    assert '"Watch Demon Slayer · Miruro" in Brave' in said and "Mail" not in said


def test_nothing_is_typed_when_no_text_box_has_focus(monkeypatch):
    typed = []
    monkeypatch.setattr("keyboard.write", lambda text, delay=0: typed.append(text))
    monkeypatch.setattr("keyboard.send", lambda key: typed.append(key))
    monkeypatch.setattr(computer, "_typing_target_ok", lambda: False)
    assert "didn't type" in computer.type_text({"text": "founder's office #hiring", "enter": True})
    assert typed == []                                         # and no stray Enter
    monkeypatch.setattr(computer, "_typing_target_ok", lambda: True)
    assert computer.type_text({"text": "hi", "enter": True}).startswith('typed "hi"') and typed == ["hi", "enter"]


def test_focus_app_finds_a_browser_tab_when_no_window_matches(monkeypatch):
    monkeypatch.setattr(desktop_control, "_app_hits", lambda q: [])
    monkeypatch.setattr(computer, "switch_to_tab", lambda q: 'switched to the "Jobs | LinkedIn" tab' if "linkedin" in q.lower() else "")
    assert "LinkedIn" in desktop_control.focus_app({"name": "LinkedIn"})
    assert "not open" in desktop_control.focus_app({"name": "Notion"})


def test_places_tell_two_same_named_controls_apart():
    from ctypes import wintypes
    frame = wintypes.RECT(0, 0, 1000, 1000)
    at = lambda l, t, r, b: SimpleNamespace(CurrentBoundingRectangle=wintypes.RECT(l, t, r, b))
    assert computer._place(at(480, 10, 520, 40), frame) == "top"            # LinkedIn's top-bar "Jobs"
    assert computer._place(at(100, 300, 160, 330), frame) == "middle left"  # the green "Jobs" filter
    assert computer._place(at(900, 950, 990, 990), frame) == "bottom right"


def test_web_only_services_open_as_websites(monkeypatch):
    import app_index
    import tools
    monkeypatch.setattr(app_index, "resolve_start_app", lambda name: None)
    monkeypatch.setattr(app_index, "resolve", lambda name, index: None)
    monkeypatch.setattr(app_index, "try_direct_launch", lambda name: False)
    monkeypatch.setattr(tools, "_get_app_index", lambda: {})
    opened = []
    monkeypatch.setattr(desktop_control, "open_website", lambda args, cfg=None: opened.append(args["url"]) or "opened")
    tools._open_target({"name": "Zee5"}, {})
    tools._open_target({"name": "zee five"}, {})
    tools._open_target({"name": "Prime Video"}, {})
    assert opened == ["www.zee5.com", "www.zee5.com", "www.primevideo.com"]
    assert tools.web_service("hotstar.com") == "www.hotstar.com" and tools.web_service("Notepad") == ""
