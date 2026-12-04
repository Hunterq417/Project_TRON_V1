# watchdog.py
"""Keeps TRON running, and notices when it didn't.

On 2026-12-05 TRON vanished mid-conversation: no traceback, no Windows crash report. It had been started from
another app's process tree (a Claude Code session), and that app restarted for an update at 03:19:09 and took
its children with it - TRON's last log line was 03:19:06. Nothing inside TRON can stop that, so:

- A Windows scheduled task checks every 2 minutes and starts TRON again unless the user quit it on purpose.
  Started by Task Scheduler, the new TRON belongs to no other app, so the same thing can't take it down again.
  It gives up after 3 restarts in 30 minutes, so a TRON that crashes on start can't loop forever.
- A "running" marker, removed on a clean quit, tells the next start that the last run ended unexpectedly, so
  TRON can say so and the time goes in tron_error.log.
- faulthandler writes native crashes (the kind with no Python traceback) to logs/crash.log.
"""
import datetime
import faulthandler
import subprocess
import sys
import threading
import traceback

import config

TASK = "TRON watchdog"
_crash_file = []   # kept open for faulthandler for the life of the process


def _dir():
    return config.app_dir()


def _marker():
    return _dir() / "memory" / "running.flag"


def _quit_marker():
    return _dir() / "memory" / "quit_on_purpose"


def script_text(exe: str, app_dir: str) -> str:
    """The PowerShell the task runs. Only the main TRON counts: the panel and pointer windows are TRON.exe too."""
    return f'''$ErrorActionPreference = "SilentlyContinue"
$app = "{app_dir}"
if (Test-Path "$app\\memory\\quit_on_purpose") {{ exit }}
$running = Get-CimInstance Win32_Process -Filter "Name='TRON.exe'" |
    Where-Object {{ $_.CommandLine -notmatch "--panel|--pointer|--selftest" }}
if ($running) {{ exit }}
$log = "$app\\logs\\watchdog.log"
$recent = @(Get-Content $log | Where-Object {{ $_ -match "^restarted " -and [datetime]($_.Substring(10, 19)) -gt (Get-Date).AddMinutes(-30) }})
if ($recent.Count -ge 3) {{ exit }}
Add-Content $log ("restarted " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss"))
Start-Process -FilePath "{exe}" -WorkingDirectory $app
'''


def install() -> str:
    """Create (or refresh) the scheduled task for the packaged TRON. Returns what happened."""
    if not getattr(sys, "frozen", False):
        return "not installed: only the packaged TRON.exe is watched"
    script = _dir() / "tron_watchdog.ps1"
    text = script_text(sys.executable, str(_dir()))
    if not script.exists() or script.read_text(encoding="utf-8") != text:
        script.write_text(text, encoding="utf-8")
    if is_installed():
        return "already installed"
    # conhost --headless: no console window flashes up every 2 minutes over a game or a film.
    action = f'conhost.exe --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{script}"'
    done = subprocess.run(["schtasks", "/Create", "/SC", "MINUTE", "/MO", "2", "/TN", TASK, "/TR", action, "/F"],
                          capture_output=True, text=True, creationflags=0x08000000)
    return "installed" if done.returncode == 0 else f"failed: {(done.stderr or done.stdout).strip()[:200]}"


def uninstall() -> None:
    subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"], capture_output=True, creationflags=0x08000000)


def is_installed() -> bool:
    return subprocess.run(["schtasks", "/Query", "/TN", TASK], capture_output=True,
                          creationflags=0x08000000).returncode == 0


def started() -> str:
    """Call once at start. Returns when the last run ended unexpectedly ("03:19"), else ""."""
    flag, quit_marker = _marker(), _quit_marker()
    flag.parent.mkdir(parents=True, exist_ok=True)
    when = ""
    if flag.exists() and flag.stat().st_mtime > _boot_time():   # before the last boot = a shutdown, not a crash
        # The flag is touched every few minutes while TRON runs: its time is roughly when TRON stopped.
        stopped = datetime.datetime.fromtimestamp(flag.stat().st_mtime)
        when = stopped.strftime("%H:%M") if stopped.date() == datetime.date.today() else stopped.strftime("%d %b %H:%M")
        _log(f"the previous run ended unexpectedly (last seen {stopped:%Y-%m-%d %H:%M:%S})")
    quit_marker.unlink(missing_ok=True)
    flag.write_text(str(datetime.datetime.now()), encoding="utf-8")
    return when


def _boot_time() -> float:
    try:
        import psutil
        return psutil.boot_time()
    except Exception:
        return 0.0


def heartbeat() -> None:
    try:
        _marker().touch()
    except OSError:
        pass


def quitting() -> None:
    """A deliberate quit: the watchdog leaves TRON closed, and the next start isn't reported as a crash."""
    try:
        _marker().unlink(missing_ok=True)
        _quit_marker().write_text(str(datetime.datetime.now()), encoding="utf-8")
    except OSError:
        pass


def _log(text: str) -> None:
    try:
        with open(_dir() / "tron_error.log", "a", encoding="utf-8") as log:
            log.write(f"\n===== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} {text} =====\n")
    except OSError:
        pass


def record_crashes() -> None:
    """Native crashes to logs/crash.log; an exception that escapes any thread to tron_error.log (by default a
    background thread's death is printed to a console the windowed exe doesn't have, and lost)."""
    try:
        (_dir() / "logs").mkdir(exist_ok=True)
        _crash_file.append(open(_dir() / "logs" / "crash.log", "a", encoding="utf-8"))
        faulthandler.enable(_crash_file[0], all_threads=True)
    except OSError:
        pass

    def on_thread_error(args):
        if args.exc_type is SystemExit:
            return
        _log(f"thread {getattr(args.thread, 'name', '?')} died")
        try:
            with open(_dir() / "tron_error.log", "a", encoding="utf-8") as log:
                log.write("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        except OSError:
            pass

    threading.excepthook = on_thread_error

    def beat():
        import time
        while True:
            heartbeat()
            time.sleep(120)

    threading.Thread(target=beat, daemon=True, name="tron-heartbeat").start()
