from types import SimpleNamespace

import brain
import computer
import screen_vision
import tools

CFG = SimpleNamespace(screen_enabled=True, gemini_api_key="k")


def test_the_models_grid_point_becomes_screen_pixels():
    assert screen_vision.parse('{"found": true, "point": [500, 250], "label": "Jobs"}', 1921, 1081) == ((480, 540), "Jobs")
    assert screen_vision.parse('```json\n{"found": true, "point": [1200, -5], "label": "x"}\n```', 1001, 1001)[0] == (0, 1000)
    assert screen_vision.parse('{"found": false, "why": "two blue buttons"}', 100, 100) == (None, "two blue buttons")
    assert screen_vision.parse("not json", 100, 100)[0] is None


def test_click_on_screen_clicks_points_or_refuses(monkeypatch):
    clicked, pointed = [], []
    monkeypatch.setattr(screen_vision, "click", lambda x, y: clicked.append((x, y)))
    monkeypatch.setattr(screen_vision, "point", lambda x, y, label: pointed.append(label))
    monkeypatch.setattr(screen_vision, "locate", lambda target, key: ((10, 20), "Jobs"))
    assert screen_vision.click_on_screen({"target": "the green jobs filter"}, CFG).startswith('clicked "Jobs"')
    assert screen_vision.point_at({"target": "jobs"}, CFG).startswith('pointing at "Jobs"') and pointed == ["Jobs"]
    # what it found turned out to be Delete: never clicked without a yes
    monkeypatch.setattr(screen_vision, "locate", lambda target, key: ((1, 1), "Delete draft"))
    assert "did not click" in screen_vision.click_on_screen({"target": "the red button"}, CFG)
    assert clicked == [(10, 20)]
    assert "switched off" in screen_vision.click_on_screen({"target": "x"}, SimpleNamespace(screen_enabled=False))


def test_teach_mode_points_instead_of_clicking(monkeypatch):
    pointed, clicked = [], []
    monkeypatch.setattr(screen_vision, "point", lambda x, y, label: pointed.append((x, y, label)))
    monkeypatch.setattr(screen_vision, "click", lambda x, y: clicked.append((x, y)))
    monkeypatch.setattr(screen_vision, "locate", lambda target, key: ((5, 5), "Post"))
    rect = SimpleNamespace(left=0, top=0, right=100, bottom=40)
    element = SimpleNamespace(CurrentName="Next", CurrentBoundingRectangle=rect)
    computer._elements.clear(); computer._listed_names.clear()
    computer._elements[1], computer._listed_names[1] = element, "Next"
    try:
        screen_vision.teach_mode({"on": True})
        assert "teach mode" in computer.click_element({"number": 1}) and pointed == [(50, 20, "Next")]
        assert "did not click" in screen_vision.click_on_screen({"target": "post"}, CFG) and clicked == []
    finally:
        screen_vision.teach_mode({"on": False})
    assert not screen_vision.teaching()


def test_a_risky_target_needs_a_spoken_yes_and_vision_tools_need_screen_access():
    guard = brain.Guard()
    guard.user_said("click it")
    assert "Delete" in guard.check("click_on_screen", {"target": "the Delete button"})
    names = lambda cfg: {d["name"] for d in tools.declarations_for(cfg)}
    assert {"click_on_screen", "point_at"} <= names(CFG) and "teach_mode" in names(None)
    assert "click_on_screen" not in names(SimpleNamespace(screen_enabled=False, camera_enabled=False))
