"""Declarative GTK4 desktop widget runtime, editor and state inspector."""
import os
import subprocess
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk
from gi.repository import Gtk4LayerShell as LS

import widget_config


class WidgetEngine:
    def __init__(self, app, state):
        self.app, self.state = app, state
        self.windows = {}
        self.sources = []
        self.subscriptions = []
        self.provider = None
        self.editor = None
        self.inspector = None
        self.inspector_timer = 0
        self.css = None
        self.widget_css = []
        self._apply_css()

    def _apply_css(self):
        css = b"""
        window.mfutils-widget-engine { background: alpha(#11111b, .97); color: #cdd6f4; border: 1px solid #45475a; border-radius: 14px; }
        .mf4-title { color: #89b4fa; font-weight: bold; letter-spacing: 1px; }
        .mf4-muted { color: #a6adc8; }
        .mf4-value { color: #cdd6f4; font-weight: bold; }
        .mf4-widget-button button { background: #313244; color: #cdd6f4; border-radius: 8px; padding: 7px 10px; }
        .mf4-widget-button button:hover { background: #45475a; }
        .mf4-state-row { padding: 2px 0; }
        .mf4-inspector-key { color: #89b4fa; font-family: monospace; }
        textview.mf4-editor { font-family: monospace; font-size: 11pt; }
        """
        self.css = Gtk.CssProvider()
        self.css.load_from_data(css)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 3)

    def _layer_window(self, title, width, height, anchor="top-right", margin=20, monitor_index=0):
        win = Gtk.Window(application=self.app, title=title)
        win.set_default_size(width, height)
        win.set_resizable(True)
        win.add_css_class("mfutils-widget-engine")
        LS.init_for_window(win)
        monitors = Gdk.Display.get_default().get_monitors()
        if 0 <= int(monitor_index) < monitors.get_n_items():
            LS.set_monitor(win, monitors.get_item(int(monitor_index)))
        LS.set_layer(win, LS.Layer.TOP if anchor.startswith("top") else LS.Layer.BOTTOM)
        LS.set_keyboard_mode(win, LS.KeyboardMode.ON_DEMAND)
        top = anchor.startswith("top")
        left = anchor.endswith("left")
        LS.set_anchor(win, LS.Edge.TOP, top)
        LS.set_anchor(win, LS.Edge.BOTTOM, not top)
        LS.set_anchor(win, LS.Edge.LEFT, left)
        LS.set_anchor(win, LS.Edge.RIGHT, not left)
        LS.set_margin(win, LS.Edge.TOP if top else LS.Edge.BOTTOM, margin)
        LS.set_margin(win, LS.Edge.LEFT if left else LS.Edge.RIGHT, margin)
        return win

    @staticmethod
    def _display_value(value):
        if isinstance(value, dict):
            if value.get("connected"):
                return value.get("interface") or "Connected"
            if value.get("connected") is False:
                return "Offline"
            return "Unknown"
        if value is None:
            return "—"
        if isinstance(value, bool):
            return "On" if value else "Off"
        return str(value)

    @staticmethod
    def _format(pattern, value):
        try:
            return pattern.format(value)
        except (IndexError, KeyError, ValueError):
            return str(value)

    def _clear_widgets(self):
        for provider in self.widget_css:
            Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), provider)
        self.widget_css.clear()
        for sub in self.subscriptions:
            self.state.unsubscribe(sub)
        self.subscriptions.clear()
        for source in self.sources:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        self.sources.clear()
        for win in self.windows.values():
            win.destroy()
        self.windows.clear()

    def show(self):
        try:
            data = widget_config.load()
        except widget_config.WidgetConfigError as exc:
            return f"widget configuration error: {exc}"
        enabled = [(name, cfg) for name, cfg in data.get("widgets", {}).items()
                   if cfg.get("enabled", True)]
        if not enabled:
            return "no enabled widgets; run 'mfutils widget-editor' to create one"
        self._clear_widgets()
        for name, cfg in enabled:
            self._build_widget(name, cfg)
        return f"opened {len(enabled)} declarative widget(s)"

    def toggle(self):
        if self.windows:
            self._clear_widgets()
            return "widgets hidden"
        return self.show()

    def reload(self):
        was_open = bool(self.windows)
        self._clear_widgets()
        return self.show() if was_open else "widget configuration saved"

    def _build_widget(self, name, cfg):
        anchor = cfg.get("anchor", "top-right")
        win = self._layer_window(
            cfg.get("title", name), cfg.get("width", 280), cfg.get("height", 180),
            anchor, cfg.get("margin", 20), cfg.get("monitor", 0))
        win.add_css_class(f"mf4-widget-{name}")
        bg, fg = cfg.get("background"), cfg.get("foreground")
        if bg or fg:
            provider = Gtk.CssProvider()
            rules = f"window.mf4-widget-{name} {{" + (f" background-color: {bg};" if bg else "") + (f" color: {fg};" if fg else "") + " }"
            provider.load_from_data(rules.encode())
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 4)
            self.widget_css.append(provider)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=cfg.get("gap", 8))
        layout = cfg.get("layout", "vertical")
        if layout == "horizontal":
            outer.set_orientation(Gtk.Orientation.HORIZONTAL)
        elif layout == "grid":
            outer = Gtk.Grid(column_spacing=cfg.get("gap", 8), row_spacing=cfg.get("gap", 8))
        pad = cfg.get("padding", 14)
        outer.set_margin_top(pad); outer.set_margin_bottom(pad)
        outer.set_margin_start(pad); outer.set_margin_end(pad)
        title = cfg.get("title", "")
        columns = max(1, int(cfg.get("columns", 2)))
        offset = 0
        if title:
            label = Gtk.Label(label=title, xalign=0)
            label.add_css_class("mf4-title")
            if layout == "grid":
                outer.attach(label, 0, 0, columns, 1)
                offset = 1
            else:
                outer.append(label)
        for index, item in enumerate(cfg.get("items", [])):
            child = self._make_item(item)
            if child is not None:
                if layout == "grid":
                    outer.attach(child, index % columns, index // columns + offset, 1, 1)
                else:
                    outer.append(child)
        win.set_child(outer)
        self.windows[name] = win
        win.connect("close-request", lambda _w: (GLib.idle_add(self._clear_widgets), False)[1])
        win.present()

    @staticmethod
    def _set_styled_text(label, text, item):
        escaped = GLib.markup_escape_text(str(text))
        attrs = []
        if item.get("font_size"):
            attrs.append(f'size="{int(item["font_size"]) * 1000}"')
        if item.get("weight"):
            attrs.append(f'weight="{item["weight"]}"')
        if item.get("color"):
            attrs.append(f'foreground="{item["color"]}"')
        label.set_markup(f"<span {' '.join(attrs)}>{escaped}</span>" if attrs else escaped)

    def _make_item(self, item):
        kind = item.get("type", "label")
        if kind == "separator":
            return Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        if kind in ("row", "column", "grid"):
            if kind == "grid":
                container = Gtk.Grid(column_spacing=item.get("spacing", 8), row_spacing=item.get("spacing", 8))
                columns = max(1, int(item.get("columns", 2)))
                for index, child_item in enumerate(item.get("items", [])):
                    child = self._make_item(child_item)
                    if child is not None:
                        container.attach(child, index % columns, index // columns, 1, 1)
                return container
            container = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL if kind == "row" else Gtk.Orientation.VERTICAL, spacing=item.get("spacing", 8))
            for child_item in item.get("items", []):
                child = self._make_item(child_item)
                if child is not None:
                    container.append(child)
            return container
        if kind == "spacer":
            return Gtk.Box(vexpand=True)
        if kind == "label":
            label = Gtk.Label(xalign=0, wrap=True)
            def update_label():
                text = time.strftime(str(item.get("text", ""))) if item.get("strftime") else item.get("text", "")
                self._set_styled_text(label, text, item)
                return True
            update_label()
            if item.get("strftime"):
                self.sources.append(GLib.timeout_add_seconds(60, update_label))
            return label
        if kind == "clock":
            label = Gtk.Label(xalign=0)
            pattern = item.get("format", "%H:%M")
            def update_clock():
                self._set_styled_text(label, time.strftime(pattern), item)
                return True
            update_clock()
            self.sources.append(GLib.timeout_add_seconds(1, update_clock))
            return label
        if kind in ("state", "progress"):
            key = item["key"]
            value = self.state.get(key)
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if kind == "progress" else Gtk.Orientation.HORIZONTAL, spacing=5)
            row.add_css_class("mf4-state-row")
            name = item.get("label", key)
            if kind == "progress":
                heading = Gtk.Box(spacing=6)
                heading.append(Gtk.Label(label=name, xalign=0, hexpand=True))
                value_label = Gtk.Label(label=self._format(item.get("format", "{}"), self._display_value(value)))
                heading.append(value_label)
                bar = Gtk.ProgressBar()
                bar.set_show_text(False)
                minimum, maximum = item.get("min", 0), item.get("max", 100)
                def update_progress(_key, current, _version):
                    try:
                        numeric = float(current)
                        fraction = max(0.0, min(1.0, (numeric - minimum) / (maximum - minimum)))
                        bar.set_fraction(fraction)
                    except (ValueError, TypeError):
                        bar.set_fraction(0)
                    value_label.set_text(self._format(item.get("format", "{}"), self._display_value(current)))
                row.append(heading)
                row.append(bar)
            else:
                row.append(Gtk.Label(label=name, xalign=0, hexpand=True))
                value_label = Gtk.Label(label=self._format(item.get("format", "{}"), self._display_value(value)))
                value_label.add_css_class("mf4-value")
                row.append(value_label)
                def update_progress(_key, current, _version):
                    value_label.set_text(self._format(item.get("format", "{}"), self._display_value(current)))
            self.subscriptions.append(self.state.subscribe(key, update_progress, immediate=True))
            return row
        if kind == "button":
            button = Gtk.Button(label=item.get("label", "Run"))
            button.add_css_class("mf4-widget-button")
            command = item["command"]
            button.connect("clicked", lambda _b, cmd=command: subprocess.Popen(
                cmd, shell=True, start_new_session=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            return button
        return None

    def editor_window(self):
        if self.editor:
            self.editor.present()
            return "widget editor opened"
        win = Gtk.Window(application=self.app, title="mfutils Widget Editor")
        win.set_default_size(850, 650)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        heading = Gtk.Label(label="Declarative Widget Editor", xalign=0)
        heading.add_css_class("mf4-title")
        root.append(heading)
        note = Gtk.Label(label="Edit widgets.toml below. Save validates the configuration and previews the configured widgets.", xalign=0, wrap=True)
        note.add_css_class("mf4-muted")
        root.append(note)
        buffer = Gtk.TextBuffer()
        try:
            with open(widget_config.WIDGETS_FILE, encoding="utf-8") as stream:
                source = stream.read()
        except FileNotFoundError:
            source = widget_config.example_text()
        buffer.set_text(source)
        view = Gtk.TextView(buffer=buffer, monospace=True, wrap_mode=Gtk.WrapMode.NONE)
        view.add_css_class("mf4-editor")
        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scroll.set_child(view)
        root.append(scroll)
        status = Gtk.Label(label="", xalign=0)
        status.add_css_class("mf4-muted")
        root.append(status)
        actions = Gtk.Box(spacing=8)
        save = Gtk.Button(label="Save and Preview")
        validate = Gtk.Button(label="Validate")
        inspect = Gtk.Button(label="Open State Inspector")
        actions.append(save); actions.append(validate); actions.append(inspect)
        root.append(actions)

        def source_text():
            return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)

        def check(_button=None, write=False):
            try:
                if write:
                    widget_config.save_text(source_text())
                    result = self.show()
                    status.set_text(result)
                else:
                    import tomllib
                    widget_config.validate(tomllib.loads(source_text()))
                    status.set_text("Configuration is valid.")
            except Exception as exc:
                status.set_text(str(exc))
        save.connect("clicked", lambda *_: check(write=True))
        validate.connect("clicked", check)
        inspect.connect("clicked", lambda *_: self.inspector_window())
        win.set_child(root)
        win.connect("close-request", lambda *_: (setattr(self, "editor", None), False)[1])
        self.editor = win
        win.present()
        return "widget editor opened"

    def inspector_window(self):
        if self.inspector:
            self.inspector.present()
            return "widget inspector opened"
        win = Gtk.Window(application=self.app, title="mfutils Widget Inspector")
        win.set_default_size(620, 560)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(12); root.set_margin_bottom(12)
        root.set_margin_start(12); root.set_margin_end(12)
        heading = Gtk.Label(label="Live State Inspector", xalign=0)
        heading.add_css_class("mf4-title")
        root.append(heading)
        search = Gtk.SearchEntry(placeholder_text="Filter state keys…")
        root.append(search)
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        listbox.set_header_func(lambda row, before: row.set_margin_bottom(3))
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(listbox)
        root.append(scroll)
        status = Gtk.Label(label="", xalign=0)
        status.add_css_class("mf4-muted")
        root.append(status)

        def refresh(*_):
            child = listbox.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                listbox.remove(child)
                child = nxt
            query = search.get_text().strip().lower()
            snapshot = self.state.snapshot()
            count = 0
            for key, value in sorted(snapshot.items()):
                if query and query not in key.lower():
                    continue
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                key_label = Gtk.Label(label=key, xalign=0, hexpand=True)
                key_label.add_css_class("mf4-inspector-key")
                value_label = Gtk.Label(label=self._display_value(value), xalign=1, wrap=True)
                value_label.add_css_class("mf4-value")
                row.append(key_label); row.append(value_label)
                listbox.append(row)
                count += 1
            status.set_text(f"{count} state value(s) · refreshed every second")
            return True
        search.connect("search-changed", refresh)
        self.inspector_timer = GLib.timeout_add_seconds(1, refresh)
        win.connect("close-request", lambda *_: self._close_inspector())
        win.set_child(root)
        self.inspector = win
        refresh()
        win.present()
        return "widget inspector opened"

    def _close_inspector(self):
        if self.inspector_timer:
            GLib.source_remove(self.inspector_timer)
            self.inspector_timer = 0
        self.inspector = None
        return False

    def stop(self):
        self._clear_widgets()
        if self.inspector_timer:
            GLib.source_remove(self.inspector_timer)
            self.inspector_timer = 0
        for win in (self.editor, self.inspector):
            if win:
                win.destroy()
        self.editor = self.inspector = None
        if self.css:
            Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.css)
            self.css = None
