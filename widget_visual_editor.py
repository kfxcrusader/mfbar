"""GTK4 visual editor for declarative mfutils desktop widgets."""
import copy
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GObject, Gtk

import widget_config


PALETTE = ("label", "clock", "state", "progress", "button", "separator", "spacer", "row", "column", "grid")
DEFAULTS = {
    "label": {"type": "label", "text": "New label"},
    "clock": {"type": "clock", "format": "%H:%M"},
    "state": {"type": "state", "key": "system.cpu", "label": "CPU", "format": "{}%"},
    "progress": {"type": "progress", "key": "system.cpu", "label": "CPU", "min": 0, "max": 100},
    "button": {"type": "button", "label": "New button", "command": "mfutils control"},
    "separator": {"type": "separator"},
    "spacer": {"type": "spacer"},
    "row": {"type": "row", "spacing": 8, "items": [{"type": "label", "text": "Left"}, {"type": "label", "text": "Right"}]},
    "column": {"type": "column", "spacing": 8, "items": [{"type": "label", "text": "Top"}, {"type": "label", "text": "Bottom"}]},
    "grid": {"type": "grid", "columns": 2, "spacing": 8, "items": [{"type": "label", "text": "One"}, {"type": "label", "text": "Two"}]},
}


class WidgetVisualEditor:
    """A palette, draggable preview canvas and properties inspector."""

    def __init__(self, engine):
        self.engine = engine
        try:
            self.data = widget_config.load()
        except widget_config.WidgetConfigError:
            self.data = {"widgets": {}}
        self.widgets = copy.deepcopy(self.data.get("widgets", {}))
        if not self.widgets:
            self.widgets["my_widget"] = {
                "title": "MY WIDGET", "anchor": "top-right", "width": 280,
                "padding": 14, "gap": 8, "items": [],
            }
        self.current_name = next(iter(self.widgets))
        self.selected_index = None
        self._building = False
        self.window = Gtk.Window(application=engine.app, title="mfutils Visual Widget Editor")
        self.window.set_default_size(1180, 760)
        self.window.set_resizable(True)
        self.window.add_css_class("mfutils-widget-engine")
        self._install_css()
        self._build()
        self.refresh_all()
        self.window.connect("close-request", self._on_close)

    def _install_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(b"""
        .visual-editor { background: #11111b; color: #cdd6f4; }
        .ve-panel { background: #181825; border: 1px solid #313244; border-radius: 12px; padding: 12px; }
        .ve-heading { color: #89b4fa; font-weight: bold; letter-spacing: 1px; }
        .ve-muted { color: #a6adc8; }
        .ve-selected { background: #313244; border: 1px solid #89b4fa; border-radius: 8px; }
        .ve-item { background: #242436; border: 1px solid #38384d; border-radius: 8px; padding: 7px; }
        .ve-canvas { background: #101018; border: 1px dashed #585875; border-radius: 12px; }
        .ve-preview { background: #242436; border: 1px solid #585875; border-radius: 12px; padding: 12px; }
        .ve-palette button { min-height: 34px; }
        entry, spinbutton, combobox { background: #242436; color: #cdd6f4; }
        """)
        display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 8)
        self.css_provider = provider

    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(14); root.set_margin_bottom(14)
        root.set_margin_start(14); root.set_margin_end(14)
        root.add_css_class("visual-editor")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = Gtk.Label(label="WIDGET STUDIO", xalign=0)
        title.add_css_class("ve-heading")
        title.set_hexpand(True)
        header.append(title)
        self.widget_picker = Gtk.ComboBoxText()
        self.widget_picker.connect("changed", self._widget_changed)
        header.append(self.widget_picker)
        add_widget = Gtk.Button(label="＋ New widget")
        add_widget.connect("clicked", self._add_widget)
        header.append(add_widget)
        delete_widget = Gtk.Button(label="Delete widget")
        delete_widget.connect("clicked", self._delete_widget)
        header.append(delete_widget)
        root.append(header)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, hexpand=True, vexpand=True)
        root.append(body)

        palette_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        palette_panel.set_size_request(160, -1)
        palette_panel.add_css_class("ve-panel")
        palette_title = Gtk.Label(label="ADD ELEMENT", xalign=0)
        palette_title.add_css_class("ve-heading")
        palette_panel.append(palette_title)
        hint = Gtk.Label(label="Choose an element to add it to the canvas.", xalign=0, wrap=True)
        hint.add_css_class("ve-muted")
        palette_panel.append(hint)
        for kind in PALETTE:
            button = Gtk.Button(label=kind.title())
            button.connect("clicked", lambda _b, value=kind: self._add_item(value))
            drag = Gtk.DragSource.new()
            drag.set_actions(Gdk.DragAction.COPY)
            drag.connect("prepare", lambda _s, _x, _y, value=kind: Gdk.ContentProvider.new_for_value("new:" + value))
            button.add_controller(drag)
            palette_panel.append(button)
        body.append(palette_panel)

        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, vexpand=True)
        center_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, vexpand=True)
        center_panel.add_css_class("ve-panel")
        canvas_heading = Gtk.Label(label="DESKTOP PREVIEW  ·  drag elements to reorder", xalign=0)
        canvas_heading.add_css_class("ve-heading")
        center_panel.append(canvas_heading)
        self.canvas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.canvas.add_css_class("ve-canvas")
        canvas_drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        canvas_drop.connect("drop", self._drop_on_canvas)
        self.canvas.add_controller(canvas_drop)
        center_panel.append(self.canvas)
        center.append(center_panel)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.move_up = Gtk.Button(label="↑ Move up")
        self.move_up.connect("clicked", lambda *_: self._move_selected(-1))
        self.move_down = Gtk.Button(label="↓ Move down")
        self.move_down.connect("clicked", lambda *_: self._move_selected(1))
        self.remove_item = Gtk.Button(label="Remove element")
        self.remove_item.connect("clicked", self._remove_selected)
        action_row.append(self.move_up); action_row.append(self.move_down); action_row.append(self.remove_item)
        center.append(action_row)
        body.append(center)

        inspector = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        inspector.set_size_request(270, -1)
        inspector.add_css_class("ve-panel")
        self.inspector_title = Gtk.Label(label="PROPERTIES", xalign=0)
        self.inspector_title.add_css_class("ve-heading")
        inspector.append(self.inspector_title)
        self.properties = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        props_scroll = Gtk.ScrolledWindow(vexpand=True)
        props_scroll.set_child(self.properties)
        inspector.append(props_scroll)
        body.append(inspector)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status = Gtk.Label(label="Changes are local until you save.", xalign=0, hexpand=True)
        self.status.add_css_class("ve-muted")
        footer.append(self.status)
        inspect = Gtk.Button(label="State inspector")
        inspect.connect("clicked", lambda *_: self.engine.inspector_window())
        footer.append(inspect)
        save = Gtk.Button(label="Save and preview")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save)
        footer.append(save)
        root.append(footer)
        self.window.set_child(root)

    def _on_close(self, *_):
        self.engine.editor = None
        Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.css_provider)
        return False

    def present(self):
        self.window.present()

    def _widget_changed(self, combo):
        if self._building:
            return
        name = combo.get_active_text()
        if name in self.widgets:
            self.current_name = name
            self.selected_index = None
            self.refresh_all()

    def _add_widget(self, *_):
        base = "widget"
        name, number = base, 2
        while name in self.widgets:
            name = f"{base}_{number}"
            number += 1
        self.widgets[name] = {"title": name.replace("_", " ").upper(), "anchor": "top-right",
                              "width": 280, "padding": 14, "gap": 8, "items": []}
        self.current_name = name
        self.selected_index = None
        self.refresh_all()

    def _delete_widget(self, *_):
        if len(self.widgets) <= 1:
            self.status.set_text("At least one widget must remain.")
            return
        self.widgets.pop(self.current_name, None)
        self.current_name = next(iter(self.widgets))
        self.selected_index = None
        self.refresh_all()

    def _add_item(self, kind):
        items = self._items()
        items.append(copy.deepcopy(DEFAULTS[kind]))
        self.selected_index = len(items) - 1
        self.refresh_all()

    def _items(self):
        return self.widgets[self.current_name].setdefault("items", [])

    def _select_item(self, index):
        self.selected_index = index
        self.refresh_all()

    def _move_selected(self, offset):
        if self.selected_index is None:
            return
        items = self._items()
        target = self.selected_index + offset
        if not 0 <= target < len(items):
            return
        items[self.selected_index], items[target] = items[target], items[self.selected_index]
        self.selected_index = target
        self.refresh_all()

    def _drop_on_canvas(self, _target, value, _x, _y):
        if isinstance(value, str) and value.startswith("new:"):
            kind = value[4:]
            if kind in DEFAULTS:
                self._add_item(kind)
                return True
        try:
            source = int(value)
        except (TypeError, ValueError):
            return False
        items = self._items()
        if not 0 <= source < len(items):
            return False
        item = items.pop(source)
        items.append(item)
        self.selected_index = len(items) - 1
        self.refresh_all()
        return True

    def _drop_item(self, source, target):
        try:
            source = int(source)
        except (TypeError, ValueError):
            return False
        items = self._items()
        if not 0 <= source < len(items) or not 0 <= target < len(items):
            return False
        item = items.pop(source)
        items.insert(target, item)
        self.selected_index = target
        self.refresh_all()
        return True

    def _remove_selected(self, *_):
        if self.selected_index is None:
            return
        items = self._items()
        items.pop(self.selected_index)
        self.selected_index = min(self.selected_index, len(items) - 1) if items else None
        self.refresh_all()

    def _preview_label(self, item):
        kind = item.get("type", "label")
        if kind == "label":
            return str(item.get("text", "Label"))
        if kind == "clock":
            import time
            return time.strftime(str(item.get("format", "%H:%M")))
        if kind in ("state", "progress"):
            key = item.get("key", "state.key")
            value = self.engine.state.get(key)
            display = self.engine._display_value(value)
            return f"{item.get('label', key)}: {display}"
        if kind == "button":
            return f"▣  {item.get('label', 'Button')}"
        if kind == "separator":
            return "──────────────"
        if kind == "spacer":
            return "↕  Spacer"
        if kind in ("row", "column", "grid"):
            return f"▤  {kind.title()} ({len(item.get('items', []))} children)"
        return kind.title()

    def _build_canvas(self):
        child = self.canvas.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.canvas.remove(child)
            child = nxt
        cfg = self.widgets[self.current_name]
        desktop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        desktop.set_margin_top(18); desktop.set_margin_bottom(18)
        desktop.set_margin_start(18); desktop.set_margin_end(18)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True)
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, valign=Gtk.Align.END)
        anchor = cfg.get("anchor", "top-right")
        preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=cfg.get("gap", 8))
        preview.set_size_request(min(int(cfg.get("width", 280)), 440), -1)
        preview.add_css_class("ve-preview")
        preview.set_halign(Gtk.Align.START if anchor.endswith("left") else Gtk.Align.END)
        preview.set_valign(Gtk.Align.START if anchor.startswith("top") else Gtk.Align.END)
        heading = Gtk.Label(label=cfg.get("title", self.current_name).upper(), xalign=0)
        heading.add_css_class("ve-heading")
        preview.append(heading)
        items = self._items()
        if not items:
            empty = Gtk.Label(label="Your widget is empty. Add an element from the left.", wrap=True)
            empty.add_css_class("ve-muted")
            preview.append(empty)
        for index, item in enumerate(items):
            selected = index == self.selected_index
            row = Gtk.Button()
            row.set_has_frame(False)
            row.add_css_class("ve-selected" if selected else "ve-item")
            label = Gtk.Label(label=self._preview_label(item), xalign=0, wrap=True)
            row.set_child(label)
            row.connect("clicked", lambda _b, i=index: self._select_item(i))
            source = Gtk.DragSource.new()
            source.set_actions(Gdk.DragAction.MOVE)
            source.connect("prepare", lambda _s, _x, _y, i=index: Gdk.ContentProvider.new_for_value(str(i)))
            row.add_controller(source)
            target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            target.connect("drop", lambda _t, value, _x, _y, i=index: self._drop_item(value, i))
            row.add_controller(target)
            preview.append(row)
        if anchor.startswith("top"):
            top.append(preview)
            desktop.append(top)
            desktop.append(Gtk.Box(vexpand=True))
            desktop.append(bottom)
        else:
            desktop.append(top)
            desktop.append(Gtk.Box(vexpand=True))
            bottom.append(preview)
            desktop.append(bottom)
        self.canvas.append(desktop)

    def _field(self, label, value, callback, placeholder=""):
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        caption = Gtk.Label(label=label, xalign=0)
        caption.add_css_class("ve-muted")
        entry = Gtk.Entry()
        entry.set_text(str(value))
        if placeholder:
            entry.set_placeholder_text(placeholder)
        entry.connect("activate", lambda e: callback(e.get_text()))
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: callback(entry.get_text()))
        entry.add_controller(focus)
        row.append(caption); row.append(entry)
        self.properties.append(row)

    def _choice(self, label, value, choices, callback):
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        caption = Gtk.Label(label=label, xalign=0)
        caption.add_css_class("ve-muted")
        combo = Gtk.ComboBoxText()
        for choice in choices:
            combo.append_text(choice)
        combo.set_active(choices.index(value) if value in choices else 0)
        combo.connect("changed", lambda c: callback(c.get_active_text()))
        row.append(caption); row.append(combo)
        self.properties.append(row)

    def _refresh_widget_picker(self):
        self._building = True
        self.widget_picker.remove_all()
        for name in self.widgets:
            self.widget_picker.append_text(name)
        self.widget_picker.set_active(list(self.widgets).index(self.current_name))
        self._building = False

    def refresh_all(self):
        self._refresh_widget_picker()
        self._build_canvas()
        self._build_properties()

    def _build_properties(self):
        child = self.properties.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.properties.remove(child)
            child = nxt
        cfg = self.widgets[self.current_name]
        heading = Gtk.Label(label="WIDGET SETTINGS", xalign=0)
        heading.add_css_class("ve-heading")
        self.properties.append(heading)
        self._field("Title", cfg.get("title", ""), lambda v: self._set_widget("title", v))
        self._choice("Screen corner", cfg.get("anchor", "top-right"),
                     ["top-left", "top-right", "bottom-left", "bottom-right"],
                     lambda v: self._set_widget("anchor", v))
        self._choice("Layout", cfg.get("layout", "vertical"),
                     ["vertical", "horizontal", "grid"], lambda v: self._set_widget("layout", v))
        for key, default in (("width", 280), ("height", 180), ("margin", 20),
                             ("padding", 14), ("gap", 8), ("columns", 2), ("monitor", 0)):
            self._field(key.title(), cfg.get(key, default), lambda v, k=key: self._set_widget_number(k, v))
        self._field("Background color", cfg.get("background", "#11111bf2"),
                    lambda v: self._set_widget("background", v))
        self._field("Text color", cfg.get("foreground", "#cdd6f4"),
                    lambda v: self._set_widget("foreground", v))
        enabled = Gtk.CheckButton(label="Widget enabled")
        enabled.set_active(bool(cfg.get("enabled", True)))
        enabled.connect("toggled", lambda c: self._set_widget("enabled", c.get_active()))
        self.properties.append(enabled)

        if self.selected_index is None:
            note = Gtk.Label(label="Select an element on the canvas to edit its properties.", wrap=True, xalign=0)
            note.add_css_class("ve-muted")
            self.properties.append(note)
            return
        item = self._items()[self.selected_index]
        heading = Gtk.Label(label=f"SELECTED: {item.get('type', 'label').upper()}", xalign=0)
        heading.add_css_class("ve-heading")
        self.properties.append(heading)
        fields = {
            "label": [("text", "Text"), ("font_size", "Font size"), ("weight", "Weight"), ("color", "Color")],
            "clock": [("format", "Time format"), ("font_size", "Font size"), ("weight", "Weight"), ("color", "Color")],
            "state": [("key", "State key"), ("label", "Label"), ("format", "Format"), ("color", "Color")],
            "progress": [("key", "State key"), ("label", "Label"), ("min", "Minimum"), ("max", "Maximum")],
            "button": [("label", "Button label"), ("command", "Command")],
            "row": [("spacing", "Spacing")],
            "column": [("spacing", "Spacing")],
            "grid": [("columns", "Columns"), ("spacing", "Spacing")],
        }.get(item.get("type", "label"), [])
        for key, label in fields:
            self._field(label, item.get(key, ""), lambda v, k=key: self._set_item(k, v))
        if item.get("type") == "label":
            toggle = Gtk.CheckButton(label="Format text as date/time")
            toggle.set_active(bool(item.get("strftime", False)))
            toggle.connect("toggled", lambda c: self._set_item("strftime", c.get_active()))
            self.properties.append(toggle)

    def _set_widget(self, key, value):
        if value == "":
            self.widgets[self.current_name].pop(key, None)
        else:
            self.widgets[self.current_name][key] = value
        self._build_canvas()

    def _set_widget_number(self, key, value):
        try:
            number = int(value)
            self.widgets[self.current_name][key] = number
            self.status.set_text("")
        except ValueError:
            self.status.set_text(f"{key} must be a whole number.")
        self._build_canvas()

    def _set_item(self, key, value):
        if self.selected_index is None:
            return
        item = self._items()[self.selected_index]
        if key in {"font_size", "min", "max", "spacing", "columns"}:
            try:
                value = int(value) if key in {"font_size", "spacing", "columns"} else float(value)
            except ValueError:
                self.status.set_text(f"{key} must be numeric.")
                return
        if key == "weight" and value not in {"normal", "bold"}:
            self.status.set_text("Weight must be normal or bold.")
            return
        if value == "":
            item.pop(key, None)
        else:
            item[key] = value
        self._build_canvas()

    def _save(self, *_):
        try:
            text = widget_config.serialize({"widgets": self.widgets})
            widget_config.save_text(text)
            result = self.engine.reload()
            self.status.set_text(f"Saved widgets.toml · {result}")
        except Exception as exc:
            self.status.set_text(f"Could not save: {exc}")
