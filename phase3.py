"""Phase 3 desktop integration: control center, MPRIS, telemetry and desktop widgets."""
import os
import shutil
import subprocess
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk
from gi.repository import Gtk4LayerShell as LS


def service_options(section):
    try:
        import configuration_service
        return configuration_service.load_domain("services").get(section, {})
    except Exception:
        return {}


def command(args, timeout=2):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def launch(args):
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


class Phase3Services:
    """UI and state publishers layered over the existing shared StateStore."""
    def __init__(self, app, state):
        self.app = app
        self.state = state
        self.windows = {}
        self.sources = []
        self.css = None
        self.night_light = False
        self.media = {"title": "", "artist": "", "status": "Stopped", "available": False}
        self._widget_window = None

    def start(self):
        self._apply_css()
        self._poll()
        self.sources.append(GLib.timeout_add_seconds(2, self._poll))
        self.sources.append(GLib.timeout_add_seconds(3, self._poll_media))
        self._poll_media()

    def stop(self):
        for source in self.sources:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        self.sources.clear()
        for value in list(self.windows.values()):
            if isinstance(value, Gtk.Window):
                value.destroy()
        self.windows.clear()
        if getattr(self, "telemetry_timer", 0):
            try:
                GLib.source_remove(self.telemetry_timer)
            except Exception:
                pass
            self.telemetry_timer = 0
        if self._widget_window:
            self._widget_window.destroy()
            self._widget_window = None
        if self.css:
            try:
                Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.css)
            except Exception:
                pass
            self.css = None

    def _apply_css(self):
        css = b"""
        window.mfutils-control, window.mfutils-widget {
            background: alpha(#11111b, .97); color: #cdd6f4;
            border: 1px solid #45475a; border-radius: 16px;
        }
        .mf3-title { font-size: 17px; font-weight: bold; color: #cdd6f4; }
        .mf3-subtitle { color: #a6adc8; font-size: 11px; }
        .mf3-card { background: #181825; border: 1px solid #313244; border-radius: 12px; padding: 12px; }
        .mf3-control button { background: #313244; color: #cdd6f4; border-radius: 9px; padding: 7px 12px; }
        .mf3-control button:hover { background: #45475a; }
        .mf3-control scale trough { background: #313244; min-height: 7px; }
        .mf3-control scale highlight { background: #89b4fa; }
        .mf3-value { color: #89b4fa; font-weight: bold; }
        """
        self.css = Gtk.CssProvider()
        self.css.load_from_data(css)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)

    def _poll(self):
        volume = command(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if volume:
            try:
                self.state.set("system.audio.volume", round(float(volume.split()[1]) * 100))
                self.state.set("system.audio.muted", "MUTED" in volume)
            except (ValueError, IndexError):
                pass
        brightness = command(["brightnessctl", "-m"])
        if brightness:
            fields = brightness.split(",")
            if len(fields) >= 5:
                try:
                    self.state.set("system.display.brightness", int(fields[4].rstrip("%")))
                except ValueError:
                    pass
        self.state.set("system.night_light", self.night_light)
        return True

    def _poll_media(self):
        status = command(["playerctl", "status"])
        title = command(["playerctl", "metadata", "title"])
        artist = command(["playerctl", "metadata", "artist"])
        available = bool(status or title or artist)
        self.media = {"title": title, "artist": artist, "status": status or "Stopped",
                      "available": available}
        self.state.update({
            "media.title": title, "media.artist": artist,
            "media.status": status or "Stopped", "media.available": available,
        })
        for key in ("media", "control"):
            win = self.windows.get(key)
            if win and key == "media":
                self._refresh_media_window()
        return True

    def _window(self, key, title, width=390, height=520):
        old = self.windows.get(key)
        if old:
            old.present()
            return None
        win = Gtk.Window(application=self.app, title=title)
        win.set_default_size(width, height)
        win.set_resizable(False)
        win.add_css_class("mfutils-control")
        win.connect("close-request", lambda w: (self.windows.pop(key, None), False)[1])
        LS.init_for_window(win)
        LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_anchor(win, LS.Edge.TOP, True)
        LS.set_anchor(win, LS.Edge.RIGHT, True)
        LS.set_margin(win, LS.Edge.TOP, 48)
        LS.set_margin(win, LS.Edge.RIGHT, 16)
        LS.set_keyboard_mode(win, LS.KeyboardMode.ON_DEMAND)
        self.windows[key] = win
        return win

    def _card(self, title, child):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("mf3-card")
        label = Gtk.Label(label=title, xalign=0)
        label.add_css_class("mf3-subtitle")
        box.append(label)
        box.append(child)
        return box

    def _slider(self, label, value, callback, suffix="%"):
        row = Gtk.Box(spacing=10)
        name = Gtk.Label(label=label, xalign=0)
        name.set_width_chars(10)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        scale.set_hexpand(True)
        scale.set_draw_value(False)
        scale.set_value(max(0, min(100, value)))
        display = Gtk.Label(label=f"{value}{suffix}")
        display.add_css_class("mf3-value")
        scale.connect("value-changed", lambda s: (display.set_text(f"{int(s.get_value())}{suffix}"),
                                                    callback(int(s.get_value()))))
        row.append(name)
        row.append(scale)
        row.append(display)
        return row

    def control_center(self):
        win = self._window("control", "mfutils Control Center")
        if not win:
            return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16); root.set_margin_bottom(16)
        root.set_margin_start(16); root.set_margin_end(16)
        heading = Gtk.Label(label="Control Center", xalign=0)
        heading.add_css_class("mf3-title")
        root.append(heading)
        root.append(Gtk.Label(label=time.strftime("%A, %B %d"), xalign=0))
        vol = self.state.get("system.audio.volume", 0)
        volume_row = self._slider("Volume", vol, lambda v: launch(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v}%"]))
        root.append(self._card("AUDIO", volume_row))
        bright = self.state.get("system.display.brightness", 50)
        bright_row = self._slider("Brightness", bright, lambda v: launch(["brightnessctl", "set", f"{v}%"]))
        root.append(self._card("DISPLAY", bright_row))
        media_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.media_title = Gtk.Label(label="Nothing playing", xalign=0, wrap=True)
        self.media_title.add_css_class("mf3-title")
        self.media_artist = Gtk.Label(label="", xalign=0)
        self.media_artist.add_css_class("mf3-subtitle")
        media_box.append(self.media_title); media_box.append(self.media_artist)
        controls = Gtk.Box(spacing=8, homogeneous=True)
        for label, action in (("Previous", "previous"), ("Play / Pause", "play-pause"), ("Next", "next")):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _b, a=action: (launch(["playerctl", a]), GLib.timeout_add(250, self._refresh_media_window)))
            controls.append(button)
        media_box.append(controls)
        root.append(self._card("MEDIA", media_box))
        night = Gtk.Button(label="Disable night light" if self.night_light else "Enable night light")
        night.connect("clicked", lambda _b: (self.toggle_night_light(), night.set_label(
            "Disable night light" if self.night_light else "Enable night light")))
        root.append(self._card("NIGHT LIGHT", night))
        stats = Gtk.Grid(column_spacing=14, row_spacing=8)
        for i, (label, key) in enumerate((
            ("CPU", "system.cpu"), ("Memory", "system.memory"),
            ("Battery", "system.battery"), ("Network", "system.network"),
        )):
            value = self.state.get(key, "—")
            if isinstance(value, dict):
                value = value.get("interface") if value.get("connected") else "Offline"
            if value is None:
                value = "—"
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            cell.append(Gtk.Label(label=label, xalign=0))
            val = Gtk.Label(label=f"{value}%" if isinstance(value, (int, float)) and label != "Network" else str(value), xalign=0)
            val.add_css_class("mf3-value")
            cell.append(val)
            stats.attach(cell, i % 2, i // 2, 1, 1)
        root.append(self._card("SYSTEM", stats))
        footer = Gtk.Button(label="Open full telemetry")
        footer.connect("clicked", lambda *_: self.telemetry())
        root.append(footer)
        win.set_child(root)
        win.present()
        self._refresh_media_window()
        return "opened"

    def _refresh_media_window(self):
        if hasattr(self, "media_title") and self.media_title:
            title = self.media.get("title") or "Nothing playing"
            artist = self.media.get("artist") or self.media.get("status", "")
            self.media_title.set_text(title)
            self.media_artist.set_text(artist)
        return False

    def media_controls(self):
        win = self._window("media", "Media Controls", 420, 220)
        if not win:
            return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(16); root.set_margin_bottom(16)
        root.set_margin_start(16); root.set_margin_end(16)
        title = Gtk.Label(label="Media", xalign=0); title.add_css_class("mf3-title")
        self.media_title = Gtk.Label(label=self.media.get("title") or "Nothing playing", xalign=0, wrap=True)
        self.media_artist = Gtk.Label(label=self.media.get("artist") or self.media.get("status", ""), xalign=0)
        root.append(title); root.append(self.media_title); root.append(self.media_artist)
        controls = Gtk.Box(spacing=8, homogeneous=True)
        for label, action in (("Previous", "previous"), ("Play / Pause", "play-pause"), ("Next", "next")):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _b, a=action: launch(["playerctl", a]))
            controls.append(button)
        root.append(controls)
        win.set_child(root); win.present()
        return "opened"

    def telemetry(self):
        win = self._window("telemetry", "System Telemetry", 420, 420)
        if not win:
            return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(16); root.set_margin_bottom(16)
        root.set_margin_start(16); root.set_margin_end(16)
        heading = Gtk.Label(label="System Telemetry", xalign=0); heading.add_css_class("mf3-title")
        root.append(heading)
        labels = {}
        for key, title in (("system.cpu", "CPU usage"), ("system.memory", "Memory usage"),
                           ("system.battery", "Battery"), ("system.uptime", "Uptime"),
                           ("system.network", "Network"), ("system.audio.volume", "Volume"),
                           ("system.display.brightness", "Brightness")):
            row = Gtk.Box(spacing=8)
            row.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            value = Gtk.Label(label="—", xalign=1); value.add_css_class("mf3-value")
            row.append(value); root.append(row); labels[key] = value
        self.telemetry_labels = labels
        self.telemetry_timer = GLib.timeout_add_seconds(1, self._refresh_telemetry, labels)
        win.connect("close-request", lambda *_: self._close_telemetry(labels))
        win.set_child(root); win.present()
        self._refresh_telemetry(labels)
        return "opened"

    def _refresh_telemetry(self, labels):
        for key, label in labels.items():
            value = self.state.get(key, "—")
            if isinstance(value, dict):
                value = value.get("interface") if value.get("connected") else "Offline"
            if key in ("system.cpu", "system.memory", "system.battery", "system.audio.volume",
                       "system.display.brightness") and isinstance(value, (int, float)):
                value = f"{value}%"
            elif key == "system.uptime" and isinstance(value, (int, float)):
                value = f"{int(value)//3600}h {int(value)%3600//60}m"
            label.set_text(str(value if value is not None else "—"))
        return True

    def _close_telemetry(self, labels):
        if getattr(self, "telemetry_timer", 0):
            GLib.source_remove(self.telemetry_timer)
            self.telemetry_timer = 0
        self.telemetry_labels = None
        self.windows.pop("telemetry", None)
        return False

    def toggle_night_light(self, enabled=None):
        if enabled is None:
            enabled = not self.night_light
        if enabled == self.night_light:
            return self.night_light
        if not shutil.which("gammastep"):
            self.state.set("system.night_light.available", False)
            return False
        temperature = int(service_options("night_light").get("color_temperature", 4500))
        ok = launch(["gammastep", "-O", str(temperature)] if enabled else ["gammastep", "-x"])
        if ok:
            self.night_light = enabled
            self.state.set("system.night_light", enabled)
            self.state.set("system.night_light.available", True)
            self.osd("Night light " + ("enabled" if enabled else "disabled"))
        return self.night_light

    def osd(self, message):
        old = self.windows.pop("island", None)
        if old:
            old.destroy()
        win = Gtk.Window(application=self.app, title="mfutils Dynamic Island")
        island = service_options("dynamic_island")
        win.set_default_size(int(island.get("width", 360)), int(island.get("height", 54))); win.set_resizable(False)
        win.add_css_class("mfutils-control")
        LS.init_for_window(win); LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_anchor(win, LS.Edge.TOP, True)
        LS.set_margin(win, LS.Edge.TOP, int(island.get("top_margin", 10)))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(8); box.set_margin_bottom(8)
        box.set_margin_start(16); box.set_margin_end(16)
        label = Gtk.Label(label=str(message), xalign=0)
        box.append(label); win.set_child(box)
        self.windows["island"] = win; win.present()
        GLib.timeout_add(int(island.get("duration_ms", 2200)), lambda: (self._close_island(win), GLib.SOURCE_REMOVE)[1])
        return "displayed"

    def _close_island(self, win):
        if self.windows.get("island") is win:
            self.windows.pop("island", None)
            win.destroy()
        return False

    def widgets(self):
        if self._widget_window:
            self._widget_window.destroy()
            self._widget_window = None
            return "widgets hidden"
        win = Gtk.Window(application=self.app, title="mfutils Desktop Widgets")
        win.set_default_size(250, 170); win.set_resizable(False)
        win.add_css_class("mfutils-widget")
        LS.init_for_window(win); LS.set_layer(win, LS.Layer.BACKGROUND)
        LS.set_anchor(win, LS.Edge.TOP, True); LS.set_anchor(win, LS.Edge.RIGHT, True)
        LS.set_margin(win, LS.Edge.TOP, 80); LS.set_margin(win, LS.Edge.RIGHT, 24)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_top(14); box.set_margin_bottom(14)
        box.set_margin_start(14); box.set_margin_end(14)
        clock = Gtk.Label(label="", xalign=0); clock.add_css_class("mf3-title")
        date = Gtk.Label(label="", xalign=0); date.add_css_class("mf3-subtitle")
        stats = Gtk.Label(label="", xalign=0)
        box.append(clock); box.append(date); box.append(stats)
        win.set_child(box)
        def refresh():
            if self._widget_window is not win:
                return False
            clock.set_text(time.strftime("%H:%M:%S"))
            date.set_text(time.strftime("%A, %B %d"))
            stats.set_text(
                f"CPU  {self.state.get('system.cpu', '—')}%    RAM  {self.state.get('system.memory', '—')}%\n"
                f"Battery  {self.state.get('system.battery', '—')}%")
            return True
        win.connect("close-request", lambda *_: (setattr(self, "_widget_window", None), False)[1])
        self._widget_window = win
        self.sources.append(GLib.timeout_add_seconds(1, refresh))
        refresh(); win.present()
        return "widgets shown"
