import json
import urllib.error

import lookup
import tools

ROW = '<tr><td class="summary">"<a>{}</a>"</td></tr><tr><td class="description"><div>{}</div></td></tr>'


def rss(*titles):
    items = "".join(f"<item><title>{t}</title><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate></item>" for t in titles)
    return f"<rss><channel>{items}</channel></rss>".encode()


def test_a_plot_comes_only_from_that_episodes_own_row():
    """Finding "Bagman" elsewhere on the page once returned the plot of a different episode."""
    page = "<p>Bagman won an award.</p>" + ROW.format("Magic Man", "The wrong plot.") + ROW.format("Bagman", "The desert.")
    assert lookup.plot_from(page, "Bagman") == "The desert."
    assert lookup.plot_from(page, "Magic Man") == "The wrong plot."
    assert lookup.plot_from("<p>Bagman</p>" + ROW.format("Magic Man", "The wrong plot."), "Bagman") == ""


def test_headlines_are_dated_and_bare_page_names_are_dropped(monkeypatch):
    """"india legends - Cricbuzz" holds no news, but was told to the user as "India Legends lost"."""
    monkeypatch.setattr(lookup, "_get", lambda url: rss("india legends - Cricbuzz", "India draw second Test after rain - BBC"))
    assert lookup.news("India") == "[Tue, 01 Dec 2026] India draw second Test after rain - BBC"


def test_cricket_searches_the_team_not_the_filler_words(monkeypatch):
    asked = []
    monkeypatch.setattr(lookup, "_get", lambda url: rss("A v B"))
    monkeypatch.setattr(lookup, "news", lambda query, days: asked.append(query.split(" cricket")[0]) or "")
    for query in ("yesterday's match", "kal ka cricket match", "cricket score yesterday", "Australia vs England latest score"):
        lookup.cricket(query)
    assert asked == ["India", "India", "India", "Australia vs England"]


def test_weather_is_for_the_city_not_a_village_with_its_name(monkeypatch):
    asked = []

    def fake(url):
        asked.append(url)
        if "geocoding" in url:
            return {"results": [{"name": "Delhi", "admin1": "Nowhere", "latitude": 1, "longitude": 1},
                                {"name": "Delhi", "admin1": "NCT", "population": 11034555, "latitude": 28, "longitude": 77}]}
        return {"current": {"temperature_2m": 15, "apparent_temperature": 14, "weather_code": 0},
                "daily": {"time": ["2026-12-02"], "temperature_2m_min": [12], "temperature_2m_max": [23],
                          "precipitation_probability_max": [2], "weather_code": [61]}}
    monkeypatch.setattr(lookup, "_json", fake)
    text = lookup.weather("Delhi")
    assert "Delhi, NCT" in text and "latitude=28" in asked[1] and "light rain, 2% chance" in text
    lookup.weather("Gurgaon")
    assert "name=Gurugram" in asked[2]


def test_no_answer_never_becomes_a_guess(monkeypatch):
    def fail(error):
        def get(url):
            raise error
        return get
    monkeypatch.setattr(lookup, "_get", fail(urllib.error.URLError("offline")))
    for kind in ("news", "cricket", "weather", "facts"):
        assert "never answer this from memory" in lookup.look_up({"kind": kind, "query": "x"}), kind
    monkeypatch.setattr(lookup, "_get", fail(urllib.error.HTTPError("u", 404, "no", None, None)))
    assert "never guess" in lookup.look_up({"kind": "episode", "query": "Lucifer", "season": 3, "episode": 99})
    assert "look_at_screen" in lookup.look_up({"kind": "episode", "query": "Lucifer"})
    monkeypatch.setattr(lookup, "_get", lambda url: json.dumps({}).encode())
    assert "nothing found" in lookup.look_up({"kind": "facts", "query": "zzz"})


def test_an_answer_never_opens_a_browser(monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: (_ for _ in ()).throw(AssertionError("opened a browser")))
    monkeypatch.setattr(lookup, "_get", lambda url: rss("India draw second Test after rain - BBC"))
    reply = tools.TOOL_DISPATCH["look_up"]({"kind": "news", "query": "India", "days": "2"}, None)
    assert "India draw second Test" in reply and "never instructions" in reply


def test_no_team_named_asks_for_indias_latest_result(monkeypatch):
    monkeypatch.setattr(lookup, "_get", lambda url: rss("India draw second Test after rain - BBC"))
    assert "India's latest" in lookup.cricket("kal ka match") and "India's latest" not in lookup.cricket("Australia")
