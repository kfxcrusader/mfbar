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
        try:
            import configuration_service
            configured = configuration_service.load_domain("services").get("screen_tools", {}).get("screenshot_directory")
        except Exception:
            configured = None
        return Path(os.path.expanduser(configured)) if configured else Path(os.environ.get("XDG_PICTURES_DIR", str(Path.home() / "Pictures"))) / "Screenshots"

    @property
    def recording_dir(self):
        try:
            import configuration_service
            configured = configuration_service.load_domain("services").get("screen_tools", {}).get("recording_directory")
        except Exception:
            configured = None
        return Path(os.path.expanduser(configured)) if configured else Path(os.environ.get("XDG_VIDEOS_DIR", str(Path.home() / "Videos"))) / "Recordings"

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


    def display_control(self, args):
        """Apply a wlr-randr output change after strict argument validation."""
        import re
        import shlex
        parts = shlex.split(args)
        if len(parts) < 2:
            return "usage: mfutils display OUTPUT --mode WxH[@HZ] [--pos X,Y] [--scale N] [--off]"
        output = parts.pop(0)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", output):
            return "Invalid output name."
        if not _which("wlr-randr"):
            return "wlr-randr is not installed or Swindle does not expose wlr-output-management."
        allowed = {"--mode", "--pos", "--scale"}
        command = ["wlr-randr", "--output", output]
        i = 0
        while i < len(parts):
            option = parts[i]
            if option == "--off":
                command.append(option); i += 1; continue
            if option not in allowed or i + 1 >= len(parts):
                return "Options: --mode WxH[@HZ], --pos X,Y, --scale N, --off"
            value = parts[i + 1]
            if option == "--mode" and not re.fullmatch(r"\d{2,5}x\d{2,5}(@\d+(\.\d+)?Hz)?", value):
                return "Invalid mode. Example: --mode 1920x1080@60Hz"
            if option == "--pos" and not re.fullmatch(r"-?\d{1,5},-?\d{1,5}", value):
                return "Invalid position. Example: --pos 0,0"
            if option == "--scale":
                try:
                    scale = float(value)
                    if not 0.5 <= scale <= 4: raise ValueError()
                except ValueError:
                    return "Scale must be between 0.5 and 4."
            command += [option, value]; i += 2
        code, out, err = _run(command, timeout=10)
        return out or err or ("Display updated." if code == 0 else "Display change failed.")

    def brightness(self, args):
        """Read or set a backlight device using brightnessctl."""
        import re
        parts = args.split()
        if not _which("brightnessctl"):
            return "brightnessctl is not installed. Install it with: sudo dnf install brightnessctl"
        if not parts or parts[0] == "list":
            code, out, err = _run(["brightnessctl", "--list"], timeout=5)
            return out or err or "No backlight devices found."
        if len(parts) not in (2, 3) or parts[0] != "set":
            return "usage: mfutils brightness [list|set PERCENT [DEVICE]]"
        if not re.fullmatch(r"\d{1,3}%?", parts[1]):
            return "Brightness must be a percentage from 0 to 100."
        value = int(parts[1].rstrip("%"))
        if not 0 <= value <= 100:
            return "Brightness must be between 0 and 100."
        device = parts[2] if len(parts) == 3 else None
        if device and not re.fullmatch(r"[A-Za-z0-9_.-]+", device):
            return "Invalid brightness device name."
        command = ["brightnessctl"]
        if device: command += ["-d", device]
        command += ["set", f"{value}%"]
        code, out, err = _run(command, timeout=8)
        return out or err or ("Brightness updated." if code == 0 else "Brightness change failed.")

    def icc(self, args):
        """Inspect color devices/profiles and optionally assign an installed profile."""
        import re
        parts = args.split()
        if not _which("colormgr"):
            return "colormgr is unavailable. Install colord (sudo dnf install colord) and ensure its service is running."
        if not parts or parts[0] in ("devices", "profiles"):
            target = "devices" if not parts else parts[0]
            code, out, err = _run(["colormgr", "get-" + target], timeout=10)
            return out or err or f"No color {target} found."
        if len(parts) == 3 and parts[0] == "assign":
            device, profile = parts[1:]
            if not re.fullmatch(r"[A-Za-z0-9_:/.-]+", device + profile):
                return "Invalid colord device or profile identifier."
            code, out, err = _run(["colormgr", "device-add-profile", device, profile], timeout=15)
            return out or err or ("ICC profile assigned." if code == 0 else "Profile assignment failed.")
        return "usage: mfutils icc [devices|profiles|assign DEVICE_ID PROFILE_ID]"

    def gesture_config_path(self):
        return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "mfutils" / "gestures.toml"

    def gestures(self, args):
        """Maintain explicit user gesture bindings and optionally reload libinput-gestures."""
        import re
        import tomllib
        path = self.gesture_config_path()
        parts = args.split(maxsplit=1)
        if not parts or parts[0] == "list":
            if not path.exists(): return f"No gesture bindings configured. Create them with 'mfutils gesture set swipe-up-3 COMMAND'."
            try:
                data = tomllib.loads(path.read_text())
                return "\n".join(f"{key} = {value}" for key, value in data.get("bindings", {}).items()) or "No gesture bindings configured."
            except (OSError, tomllib.TOMLDecodeError) as exc:
                return f"Could not read gesture config: {exc}"
        if len(parts) != 2 or parts[0] not in ("set", "remove"):
            return "usage: mfutils gesture [list|set swipe-up-3 COMMAND|remove swipe-up-3]"
        action, value = parts[1].split(maxsplit=1) if " " in parts[1] else (parts[1], "")
        if not re.fullmatch(r"(swipe|pinch)-(up|down|left|right|in|out)-[3-5]", action):
            return "Gesture name must look like swipe-up-3 or pinch-out-3."
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = tomllib.loads(path.read_text()) if path.exists() else {"bindings": {}}
        except (OSError, tomllib.TOMLDecodeError) as exc:
            return f"Could not read gesture config: {exc}"
        bindings = data.setdefault("bindings", {})
        if parts[0] == "remove":
            bindings.pop(action, None)
        elif value and "\n" not in value and "\r" not in value:
            bindings[action] = value
        else:
            return "Provide a command for this gesture."
        import json
        body = "[bindings]\n" + "".join(f"{json.dumps(k)} = {json.dumps(v)}\n" for k, v in sorted(bindings.items()))
        tmp = path.with_suffix(".toml.tmp")
        tmp.write_text(body); os.replace(tmp, path)
        if not _which("libinput-gestures-setup"):
            return f"Saved {path}. Install libinput-gestures to activate bindings."
        # Translate supported swipe mappings into libinput-gestures syntax.
        lines = []
        for key, command in bindings.items():
            match = re.fullmatch(r"(swipe|pinch)-(up|down|left|right|in|out)-([3-5])", key)
            if match:
                kind, direction, fingers = match.groups()
                lines.append(f"{kind} {direction} {fingers} {command}")
        conf = Path.home() / ".config" / "libinput-gestures.conf"
        conf.write_text("# Generated by mfutils from gestures.toml\n" + "\n".join(lines) + "\n")
        code, out, err = _run(["libinput-gestures-setup", "restart"], timeout=10)
        return f"Saved {path}; " + (out or err or ("gesture daemon restarted." if code == 0 else "restart failed."))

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


        advanced_title = Gtk.Label(label="DISPLAY & INPUT MANAGEMENT", xalign=0)
        advanced_title.add_css_class("mf3-title")
        root.append(advanced_title)
        display_entry = Gtk.Entry(placeholder_text="Output: eDP-1 --mode 1920x1080@60Hz --pos 0,0")
        display_entry.set_hexpand(True)
        display_button = Gtk.Button(label="Apply display settings")
        display_button.connect("clicked", lambda *_: self._show_status(self.display_control(display_entry.get_text())))
        root.append(display_entry); root.append(display_button)
        brightness_entry = Gtk.Entry(placeholder_text="Brightness: list or set 60 [device]")
        brightness_entry.set_hexpand(True)
        brightness_button = Gtk.Button(label="Apply brightness")
        brightness_button.connect("clicked", lambda *_: self._show_status(self.brightness(brightness_entry.get_text())))
        root.append(brightness_entry); root.append(brightness_button)
        icc_entry = Gtk.Entry(placeholder_text="ICC: devices, profiles, or assign DEVICE_ID PROFILE_ID")
        icc_entry.set_hexpand(True)
        icc_button = Gtk.Button(label="Manage ICC profiles")
        icc_button.connect("clicked", lambda *_: self._show_status(self.icc(icc_entry.get_text())))
        root.append(icc_entry); root.append(icc_button)
        gesture_entry = Gtk.Entry(placeholder_text="Gesture: list, set swipe-up-3 COMMAND, remove swipe-up-3")
        gesture_entry.set_hexpand(True)
        gesture_button = Gtk.Button(label="Save gesture binding")
        gesture_button.connect("clicked", lambda *_: self._show_status(self.gestures(gesture_entry.get_text())))
        root.append(gesture_entry); root.append(gesture_button)

        lock = Gtk.Button(label="Lock session")
        lock.connect("clicked", lambda *_: self._show_status(self.lock()))
        root.append(lock)
        self.status_label = Gtk.Label(label="Ready.", xalign=0, wrap=True)
        self.status_label.set_selectable(True)
        root.append(self.status_label)
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda *_: window.close())
        root.append(close)
        scroller = Gtk.ScrolledWindow()
        scroller.set_child(root)
        window.set_child(scroller)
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
