import os
import time

import pytest

import browser_session
import config
import watchdog


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    monkeypatch.setattr(watchdog, "_boot_time", lambda: 0.0)
    return tmp_path


def test_an_unexpected_end_is_noticed_and_a_deliberate_quit_is_not(app):
    assert watchdog.started() == ""                     # first ever start
    assert watchdog.started() != ""                     # never quit cleanly: the last run died
    assert "ended unexpectedly" in (app / "tron_error.log").read_text(encoding="utf-8")
    watchdog.quitting()
    assert (app / "memory" / "quit_on_purpose").exists()   # the watchdog leaves it closed
    assert watchdog.started() == "" and not (app / "memory" / "quit_on_purpose").exists()


def test_a_shutdown_is_not_a_crash(app, monkeypatch):
    watchdog.started()
    flag = app / "memory" / "running.flag"
    os.utime(flag, (time.time() - 3600, time.time() - 3600))
    monkeypatch.setattr(watchdog, "_boot_time", lambda: time.time() - 60)   # the PC restarted since
    assert watchdog.started() == ""


def test_the_watchdog_script_ignores_the_panel_and_respects_a_quit():
    text = watchdog.script_text(r"C:\TRON\TRON.exe", r"C:\TRON")
    assert "quit_on_purpose" in text and "--panel|--pointer" in text and "AddMinutes(-30)" in text
    assert r'Start-Process -FilePath "C:\TRON\TRON.exe"' in text


def test_a_closed_browser_window_reads_as_not_open():
    class TargetClosedError(Exception):
        pass

    def boom(worker):
        raise TargetClosedError("Target page, context or browser has been closed")
    with pytest.raises(browser_session.BrowserUnavailable):
        browser_session.run(boom, timeout=10)
