"""Phase 5 screen tools: screenshots, screen recording, display inspection and locking."""
from datetime import datetime
from pathlib import Path
import os
import shutil
import signal
import subprocess

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib


def _which(name):
    return shutil.which(name)


def _run(args, timeout=8):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


class Phase5Services:
    """Capability-aware screen utilities; optional Wayland tools are detected at runtime."""

    def __init__(self, app):
        self.app = app
        self.window = None
        self.recorder = None
        self.recording_path = None
        self.status_label = None
        self.display_label = None

    @property
    def screenshot_dir(self):
        return Path(os.environ.get("XDG_PICTURES_DIR", str(Path.home() / "Pictures"))) / "Screenshots"

    @property
    def recording_dir(self):
        return Path(os.environ.get("XDG_VIDEOS_DIR", str(Path.home() / "Videos"))) / "Recordings"

    def _filename(self, directory, suffix):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return directory / f"mfutils_{stamp}.{suffix}"

    def screenshot(self, region=False):
        grim = _which("grim")
        if not grim:
            return "grim is not installed (install the grim package)."
        path = self._filename(self.screenshot_dir, "png")
        args = [grim]
        if region:
            slurp = _which("slurp")
            if not slurp:
                return "slurp is not installed; install it for region screenshots."
            code, geometry, error = _run([slurp], timeout=60)
            if code or not geometry:
                return "Screenshot cancelled." if not error else f"Region selection failed: {error}"
            args += ["-g", geometry]
        args.append(str(path))
        code, _out, error = _run(args, timeout=30)
        return f"Screenshot saved: {path}" if code == 0 else f"Screenshot failed: {error or 'grim returned an error'}"

    def start_recording(self):
        if self.recorder and self.recorder.poll() is None:
            return f"Already recording: {self.recording_path}"
        recorder = _which("wf-recorder")
        if not recorder:
            return "wf-recorder is not installed (install the wf-recorder package)."
        path = self._filename(self.recording_dir, "mp4")
        try:
            self.recorder = subprocess.Popen(
                [recorder, "-f", str(path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError as exc:
            self.recorder = None
            return f"Could not start recording: {exc}"
        self.recording_path = path
        return f"Recording started: {path}"

    def stop_recording(self):
        if not self.recorder or self.recorder.poll() is not None:
            self.recorder = None
            return "No screen recording is running."
        process = self.recorder
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=3)
        self.recorder = None
        return f"Recording saved: {self.recording_path}"

    def displays(self):
        tool = _which("wlr-randr")
        if not tool:
            return "wlr-randr is not installed. Display inspection requires compositor support for the wlr-output-management protocol."
        code, output, error = _run([tool], timeout=5)
        if code:
            return f"Could not query displays: {error or 'wlr-randr failed'}"
        return output or "No display information was returned."

    def lock(self):
        if not _which("loginctl"):
            return "loginctl is unavailable; configure a compositor-specific lock command."
        try:
            subprocess.Popen(["loginctl", "lock-session"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "Lock request sent to the current session."
        except OSError as exc:
            return f"Could not request session lock: {exc}"

    def open_window(self):
        if self.window:
            self.window.present()
            return
        window = Gtk.Window(title="mfutils · Screen Tools")
        window.set_default_size(560, 460)
        window.add_css_class("mfutils-control")
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(20); root.set_margin_bottom(20)
        root.set_margin_start(20); root.set_margin_end(20)
        title = Gtk.Label(label="SCREEN TOOLS", xalign=0)
        title.add_css_class("mf3-title")
        root.append(title)
        subtitle = Gtk.Label(label="Capture, record, inspect displays and lock your session.", xalign=0)
        subtitle.add_css_class("mf3-subtitle")
        root.append(subtitle)

        capture = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, region in (("Screenshot", False), ("Select region", True)):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _b, r=region: self._show_status(self.screenshot(r)))
            capture.append(button)
        root.append(capture)

        recording = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        start = Gtk.Button(label="Start recording")
        start.connect("clicked", lambda *_: self._show_status(self.start_recording()))
        stop = Gtk.Button(label="Stop recording")
        stop.connect("clicked", lambda *_: self._show_status(self.stop_recording()))
        recording.append(start); recording.append(stop)
        root.append(recording)

        display_title = Gtk.Label(label="CONNECTED DISPLAYS", xalign=0)
        display_title.add_css_class("mf3-title")
        root.append(display_title)
        self.display_label = Gtk.Label(label=self.displays(), xalign=0, wrap=True)
        self.display_label.add_css_class("mf3-subtitle")
        self.display_label.set_selectable(True)
        root.append(self.display_label)
        refresh = Gtk.Button(label="Refresh display information")
        refresh.connect("clicked", lambda *_: self.display_label.set_text(self.displays()))
        root.append(refresh)

        lock = Gtk.Button(label="Lock session")
        lock.connect("clicked", lambda *_: self._show_status(self.lock()))
        root.append(lock)
        self.status_label = Gtk.Label(label="Ready.", xalign=0, wrap=True)
        self.status_label.set_selectable(True)
        root.append(self.status_label)
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda *_: window.close())
        root.append(close)
        window.set_child(root)
        window.connect("close-request", self._on_close)
        self.window = window
        window.present()

    def _show_status(self, message):
        if self.status_label:
            self.status_label.set_text(message)

    def _on_close(self, *_):
        self.window = None
        self.status_label = None
        self.display_label = None
        return False

    def stop(self):
        if self.recorder and self.recorder.poll() is None:
            self.stop_recording()
        if self.window:
            self.window.destroy()
            self.window = None
