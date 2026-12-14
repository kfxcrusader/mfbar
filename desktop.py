"""Phase 2 desktop services: notifications, OSD, launcher and utility palettes."""
import configparser
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
import tomllib

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk
from gi.repository import Gtk4LayerShell as LS

CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "mfutils")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
HISTORY = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")),
                       "mfutils", "clipboard.json")

NOTIFY_XML = """
<node>
 <interface name="org.freedesktop.Notifications">
  <method name="GetCapabilities"><arg direction="out" type="as"/></method>
  <method name="GetServerInformation">
   <arg direction="out" type="s"/><arg direction="out" type="s"/>
   <arg direction="out" type="s"/><arg direction="out" type="s"/>
  </method>
  <method name="Notify">
   <arg direction="in" type="s"/><arg direction="in" type="u"/>
   <arg direction="in" type="s"/><arg direction="in" type="s"/>
   <arg direction="in" type="s"/><arg direction="in" type="as"/>
   <arg direction="in" type="a{sv}"/><arg direction="in" type="i"/>
   <arg direction="out" type="u"/>
  </method>
  <method name="CloseNotification"><arg direction="in" type="u"/></method>
  <signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
  <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
 </interface>
</node>
"""


def _command(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _copy_text(value):
    try:
        subprocess.run(["wl-copy"], input=value, text=True, timeout=3, check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _run(args):
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def _config():
    path = os.path.join(CONF, "config.toml")
    try:
        with open(path, "rb") as stream:
            data = tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError):
        data = {}
    services_path = os.path.join(CONF, "services.toml")
    try:
        with open(services_path, "rb") as stream:
            data["services"] = tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError):
        data["services"] = {}
    return data


class NotificationDaemon:
    """Small freedesktop notification server on the user's session bus."""
    def __init__(self, manager):
        self.manager = manager
        self.connection = None
        self.registration = 0
        self.next_id = 1
        self.windows = {}
        self.timers = {}
        self.node = Gio.DBusNodeInfo.new_for_xml(NOTIFY_XML)

    def start(self):
        try:
            self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            reply = self.connection.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "RequestName",
                GLib.Variant("(su)", ("org.freedesktop.Notifications", 0)),
                GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 3000, None)
            if reply.unpack()[0] not in (1, 4):
                print("mfutils: another notification daemon owns org.freedesktop.Notifications")
                return False
            self.registration = self.connection.register_object(
                "/org/freedesktop/Notifications", self.node.interfaces[0],
                self.method_call, None, None)
            return True
        except Exception as e:
            print(f"mfutils: notification service unavailable: {e}")
            return False

    def method_call(self, connection, sender, path, interface, method, params, invocation, data):
        if method == "GetCapabilities":
            invocation.return_value(GLib.Variant("(as)", (["body"],)))
        elif method == "GetServerInformation":
            invocation.return_value(GLib.Variant("(ssss)", ("mfutils", "mfutils", "1.0", "1.2")))
        elif method == "Notify":
            app, replaces, icon, summary, body, actions, hints, timeout = params.unpack()
            nid = int(replaces) if replaces and int(replaces) in self.windows else self.next_id
            if nid == self.next_id: self.next_id += 1
            self.display(nid, app, summary, body, icon, timeout)
            invocation.return_value(GLib.Variant("(u)", (nid,)))
        elif method == "CloseNotification":
            (nid,) = params.unpack()
            self.close(int(nid), 3)
            invocation.return_value(GLib.Variant("()", ()))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def display(self, nid, app, summary, body, icon, timeout):
        self.close(nid, 2, emit=False)
        win = Gtk.Window(application=self.manager.app, title=summary or app or "Notification")
        opts = _config().get("services", {}).get("notifications", {})
        win.set_default_size(int(opts.get("width", 340)), -1)
        win.set_resizable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        box.set_margin_top(12); box.set_margin_bottom(12)
        box.set_margin_start(14); box.set_margin_end(14)
        head = Gtk.Label(label=summary or app or "Notification", xalign=0)
        head.add_css_class("notification-title")
        text = Gtk.Label(label=body or "", xalign=0, wrap=True)
        text.add_css_class("notification-body")
        box.append(head); box.append(text)
        win.set_child(box)
        win.add_css_class("mfutils-notification")
        LS.init_for_window(win); LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_anchor(win, LS.Edge.TOP, True); LS.set_anchor(win, LS.Edge.RIGHT, True)
        LS.set_margin(win, LS.Edge.TOP, int(opts.get("top_margin", 18)) + len(self.windows) * int(opts.get("stack_gap", 110)))
        LS.set_margin(win, LS.Edge.RIGHT, int(opts.get("right_margin", 18)))
        self.windows[nid] = win
        win.present()
        duration = int(opts.get("critical_timeout_ms", 7000)) if timeout < 0 else (timeout if timeout > 0 else int(opts.get("timeout_ms", 5000)))
        self.timers[nid] = GLib.timeout_add(duration, lambda: (self.close(nid, 1), GLib.SOURCE_REMOVE)[1])

    def close(self, nid, reason, emit=True):
        timer = self.timers.pop(nid, None)
        if timer: GLib.source_remove(timer)
        win = self.windows.pop(nid, None)
        if win: win.destroy()
        if emit and self.connection:
            try:
                self.connection.emit_signal(None, "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications", "NotificationClosed",
                    GLib.Variant("(uu)", (nid, reason)))
            except Exception: pass

    def stop(self):
        for nid in list(self.windows): self.close(nid, 2, emit=False)
        if self.connection and self.registration:
            self.connection.unregister_object(self.registration)
            self.registration = 0
        if self.connection:
            try:
                self.connection.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                    "org.freedesktop.DBus", "ReleaseName",
                    GLib.Variant("(s)", ("org.freedesktop.Notifications",)),
                    None, Gio.DBusCallFlags.NONE, 1000, None)
            except Exception: pass


class DesktopServices:
    def __init__(self, app):
        self.app = app
        self.windows = {}
        self.clipboard_items = []
        try:
            with open(HISTORY, encoding="utf-8") as f:
                self.clipboard_items = json.load(f)[:50]
        except (OSError, ValueError, TypeError): pass
        self.clipboard_last = self.clipboard_items[0] if self.clipboard_items else ""
        self.clipboard_thread = None
        self.clipboard_stop = threading.Event()
        self.notifications = NotificationDaemon(self)
        self.css_provider = None

    def start(self):
        self.apply_css()
        self.notifications.start()
        if shutil.which("wl-paste") and shutil.which("wl-copy"):
            self.clipboard_thread = threading.Thread(target=self._watch_clipboard, daemon=True)
            self.clipboard_thread.start()

    def apply_css(self):
        css = b"""
        window.mfutils-panel, window.mfutils-notification, window.mfutils-osd {
            background: alpha(#11111b, .97); color: #cdd6f4;
            border: 1px solid #45475a; border-radius: 14px;
        }
        .mfutils-panel button {
            color: #cdd6f4; background: #313244;
            border: 1px solid #45475a; border-radius: 9px; padding: 8px 12px;
        }
        .mfutils-panel button:hover { background: #45475a; }
        .mfutils-panel entry, .mfutils-panel searchentry {
            color: #cdd6f4; background: #181825;
            border: 1px solid #45475a; border-radius: 8px;
        }
        .notification-title { font-weight: bold; color: #89b4fa; }
        .notification-body { color: #cdd6f4; }
        .mfutils-osd { border-color: #89b4fa; }
        .keybind-key { color: #89b4fa; font-weight: bold; min-width: 130px; }
        """
        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(css)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)

    def stop(self):
        self.clipboard_stop.set()
        if self.css_provider:
            Gtk.StyleContext.remove_provider_for_display(self.app.get_display(), self.css_provider)
            self.css_provider = None
        self.notifications.stop()
        for win in list(self.windows.values()):
            win.destroy()
        self.windows.clear()

    def _window(self, key, title, width=440, height=360):
        old = self.windows.get(key)
        if old:
            old.present()
            return None
        win = Gtk.Window(application=self.app, title=title)
        win.set_default_size(width, height)
        win.set_resizable(True)
        win.add_css_class("mfutils-panel")
        win.connect("close-request", lambda w: (self.windows.pop(key, None), False)[1])
        self.windows[key] = win
        return win

    def osd(self, message, level="info", duration=1800):
        key = "osd"
        old = self.windows.pop(key, None)
        if old: old.destroy()
        win = Gtk.Window(application=self.app, title="mfutils OSD")
        opts = _config().get("services", {}).get("osd", {})
        win.set_default_size(int(opts.get("width", 300)), 64); win.set_resizable(False)
        win.add_css_class("mfutils-osd")
        LS.init_for_window(win); LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_anchor(win, LS.Edge.TOP, True)
        LS.set_margin(win, LS.Edge.TOP, int(_config().get("services", {}).get("osd", {}).get("top_margin", 24)))
        label = Gtk.Label(label=str(message)); label.set_margin_top(14)
        label.set_margin_bottom(14); label.set_margin_start(20); label.set_margin_end(20)
        label.add_css_class("osd-" + (level if level in ("info", "success", "warning") else "info"))
        win.set_child(label); self.windows[key] = win; win.present()
        duration = opts.get("duration_ms", duration)
        bounded = max(int(opts.get("minimum_duration_ms", 500)),
                      min(int(duration), int(opts.get("maximum_duration_ms", 10000))))
        GLib.timeout_add(bounded, lambda: (self._destroy("osd", win), GLib.SOURCE_REMOVE)[1])
        return "displayed"

    def _destroy(self, key, win):
        if self.windows.get(key) is win:
            self.windows.pop(key, None)
            win.destroy()
        return False

    def power(self):
        win = self._window("power", "Power menu", 320, 250)
        if not win: return "opened"
        cfg = _config().get("power", {})
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(16); box.set_margin_bottom(16)
        box.set_margin_start(16); box.set_margin_end(16)
        box.append(Gtk.Label(label="Power", xalign=0))
        actions = [
            ("Lock", cfg.get("lock", ["loginctl", "lock-session"])),
            ("Suspend", cfg.get("suspend", ["systemctl", "suspend"])),
            ("Log out", cfg.get("logout", [])),
            ("Reboot", cfg.get("reboot", ["systemctl", "reboot"])),
            ("Power off", cfg.get("poweroff", ["systemctl", "poweroff"])),
        ]
        for label, command in actions:
            if not command: continue
            if isinstance(command, str): command = ["/bin/sh", "-lc", command]
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, c=command: self._confirm_power(c))
            box.append(b)
        win.set_child(box); win.present()
        return "opened"

    def _confirm_power(self, command):
        if not _config().get("services", {}).get("power_menu", {}).get("confirm_actions", True):
            _run(command)
            return
        dialog = Gtk.AlertDialog(message="Run this power action?", detail="This will affect your current session or computer.")
        dialog.set_buttons(["Cancel", "Continue"]); dialog.set_cancel_button(0); dialog.set_default_button(0)
        dialog.choose(self.windows.get("power"), None,
                      lambda d, result: self._power_response(d, result, command))

    def _power_response(self, dialog, result, command):
        try:
            if dialog.choose_finish(result) == 1:
                _run(command)
        except Exception: pass

    def launcher(self):
        opts = _config().get("services", {}).get("launcher", {})
        win = self._window("launcher", "Application launcher", int(opts.get("width", 560)), int(opts.get("height", 520)))
        if not win: return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        search = Gtk.SearchEntry(placeholder_text="Search applications…")
        root.append(search)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        listing.add_css_class("launcher-list")
        scroll.set_child(listing); root.append(scroll)
        apps = []
        dirs = ["/usr/share/applications", os.path.expanduser("~/.local/share/applications")]
        for directory in dirs:
            for path in glob.glob(os.path.join(directory, "*.desktop")):
                try:
                    info = Gio.DesktopAppInfo.new_from_filename(path)
                    if not info or info.get_is_hidden() or info.get_nodisplay(): continue
                    name = info.get_display_name()
                    if not name: continue
                    row = Gtk.ListBoxRow()
                    label = Gtk.Label(label=name, xalign=0)
                    label.set_margin_top(7); label.set_margin_bottom(7)
                    label.set_margin_start(9); label.set_margin_end(9)
                    row.set_child(label); row.app_info = info; row.search_name = name.casefold()
                    listing.append(row); apps.append(row)
                except Exception: continue
        def filter_row(row):
            term = search.get_text().casefold().strip()
            row.set_visible(not term or term in row.search_name)
        search.connect("search-changed", lambda *_: [filter_row(row) for row in apps])
        def launch(_list, row):
            if row and row.app_info.launch([], None):
                win.close()
        listing.connect("row-activated", launch)
        search.connect("activate", lambda *_: launch(listing, listing.get_selected_row()))
        win.set_child(root); win.present(); search.grab_focus()
        return f"opened ({len(apps)} applications)"

    def _watch_clipboard(self):
        while not self.clipboard_stop.wait(max(1, int(_config().get("services", {}).get("clipboard", {}).get("poll_interval_seconds", 1)))):
            value = _command(["wl-paste", "--no-newline"])
            if not value or value == self.clipboard_last: continue
            self.clipboard_last = value
            max_chars = int(_config().get("services", {}).get("clipboard", {}).get("max_item_characters", 20000))
            if len(value) > max_chars: value = value[:max_chars]
            self.clipboard_items.insert(0, value)
            limit = int(_config().get("services", {}).get("clipboard", {}).get("max_items", 50))
            self.clipboard_items = self.clipboard_items[:limit]
            os.makedirs(os.path.dirname(HISTORY), exist_ok=True)
            try:
                with open(HISTORY, "w", encoding="utf-8") as f:
                    json.dump(self.clipboard_items, f, ensure_ascii=False, indent=2)
            except OSError: pass

    def clear_clipboard(self):
        self.clipboard_items.clear()
        self.clipboard_last = _command(["wl-paste", "--no-newline"])
        try: os.unlink(HISTORY)
        except FileNotFoundError: pass
        except OSError as e: return f"could not clear clipboard history: {e}"
        return "clipboard history cleared"

    def clipboard(self):
        if not shutil.which("wl-paste") or not shutil.which("wl-copy"):
            return "clipboard manager needs wl-clipboard (wl-paste and wl-copy)"
        opts = _config().get("services", {}).get("clipboard", {})
        win = self._window("clipboard", "Clipboard history", int(opts.get("width", 520)), int(opts.get("height", 460)))
        if not win: return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        search = Gtk.SearchEntry(placeholder_text="Filter clipboard history…")
        root.append(search)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        scroll.set_child(listing); root.append(scroll)
        for item in self.clipboard_items:
            row = Gtk.ListBoxRow()
            label = Gtk.Label(label=item.replace("\n", " ")[:180], xalign=0, wrap=True)
            label.set_margin_top(8); label.set_margin_bottom(8)
            label.set_margin_start(8); label.set_margin_end(8)
            row.set_child(label); row.value = item; row.search_value = item.casefold()
            listing.append(row)
        search.connect("search-changed", lambda *_: [
            row.set_visible(search.get_text().casefold() in row.search_value)
            for row in self._rows(listing)])
        def copy(_list, row):
            if row:
                _copy_text(row.value)
                win.close()
        listing.connect("row-activated", copy)
        win.set_child(root); win.present(); search.grab_focus()
        return f"opened ({len(self.clipboard_items)} saved items)"

    def _rows(self, listing):
        row = listing.get_first_child()
        while row:
            nxt = row.get_next_sibling()
            yield row
            row = nxt

    def emoji(self):
        opts = _config().get("services", {}).get("emoji", {})
        win = self._window("emoji", "Emoji picker", int(opts.get("width", 460)), int(opts.get("height", 360)))
        if not win: return "opened"
        emojis = "😀 😃 😄 😁 😆 😅 😂 🙂 🙃 😉 😊 😍 🥰 😎 🤔 🤨 😴 😭 😡 👍 👎 👋 🙌 👏 🙏 💀 ❤️ 🧡 💛 💚 💙 💜 ✨ 🔥 ⭐ 🌙 ☀️ ⚡ 🎉 🚀 💻 🐧 🦊 🐈 🍕 ☕".split()
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=int(opts.get("columns", 8)),
                           row_spacing=6, column_spacing=6)
        for value in emojis:
            button = Gtk.Button(label=value)
            button.connect("clicked", lambda _b, v=value: ( _copy_text(v), win.close()))
            grid.append(button)
        win.set_child(grid); win.present()
        return "opened"

    def keybinds(self):
        opts = _config().get("services", {}).get("keybinds", {})
        win = self._window("keybinds", "Keybind cheatsheet", int(opts.get("width", 560)), int(opts.get("height", 500)))
        if not win: return "opened"
        rows = self._read_keybinds()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        search = Gtk.SearchEntry(placeholder_text="Search keybinds…"); root.append(search)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        scroll.set_child(listing); root.append(scroll)
        for key, action in rows:
            line = Gtk.Box(spacing=18)
            k = Gtk.Label(label=key, xalign=0); k.add_css_class("keybind-key")
            a = Gtk.Label(label=action, xalign=0, wrap=True); a.set_hexpand(True)
            line.append(k); line.append(a)
            row = Gtk.ListBoxRow(); row.set_child(line)
            row.search_value = (key + " " + action).casefold()
            listing.append(row)
        search.connect("search-changed", lambda *_: [
            row.set_visible(search.get_text().casefold() in row.search_value)
            for row in self._rows(listing)])
        win.set_child(root); win.present(); search.grab_focus()
        return f"opened ({len(rows)} keybinds)"

    def _read_keybinds(self):
        candidates = [
            os.path.join(CONF, "keybinds.toml"),
            os.path.expanduser("~/.config/swindle/config.toml"),
            os.path.expanduser("~/.config/swindle/config.lua"),
            os.path.expanduser("~/.config/swindle/config.kdl"),
            os.path.expanduser("~/.config/niri/config.kdl"),
        ]
        for path in candidates:
            if not os.path.isfile(path): continue
            try:
                raw = open(path, encoding="utf-8").read()
                if path.endswith(".toml"):
                    data = tomllib.loads(raw)
                    result = []
                    for key, action in data.get("keybinds", {}).items():
                        result.append((str(key), str(action)))
                    if result: return result
                elif path.endswith(".lua"):
                    result = []
                    pattern = re.compile(r'mods\s*=\s*\{([^}]*)\}.*?key\s*=\s*"([^"]+)".*?action\s*=\s*"([^"]+)"', re.S)
                    for match in pattern.finditer(raw):
                        mods = "+".join(x.upper() if x.lower() == "logo" else x.title()
                                        for x in re.findall(r'"([^"]+)"', match.group(1)))
                        result.append(("+".join(x for x in (mods, match.group(2).upper()) if x),
                                       match.group(3)))
                    if result: return result
                else:
                    result = []
                    for line in raw.splitlines():
                        match = re.search(r'"([^"]+)"\s*\{?\s*(?:[^#]*?)(?:action|spawn|close-window|focus)[^;]*', line)
                        if match:
                            result.append((match.group(1), line.strip().lstrip("- ")))
                    if result: return result
            except (OSError, tomllib.TOMLDecodeError): pass
        return [
            ("Super + Return", "Open terminal"),
            ("Super + T", "Open terminal (if configured)"),
            ("Super + Space", "Open application launcher (bind to mfutils launcher)"),
            ("Super + V", "Clipboard history (bind to mfutils clipboard)"),
            ("Super + Shift + E", "Emoji picker (bind to mfutils emoji)"),
        ]
