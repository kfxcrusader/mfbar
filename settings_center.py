"""Unified GTK4 settings application for all mfutils configuration domains."""
from __future__ import annotations

import copy
import json
import sys
import tomllib

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

import configuration_service as store
import config
import ipc


def _flatten(mapping, prefix=()):
    rows = []
    for key, value in mapping.items():
        path = prefix + (str(key),)
        if isinstance(value, dict):
            rows.extend(_flatten(value, path))
        else:
            rows.append((path, value))
    return rows


def _set_path(mapping, path, value):
    node = mapping
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value


def _get_path(mapping, path):
    node = mapping
    for key in path:
        node = node[key]
    return node


class SettingsCenter(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.mfutils.settings-center")
        self.window = None
        self.current = "overview"
        self.domain_data = {}
        self.domain_text = {}
        self.page_box = None
        self.status = None
        self.search = None
        self.nav_rows = {}
        self.field_rows = {}
        self.invalid_fields = set()

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="mfutils Settings")
        self.window.set_default_size(1120, 760)
        self.window.set_resizable(True)
        self.window.add_css_class("mfutils-settings")
        self._install_css()

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sidebar.set_size_request(230, -1)
        sidebar.set_margin_top(18); sidebar.set_margin_bottom(18)
        sidebar.set_margin_start(14); sidebar.set_margin_end(12)
        brand = Gtk.Label(label="mfutils", xalign=0)
        brand.add_css_class("settings-brand")
        sidebar.append(brand)
        sub = Gtk.Label(label="SETTINGS CENTER", xalign=0)
        sub.add_css_class("settings-muted")
        sidebar.append(sub)
        self.search = Gtk.SearchEntry(placeholder_text="Search settings…")
        self.search.connect("search-changed", self._filter_navigation)
        sidebar.append(self.search)
        nav_scroll = Gtk.ScrolledWindow(vexpand=True)
        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for group, ids in store.NAV_GROUPS:
            heading = Gtk.Label(label=group.upper(), xalign=0)
            heading.add_css_class("settings-group")
            nav.append(heading)
            for domain in ids:
                title = ("Overview" if domain == "overview" else
                         "Profiles & backup" if domain == "profiles" else
                         "Desktop tools" if domain == "tools" else store.DOMAIN_REGISTRY[domain][0])
                button = Gtk.Button(label=title, has_frame=False, halign=Gtk.Align.FILL)
                button.add_css_class("settings-nav")
                button.connect("clicked", lambda _b, d=domain: self.show_page(d))
                self.nav_rows[domain] = button
                nav.append(button)
        nav_scroll.set_child(nav)
        sidebar.append(nav_scroll)
        footer = Gtk.Label(label="TOML-backed · Safe saves · Backups", xalign=0, wrap=True)
        footer.add_css_class("settings-muted")
        sidebar.append(footer)
        root.append(sidebar)
        root.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True, vexpand=True)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.set_margin_top(16); header.set_margin_bottom(12)
        header.set_margin_start(22); header.set_margin_end(22)
        self.page_title = Gtk.Label(label="Overview", xalign=0, hexpand=True)
        self.page_title.add_css_class("settings-title")
        header.append(self.page_title)
        self.save_button = Gtk.Button(label="Save changes")
        self.save_button.add_css_class("suggested-action")
        self.save_button.connect("clicked", self.save_current)
        header.append(self.save_button)
        content.append(header)
        content.append(Gtk.Separator())
        self.page_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.page_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.page_box.set_margin_top(20); self.page_box.set_margin_bottom(24)
        self.page_box.set_margin_start(22); self.page_box.set_margin_end(22)
        self.page_scroll.set_child(self.page_box)
        content.append(self.page_scroll)
        self.status = Gtk.Label(label="Ready", xalign=0)
        self.status.set_margin_start(22); self.status.set_margin_end(22)
        self.status.set_margin_top(8); self.status.set_margin_bottom(10)
        self.status.add_css_class("settings-muted")
        content.append(Gtk.Separator())
        content.append(self.status)
        root.append(content)
        self.window.set_child(root)
        self.window.present()
        self.show_page("overview")

    def _install_css(self):
        css = Gtk.CssProvider()
        css.load_from_data(b"""
        window.mfutils-settings { background: #11111b; color: #cdd6f4; }
        .settings-brand { font-size: 25px; font-weight: 800; color: #cdd6f4; }
        .settings-title { font-size: 23px; font-weight: 700; }
        .settings-group { color: #89b4fa; font-size: 10px; font-weight: 800; margin-top: 14px; }
        .settings-muted { color: #a6adc8; font-size: 11px; }
        .settings-nav { color: #cdd6f4; background: transparent; border-radius: 8px; padding: 8px 10px; text-align: left; }
        .settings-nav:hover, .settings-nav:checked { background: #313244; }
        .settings-card { background: #181825; border: 1px solid #313244; border-radius: 12px; padding: 14px; }
        .settings-section { font-size: 15px; font-weight: 700; }
        .settings-field { padding: 9px 0; border-bottom: 1px solid #242436; }
        entry, textview, spinbutton, dropdown { background: #181825; color: #cdd6f4; }
        button { border-radius: 8px; }
        """)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 5)
        self.css_provider = css

    def _clear_page(self):
        child = self.page_box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.page_box.remove(child)
            child = nxt

    def show_page(self, domain):
        self.current = domain
        self._clear_page()
        title = ("Overview" if domain == "overview" else
                 "Profiles & backup" if domain == "profiles" else
                 "Desktop tools" if domain == "tools" else store.DOMAIN_REGISTRY[domain][0])
        self.page_title.set_text(title)
        self.save_button.set_visible(domain not in ("overview", "profiles", "tools"))
        for key, button in self.nav_rows.items():
            button.add_css_class("active") if key == domain else button.remove_css_class("active")
        if domain == "overview":
            self._overview()
            return
        if domain == "profiles":
            self._profiles_page()
            return
        if domain == "tools":
            self._tools_page()
            return
        self._domain_page(domain)

    def _card(self, title, description=None):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("settings-card")
        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("settings-section")
        card.append(heading)
        if description:
            label = Gtk.Label(label=description, xalign=0, wrap=True)
            label.add_css_class("settings-muted")
            card.append(label)
        return card

    def _overview(self):
        intro = self._card("Everything in one place",
            "Configure mfutils without hunting through separate applications and files. Choose a section on the left to edit it.")
        self.page_box.append(intro)
        domains = store.available_domains()
        for item in domains:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.append(Gtk.Label(label=item["title"], xalign=0, hexpand=True))
            status = Gtk.Label(label="Configured" if item["exists"] else "Not created")
            status.add_css_class("settings-muted")
            row.append(status)
            open_btn = Gtk.Button(label="Configure")
            open_btn.connect("clicked", lambda _b, d=item["id"]: self.show_page(d))
            row.append(open_btn)
            intro.append(row)
        info = self._card("How changes are saved",
            "Each section keeps its existing TOML file for compatibility. Changes are validated before saving, and the previous file is backed up automatically. Advanced users can still edit TOML directly.")
        self.page_box.append(info)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, command in (("Control Center", "control"), ("Screen Tools", "screen-tools"),
                               ("Widget Editor", "widget-editor"), ("Media", "media"),
                               ("Power Menu", "power")):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _b, cmd=command: self._launch_runtime(cmd))
            actions.append(button)
        info.append(actions)
        backup = Gtk.Button(label="Create full configuration backup", halign=Gtk.Align.START)
        backup.connect("clicked", self._backup_all)
        info.append(backup)

    def _profiles_page(self):
        intro = self._card("Profiles",
            "A profile captures your complete mfutils setup, including bars, widgets, wallpapers, gestures, service preferences and CSS.")
        self.page_box.append(intro)
        name_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_entry = Gtk.Entry(placeholder_text="New profile name", hexpand=True)
        save = Gtk.Button(label="Save current setup")
        save.connect("clicked", lambda *_: self._save_profile(name_entry.get_text()))
        name_row.append(name_entry); name_row.append(save)
        intro.append(name_row)

        names = config.list_profiles()
        profiles = self._card("Saved profiles", "Activating a profile first backs up the configuration it replaces.")
        self.page_box.append(profiles)
        if names:
            picker = Gtk.DropDown.new_from_strings(names)
            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            activate = Gtk.Button(label="Activate profile")
            activate.connect("clicked", lambda *_: self._activate_profile(names[picker.get_selected()])
                           if picker.get_selected() < len(names) else None)
            delete = Gtk.Button(label="Delete profile")
            delete.connect("clicked", lambda *_: self._delete_profile(names[picker.get_selected()])
                         if picker.get_selected() < len(names) else None)
            actions.append(picker); actions.append(activate); actions.append(delete)
            profiles.append(actions)
        else:
            empty = Gtk.Label(label="No saved profiles yet.", xalign=0)
            empty.add_css_class("settings-muted")
            profiles.append(empty)

        backups = self._card("Configuration backups", "Backups are stored locally under ~/.local/state/mfutils/config-backups.")
        self.page_box.append(backups)
        backup_button = Gtk.Button(label="Create full backup", halign=Gtk.Align.START)
        backup_button.connect("clicked", self._backup_all)
        backups.append(backup_button)
        snapshots = sorted((p.name for p in store.BACKUPS.iterdir() if p.is_dir()), reverse=True) if store.BACKUPS.exists() else []
        if snapshots:
            picker = Gtk.DropDown.new_from_strings(snapshots)
            restore = Gtk.Button(label="Restore selected backup")
            restore.connect("clicked", lambda *_: self._restore_snapshot(snapshots[picker.get_selected()])
                            if picker.get_selected() < len(snapshots) else None)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.append(picker); row.append(restore)
            backups.append(row)
        else:
            empty = Gtk.Label(label="No backups have been created yet.", xalign=0)
            empty.add_css_class("settings-muted")
            backups.append(empty)

    def _save_profile(self, name):
        result = config.save_profile(name)
        self.status.set_text(result)
        self.show_page("profiles")

    def _activate_profile(self, name):
        result = config.use_profile(name)
        self.status.set_text(result)
        if not result.startswith("error:"):
            try:
                reply = ipc.send("reload", 0.8)
                self.status.set_text(result + " · " + reply)
            except OSError:
                self.status.set_text(result + " · Restart mfutils to apply the active bar configuration.")
        self.show_page("profiles")

    def _delete_profile(self, name):
        self.status.set_text(config.delete_profile(name))
        self.show_page("profiles")

    def _restore_snapshot(self, name):
        try:
            result = store.restore_snapshot(name)
            self.status.set_text(result)
            try:
                self.status.set_text(result + " · " + ipc.send("reload", 0.8))
            except OSError:
                self.status.set_text(result + " · Restart mfutils to apply runtime changes.")
        except Exception as exc:
            self.status.set_text(f"Could not restore backup: {exc}")
        self.show_page("profiles")

    def _domain_page(self, domain):
        title, description, filename, kind = store.DOMAIN_REGISTRY[domain]
        path = store.domain_path(domain)
        raw = store.read_domain(domain)
        self.domain_text[domain] = raw
        if kind == "css":
            card = self._card("Custom CSS", description + " This editor writes style.css directly.")
            view = Gtk.TextView(wrap_mode=Gtk.WrapMode.NONE, monospace=True)
            view.get_buffer().set_text(raw)
            view.set_size_request(-1, 460)
            scroll = Gtk.ScrolledWindow(min_content_height=460, vexpand=True)
            scroll.set_child(view)
            card.append(scroll)
            self.domain_data[domain] = ("css", view)
            self.page_box.append(card)
            return

        try:
            data = store.validate_domain(domain, raw)
        except Exception as exc:
            data = {}
            warning = self._card("Configuration needs attention", str(exc) + " Use Advanced TOML to repair the file.")
            self.page_box.append(warning)
        self.domain_data[domain] = ("toml", copy.deepcopy(data))
        self.field_rows[domain] = []
        card = self._card(title, description + f" File: {path}. Saving the visual form rewrites this file; comments are not retained, and a backup is made first.")
        if not data:
            empty = Gtk.Label(label="This file is empty or has not been created yet.", xalign=0)
            empty.add_css_class("settings-muted")
            card.append(empty)
        for key_path, value in _flatten(data):
            if domain == "bar" and key_path[:1] == ("layout",):
                continue
            card.append(self._field(domain, key_path, value))
        self.page_box.append(card)
        if domain == "bar":
            self.page_box.append(self._module_placement_card(data))
        if domain == "widgets":
            edit = Gtk.Button(label="Open visual widget editor", halign=Gtk.Align.START)
            edit.connect("clicked", lambda *_: self._launch_runtime("widget-editor"))
            self.page_box.append(edit)
        elif domain == "desktop":
            wallpaper = Gtk.Button(label="Open wallpaper status", halign=Gtk.Align.START)
            wallpaper.connect("clicked", lambda *_: self._launch_runtime("wallpaper status"))
            self.page_box.append(wallpaper)

        advanced = Gtk.Expander(label="Advanced TOML editor")
        advanced_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hint = Gtk.Label(label="Direct editing is intended for advanced users. Saving this editor replaces the visual form for this section. TOML comments and formatting may be normalized when saving.", xalign=0, wrap=True)
        hint.add_css_class("settings-muted")
        advanced_box.append(hint)
        raw_view = Gtk.TextView(wrap_mode=Gtk.WrapMode.NONE, monospace=True)
        raw_view.get_buffer().set_text(raw)
        raw_view.set_size_request(-1, 320)
        raw_scroll = Gtk.ScrolledWindow(min_content_height=320)
        raw_scroll.set_child(raw_view)
        advanced_box.append(raw_scroll)
        advanced_save = Gtk.Button(label="Validate and save TOML", halign=Gtk.Align.START)
        advanced_save.connect("clicked", lambda _b, d=domain, v=raw_view: self._save_advanced(d, v))
        advanced_box.append(advanced_save)
        advanced.set_child(advanced_box)
        self.page_box.append(advanced)


    def _tools_page(self):
        intro = self._card(
            "Desktop controls",
            "Run common mfutils actions directly from Settings Center. These controls communicate with the running mfutils service; no separate utility window is required."
        )
        self.page_box.append(intro)

        capture = self._card("Screenshots & recording", "Screenshots use grim/slurp. Recording uses wf-recorder when installed.")
        self.page_box.append(capture)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, command in (("Screenshot", "screenshot"), ("Select region", "screenshot region"),
                               ("Start recording", "record start"), ("Stop recording", "record stop")):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _b, cmd=command: self._run_tool(cmd))
            row.append(button)
        capture.append(row)

        display = self._card("Displays & brightness", "Inspect connected outputs and adjust a backlight without opening Screen Tools.")
        self.page_box.append(display)
        display_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        refresh = Gtk.Button(label="Refresh displays")
        refresh.connect("clicked", lambda *_: self._run_tool("displays"))
        display_row.append(refresh)
        display_entry = Gtk.Entry(placeholder_text="Brightness percentage (0–100)", width_chars=24)
        display_row.append(display_entry)
        apply_brightness = Gtk.Button(label="Set brightness")
        apply_brightness.connect("clicked", lambda *_: self._run_tool("brightness set " + display_entry.get_text().strip()))
        display_row.append(apply_brightness)
        display.append(display_row)

        desktop = self._card("Desktop actions", "Wallpaper, night light, media, lock and system controls.")
        self.page_box.append(desktop)
        wallpaper_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        wallpaper_entry = Gtk.Entry(placeholder_text="Wallpaper image path", hexpand=True)
        wallpaper_row.append(wallpaper_entry)
        set_wallpaper = Gtk.Button(label="Set wallpaper")
        set_wallpaper.connect("clicked", lambda *_: self._run_tool("wallpaper set " + wallpaper_entry.get_text().strip())
                              if wallpaper_entry.get_text().strip() else self.status.set_text("Enter a wallpaper path first."))
        wallpaper_row.append(set_wallpaper)
        status_wallpaper = Gtk.Button(label="Wallpaper status")
        status_wallpaper.connect("clicked", lambda *_: self._run_tool("wallpaper status"))
        wallpaper_row.append(status_wallpaper)
        desktop.append(wallpaper_row)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, command in (("Night light", "nightlight toggle"), ("Control Center", "control"),
                               ("Media controls", "media"), ("Lock session", "lock"),
                               ("Power menu", "power"), ("Advanced Screen Tools", "screen-tools")):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _b, cmd=command: self._run_tool(cmd))
            action_row.append(button)
        desktop.append(action_row)

        note = self._card("More advanced controls", "Display modes, ICC profiles, touchpad gesture bindings and detailed screen recording options remain available in Advanced Screen Tools. Their existing CLI commands continue to work.")
        self.page_box.append(note)

    def _run_tool(self, command):
        try:
            result = ipc.send(command, 1.5)
            self.status.set_text(result or "Command sent.")
        except OSError:
            self.status.set_text("mfutils is not running. Start mfutils first, then retry.")

    def _field(self, domain, path, value):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.add_css_class("settings-field")
        row.search_text = (" ".join(path) + " " + ".".join(path)).casefold()
        self.field_rows.setdefault(domain, []).append(row)
        label = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        label.append(Gtk.Label(label=" · ".join(path).replace("_", " ").title(), xalign=0))
        label.append(Gtk.Label(label=".".join(path), xalign=0))
        row.append(label)
        data = self.domain_data[domain][1]
        if isinstance(value, bool):
            control = Gtk.Switch(active=value, valign=Gtk.Align.CENTER)
            control.connect("notify::active", lambda s, _p, d=data, p=path: _set_path(d, p, s.get_active()))
        elif isinstance(value, int) and not isinstance(value, bool):
            adj = Gtk.Adjustment(value=value, lower=-1000000, upper=1000000, step_increment=1, page_increment=10)
            control = Gtk.SpinButton(adjustment=adj, digits=0, valign=Gtk.Align.CENTER)
            control.connect("value-changed", lambda s, d=data, p=path: _set_path(d, p, int(s.get_value())))
        elif isinstance(value, float):
            adj = Gtk.Adjustment(value=value, lower=-1000000, upper=1000000, step_increment=0.1, page_increment=1)
            control = Gtk.SpinButton(adjustment=adj, digits=2, valign=Gtk.Align.CENTER)
            control.connect("value-changed", lambda s, d=data, p=path: _set_path(d, p, round(s.get_value(), 4)))
        elif isinstance(value, str):
            control = Gtk.Entry(text=value, width_chars=32, valign=Gtk.Align.CENTER)
            control.connect("changed", lambda s, d=data, p=path: _set_path(d, p, s.get_text()))
        else:
            control = Gtk.Entry(text=json.dumps(value, ensure_ascii=False), width_chars=32, valign=Gtk.Align.CENTER)
            control.set_tooltip_text("Advanced value shown as JSON. For complex TOML structures, use the Advanced TOML editor.")
            def update(entry, d=data, p=path):
                try:
                    _set_path(d, p, json.loads(entry.get_text()))
                    entry.remove_css_class("error")
                    self.invalid_fields.discard(id(entry))
                except json.JSONDecodeError:
                    entry.add_css_class("error")
                    self.invalid_fields.add(id(entry))
            control.connect("changed", update)
        control.set_size_request(240, -1)
        row.append(control)
        return row

    def save_current(self, *_):
        domain = self.current
        if domain == "overview":
            return
        kind, value = self.domain_data.get(domain, (None, None))
        if self.invalid_fields:
            self.status.set_text("Fix the highlighted JSON values before saving.")
            return
        try:
            if kind == "css":
                text = value.get_buffer().get_text(value.get_buffer().get_start_iter(), value.get_buffer().get_end_iter(), True)
            else:
                text = store.dump_toml(value)
            result = store.save_domain(domain, text)
            self.domain_text[domain] = text
            self.status.set_text(result + " · Backup created.")
            self._apply(domain)
        except Exception as exc:
            self.status.set_text(f"Could not save: {exc}")

    def _save_advanced(self, domain, view):
        buffer = view.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)
        try:
            store.save_domain(domain, text)
            self.status.set_text("TOML validated and saved. Backup created.")
            self.show_page(domain)
            self._apply(domain)
        except Exception as exc:
            self.status.set_text(f"Validation failed; original file was not changed: {exc}")

    def _apply(self, domain):
        if domain in ("bar", "bar_overrides"):
            try:
                reply = ipc.send("reload", 0.8)
                self.status.set_text(self.status.get_text() + " · " + reply)
            except OSError:
                self.status.set_text(self.status.get_text() + " · Start mfutils to apply runtime changes.")

    def _launch_runtime(self, command):
        try:
            result = ipc.send(command, 0.8)
            self.status.set_text(result)
        except OSError:
            self.status.set_text("mfutils is not running. Start the desktop service first, then retry.")

    def _backup_all(self, *_):
        try:
            path = store.backup_all()
            self.status.set_text(f"Full backup created: {path}")
        except Exception as exc:
            self.status.set_text(f"Backup failed: {exc}")

    def _filter_navigation(self, *_):
        query = self.search.get_text().strip().casefold()
        for domain, button in self.nav_rows.items():
            title = ("Overview" if domain == "overview" else
                     "Profiles & backup" if domain == "profiles" else
                     "Desktop tools" if domain == "tools" else store.DOMAIN_REGISTRY[domain][0])
            description = "" if domain in ("overview", "profiles", "tools") else store.DOMAIN_REGISTRY[domain][1]
            rows = self.field_rows.get(domain, [])
            matches = [row for row in rows if not query or query in getattr(row, "search_text", "")]
            for row in rows:
                row.set_visible(not query or query in getattr(row, "search_text", ""))
            indexed_match = False
            if query and domain not in ("overview", "profiles", "tools"):
                try:
                    raw = store.read_domain(domain)
                    if store.DOMAIN_REGISTRY[domain][3] == "css":
                        indexed_match = query in raw.casefold()
                    else:
                        data = store.validate_domain(domain, raw)
                        indexed = " ".join(".".join(path) for path, _value in _flatten(data)).casefold()
                        indexed_match = query in indexed
                except Exception:
                    indexed_match = False
            button.set_visible(not query or query in title.casefold() or query in description.casefold()
                               or bool(matches) or indexed_match)

    def do_shutdown(self):
        if self.css_provider:
            Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.css_provider)


def run_settings_center():
    return SettingsCenter().run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(run_settings_center())
