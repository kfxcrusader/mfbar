"""Phase 6 desktop integration: window switcher/dock, folder stacks and reactive wallpapers."""
import json
import os
import shutil
import subprocess
import time
import tomllib
from datetime import datetime

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "mfutils")
DESKTOP_CONFIG = os.path.join(CONF, "desktop.toml")


def _read_config():
    try:
        with open(DESKTOP_CONFIG, "rb") as stream:
            return tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _capture(args, timeout=3):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _spawn(args):
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


class Phase6Services:
    """Desktop helpers with compositor-specific integrations kept behind adapters."""
    def __init__(self, app):
        self.app = app
        self.windows = {}
        self.wallpaper_timer = 0
        self.last_wallpaper = None
        self.swaybg = None

    def start(self):
        try:
            import configuration_service
            interval = int(configuration_service.load_domain("services").get("wallpaper", {}).get("check_interval_seconds", 5))
        except Exception:
            interval = 5
        self.wallpaper_timer = GLib.timeout_add_seconds(max(1, interval), self._wallpaper_tick)
        self._wallpaper_tick()

    def stop(self):
        if self.wallpaper_timer:
            GLib.source_remove(self.wallpaper_timer)
            self.wallpaper_timer = 0
        if self.swaybg and self.swaybg.poll() is None:
            self.swaybg.terminate()
            self.swaybg = None
        for win in list(self.windows.values()):
            win.destroy()
        self.windows.clear()

    def _window(self, key, title, width=520, height=480):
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

    # ---- compositor window adapters
    def list_windows(self):
        raw = _capture(["niri", "msg", "-j", "windows"])
        if raw:
            try:
                rows = json.loads(raw)
                return [{"id": str(w.get("id")), "title": w.get("title") or "Untitled",
                         "app": w.get("app_id") or "Application",
                         "workspace": str(w.get("workspace_id", "")), "backend": "niri"}
                        for w in rows if w.get("id") is not None]
            except (ValueError, TypeError):
                pass
        raw = _capture(["wmctrl", "-l"])
        if raw:
            result = []
            for line in raw.splitlines():
                parts = line.split(None, 3)
                if len(parts) == 4:
                    result.append({"id": parts[0], "title": parts[3], "app": "Window",
                                   "workspace": parts[1], "backend": "wmctrl"})
            return result
        return []

    def focus_window(self, item):
        if item.get("backend") == "niri":
            return _spawn(["niri", "msg", "action", "focus-window", "--id", item["id"]])
        if item.get("backend") == "wmctrl":
            return _spawn(["wmctrl", "-ia", item["id"]])
        return False

    def window_switcher(self):
        win = self._window("window-switcher", "Window switcher", 620, 520)
        if not win:
            return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        search = Gtk.SearchEntry(placeholder_text="Search open windows…")
        root.append(search)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        scroll.set_child(listing); root.append(scroll)
        items = self.list_windows()
        for item in items:
            label = Gtk.Label(label=f'{item["app"]}  —  {item["title"]}', xalign=0)
            label.set_margin_top(8); label.set_margin_bottom(8)
            label.set_margin_start(8); label.set_margin_end(8)
            row = Gtk.ListBoxRow(); row.set_child(label)
            row.item = item; row.search = (item["app"] + " " + item["title"]).casefold()
            listing.append(row)
        def filter_rows(*_):
            term = search.get_text().casefold().strip()
            row = listing.get_first_child()
            while row:
                row.set_visible(not term or term in row.search)
                row = row.get_next_sibling()
        def activate(_list, row):
            if row and self.focus_window(row.item):
                win.close()
        search.connect("search-changed", filter_rows)
        search.connect("activate", lambda *_: activate(listing, listing.get_selected_row()))
        listing.connect("row-activated", activate)
        win.set_child(root); win.present(); search.grab_focus()
        return f"opened ({len(items)} windows)" if items else "no supported window list found (needs niri or wmctrl)"

    def dock(self):
        # A compact window-aware dock: running windows are the primary entries.
        return self.window_switcher()

    # ---- folder stacks
    def stack(self, name):
        cfg = _read_config().get("stacks", {})
        if name not in cfg:
            available = ", ".join(sorted(cfg)) or "none configured"
            return f"unknown stack '{name}'. configured stacks: {available}"
        path = os.path.abspath(os.path.expanduser(str(cfg[name].get("path", ""))))
        if not os.path.isdir(path):
            return f"stack path does not exist: {path}"
        win = self._window("stack-" + name, f"Folder stack: {name}", 520, 500)
        if not win:
            return "opened"
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        root.append(Gtk.Label(label=path, xalign=0, ellipsize=3))
        scroll = Gtk.ScrolledWindow(vexpand=True)
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        scroll.set_child(listing); root.append(scroll)
        try:
            entries = sorted(os.scandir(path), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.casefold()))
        except OSError as exc:
            return f"cannot read stack: {exc}"
        for entry in entries:
            icon = "📁" if entry.is_dir(follow_symlinks=False) else "📄"
            row = Gtk.ListBoxRow()
            label = Gtk.Label(label=f"{icon}  {entry.name}", xalign=0)
            label.set_margin_top(8); label.set_margin_bottom(8)
            label.set_margin_start(8); label.set_margin_end(8)
            row.set_child(label); row.entry_path = entry.path
            row.is_dir = entry.is_dir(follow_symlinks=False)
            listing.append(row)
        def open_entry(_list, row):
            if not row: return
            if row.is_dir:
                _spawn(["xdg-open", row.entry_path])
            else:
                Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(row.entry_path).get_uri(), None)
            if not row.is_dir: win.close()
        listing.connect("row-activated", open_entry)
        win.set_child(root); win.present()
        return f"opened stack '{name}' ({len(entries)} items)"

    # ---- workspace and reactive wallpaper
    def _workspace(self):
        raw = _capture(["niri", "msg", "-j", "workspaces"])
        if raw:
            try:
                for workspace in json.loads(raw):
                    if workspace.get("is_focused"):
                        return str(workspace.get("id", workspace.get("name", "")))
            except (ValueError, TypeError):
                pass
        raw = _capture(["swaymsg", "-r", "-t", "get_workspaces"])
        if raw:
            try:
                for workspace in json.loads(raw):
                    if workspace.get("focused"):
                        return str(workspace.get("name", workspace.get("num", "")))
            except (ValueError, TypeError):
                pass
        return ""

    def _apply_wallpaper(self, path):
        path = os.path.abspath(os.path.expanduser(str(path)))
        if not os.path.isfile(path):
            return f"wallpaper file not found: {path}"
        if shutil.which("swww"):
            try:
                import configuration_service
                options = configuration_service.load_domain("services").get("wallpaper", {})
            except Exception:
                options = {}
            transition = str(options.get("transition_type", "fade"))
            duration = str(options.get("transition_duration_seconds", 1))
            ok = _spawn(["swww", "img", path, "--transition-type", transition,
                         "--transition-duration", duration])
        elif shutil.which("swaybg"):
            if self.swaybg and self.swaybg.poll() is None:
                self.swaybg.terminate()
            try:
                self.swaybg = subprocess.Popen(["swaybg", "-i", path, "-m", "fill"],
                                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL, start_new_session=True)
                ok = True
            except OSError:
                ok = False
        else:
            return "wallpaper needs swww or swaybg"
        if ok:
            self.last_wallpaper = path
            return f"wallpaper set: {path}"
        return "could not start wallpaper backend"

    def set_wallpaper(self, args):
        path = args.strip()
        if not path:
            return "usage: mfutils wallpaper set IMAGE"
        return self._apply_wallpaper(path)

    def wallpaper_status(self):
        cfg = _read_config().get("wallpaper", {})
        return "\n".join([
            f"active: {self.last_wallpaper or 'unknown'}",
            f"focused workspace: {self._workspace() or 'unavailable'}",
            f"default: {cfg.get('default', 'not configured')}",
            f"backend: {'swww' if shutil.which('swww') else 'swaybg' if shutil.which('swaybg') else 'missing'}",
        ])

    def _wallpaper_tick(self):
        cfg = _read_config().get("wallpaper", {})
        now = datetime.now()
        workspace = self._workspace()
        path = cfg.get("workspaces", {}).get(workspace) or cfg.get("default")
        # Time rules are ordered by their TOML order; each is [start, end, image].
        for rule in cfg.get("time_rules", []):
            try:
                start = datetime.strptime(rule["start"], "%H:%M").time()
                end = datetime.strptime(rule["end"], "%H:%M").time()
                current = now.time()
                active = start <= current < end if start <= end else current >= start or current < end
                if active:
                    path = rule["image"]
                    break
            except (KeyError, TypeError, ValueError):
                continue
        if path:
            expanded = os.path.abspath(os.path.expanduser(str(path)))
            if expanded != self.last_wallpaper:
                self._apply_wallpaper(expanded)
        return True
