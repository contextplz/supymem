"""Drive the installed Windows app in an isolated GitHub runner desktop."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path


def diagnostics(profile: Path) -> None:
    # Only this run's redacted startup errors. Never publish the workspace or full logs.
    for log in (profile / "workspace/logs").glob("desktop-local-*.log"):
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]:
            if re.match(r"^(core|worker|console|bridge): .*?(error:|exception:|traceback|warning|file \"|stopped)",
                        line, re.IGNORECASE) or line.startswith("Local "):
                print(line[:220], flush=True)


def run(app: subprocess.Popen, evidence: Path) -> None:
    import win32gui
    import win32process
    from pywinauto import Desktop, keyboard

    scenario = json.loads((Path(__file__).resolve().parents[2] / "tests/fixtures/desktop_e2e_linux.json").read_text(
        encoding="utf-8"))["enterprise"]
    desktop = Desktop(backend="uia")
    window = None

    def wait_for(label, find, seconds=60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if app.poll() is not None:
                raise RuntimeError(f"Installed app exited during {label} ({app.returncode})")
            try:
                result = find()
                if result is not None:
                    return result
                if window is not None and visible(None, "Your app needs another try"):
                    raise RuntimeError("Startup failed before " + label)
            except KeyError as exc:
                # WebView2 can detach an element while pywinauto resolves its
                # control type. Poll the new tree without replaying any clicks.
                if exc.args != (None,):
                    raise
            time.sleep(0.5)
        raise TimeoutError(f"Missing visible {label}")

    def main_window():
        handles = []

        def collect(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == app.pid
                    and win32gui.GetWindowText(hwnd).startswith("Supymem")):
                handles.append(hwnd)
            return True

        win32gui.EnumWindows(collect, None)
        return desktop.window(handle=handles[0]).wrapper_object() if handles else None

    def visible(kind, *names):
        for control in window.descendants(control_type=kind):
            if control.element_info.name in names and control.is_visible() and control.is_enabled():
                return control
        return None

    def foreground():
        if win32gui.GetForegroundWindow() != window.handle:
            raise RuntimeError("The installed app is not in front. Stopping before sending input.")

    def screenshot(name):
        time.sleep(0.2)  # WebView2 exposes UIA value changes before the compositor paints them.
        foreground()
        image = window.capture_as_image()
        if image is None or image.convert("L").getextrema()[0] == image.convert("L").getextrema()[1]:
            raise RuntimeError(f"Blank Windows desktop capture at {name}")
        image.save(evidence / f"{name}.png")
        print(f"Captured {name}", flush=True)

    def click(control):
        foreground()
        point = control.rectangle().mid_point()
        target = win32gui.WindowFromPoint((point.x, point.y))
        if target != window.handle and not win32gui.IsChild(window.handle, target):
            raise RuntimeError("The app's control is covered or outside the desktop")
        print(f"Click {control.element_info.name}", flush=True)
        control.click_input()

    def enter(field, value):
        click(field)
        foreground()
        if not field.has_keyboard_focus():
            raise RuntimeError("The entry field did not receive keyboard focus")
        keyboard.send_keys("^a")
        keyboard.send_keys(value, with_spaces=True, pause=0.01)
        wait_for("typed text", lambda: True if field.get_value() == value else None, 10)

    def charlie_reply():
        chat = visible(None, "Venture conversation")
        if chat is None:
            return None
        speaker = False
        for item in chat.descendants(control_type="Text"):
            if not item.is_visible():
                continue
            text = item.element_info.name.strip()
            if text == "Charlie":
                speaker = True
            elif speaker and len(text) >= 12 and text not in {scenario["idea"], "Loading conversation…"}:
                return item
        return None

    window = wait_for("Supymem window", main_window)
    window.maximize()
    window.set_focus()
    try:
        sample = "Try without a key (sample mode)"
        button = wait_for(sample, lambda: visible("Button", sample), 180)
        screenshot("01-welcome")
        click(button)
        wait_for("sample workspace notice", lambda: next((item for item in window.descendants(control_type="Text")
            if item.is_visible() and "You are viewing sample data and answers" in item.element_info.name), None))
        idea = "What is your idea?"
        entry = wait_for(idea, lambda: visible("Edit", idea) or visible("Hyperlink", idea))
        if entry.element_info.control_type == "Hyperlink":
            click(entry)
            entry = wait_for(idea, lambda: visible("Edit", idea))
        enter(entry, scenario["idea"])
        screenshot("02-idea")
        click(wait_for("Continue", lambda: visible("Button", "Continue")))
        enter(wait_for("venture name", lambda: visible("Edit", "Your venture name")), scenario["name"])
        screenshot("03-name")
        click(wait_for("confirm venture", lambda: visible("Button", "Continue", "Plan the test",
                                                         "Name and find customers", "Continue to find customers")))
        wait_for("venture conversation", lambda: visible(None, "Venture conversation"))
        wait_for("venture heading", lambda: visible("Text", scenario["name"], "Sample: " + scenario["name"]))
        try:
            wait_for("Charlie's first reply", charlie_reply, 40)
        except TimeoutError:
            if visible("Text", "Loading conversation…"):
                raise RuntimeError("Conversation still loading after 40 seconds") from None
            raise
        screenshot("04-venture")
        print("PASS installed Windows GUI created the sample venture", flush=True)
    except Exception:
        if win32gui.GetForegroundWindow() == window.handle:
            screenshot("failure")
        raise


def main() -> None:
    if os.name != "nt" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("This interactive check requires a fresh GitHub-hosted Windows runner.")
    runner = Path(os.environ["RUNNER_TEMP"])
    executable = runner / "Supymem Local/company-os-desktop.exe"
    evidence = runner / "windows-gui"
    evidence.mkdir()
    profile = Path(tempfile.mkdtemp(prefix="gui-sample-", dir=runner))
    environment = {name: os.environ[name] for name in (
        "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "USERPROFILE", "USERNAME", "APPDATA", "LOCALAPPDATA"
    ) if name in os.environ}
    environment.update(COMPANY_OS_DATA_DIR=str(profile / "workspace"), WEBVIEW2_USER_DATA_FOLDER=str(profile / "webview"),
                       WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--force-renderer-accessibility",
                       EMAIL_PROVIDER="log", LLM_OFFLINE="1")
    app = subprocess.Popen([str(executable)], cwd=executable.parent, env=environment)
    try:
        run(app, evidence)
    except Exception:
        diagnostics(profile)
        raise
    finally:
        # Closing the main window hides to tray. Stop only this disposable app and its children.
        if app.poll() is None:
            subprocess.run(["taskkill", "/PID", str(app.pid), "/T", "/F"], check=True, timeout=30)
            app.wait(timeout=10)


if __name__ == "__main__":
    main()
