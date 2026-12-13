"""mfutils settings menu. Every change is saved to settings.toml (layered over config.toml)
and the running bar is told to reload."""
import sys
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

import config, ipc
from schema import BUILTIN_MODULES, MODULE_OPTIONS, PAGES, SIDES

def hex_to_rgba(s):
    s = (s or "#000000").lstrip("#"); s += "ff" if len(s) == 6 else ""
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = (int(s[i:i + 2], 16) / 255 for i in (0, 2, 4, 6))
    return c

def rgba_to_hex(c):
    return "#%02x%02x%02x%02x" % tuple(round(v * 255) for v in (c.red, c.green, c.blue, c.alpha))

def scrolled(child):
    return Gtk.ScrolledWindow(child=child, hexpand=True, vexpand=True)

def pad(box, n=12):
    box.set_margin_top(n); box.set_margin_bottom(n); box.set_margin_start(n); box.set_margin_end(n)
    return box

class Settings(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.mfutils.settings")
        self.store, self.save_id = config.Store(), 0

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="mfutils settings", default_width=780, default_height=600)
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, hexpand=True, vexpand=True)
        for page in PAGES:
            lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE); lb.add_css_class("boxed-list")
            for o in page["options"]: lb.append(self.row(o))
            stack.add_titled(scrolled(pad(self.wrap(lb))), page["id"], page["title"])
        stack.add_titled(self.modules_page(), "modules", "Modules")
        self.status = pad(Gtk.Label(xalign=0), 8)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True); right.append(stack); right.append(self.status)
        main = Gtk.Box(); main.append(Gtk.StackSidebar(stack=stack)); main.append(Gtk.Separator()); main.append(right)
        header = Gtk.HeaderBar(); reset = Gtk.Button(label="Reset all"); reset.connect("clicked", self.on_reset)
        header.pack_end(reset)
        win.set_titlebar(header); win.set_child(main)
        win.connect("close-request", self.on_close)
        win.present()

    def wrap(self, widget):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); box.append(widget); return box

    # --- building rows
    def row(self, o):
        row = pad(Gtk.Box(spacing=12), 8)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        text.append(Gtk.Label(label=o["label"], xalign=0))
        if o.get("desc"):
            d = Gtk.Label(label=o["desc"], xalign=0, wrap=True); d.add_css_class("dim-label"); text.append(d)
        row.append(text); row.append(self.control(o)); return row

    def control(self, o):
        path, kind = o["key"], o["type"]
        cur = self.store.get(path, o["default"])
        put = lambda v: self.change(path, v)
        if kind == "bool":
            w = Gtk.Switch(active=bool(cur), valign=Gtk.Align.CENTER)
            w.connect("notify::active", lambda s, _: put(s.get_active()))
        elif kind in ("int", "float"):
            step = o.get("step", 1 if kind == "int" else 0.1)
            adj = Gtk.Adjustment(value=float(cur), lower=o.get("min", 0), upper=o.get("max", 100),
                                 step_increment=step, page_increment=step * 5)
            w = Gtk.SpinButton(adjustment=adj, digits=0 if kind == "int" else 2, valign=Gtk.Align.CENTER)
            w.connect("value-changed", lambda s: put(int(s.get_value()) if kind == "int" else round(s.get_value(), 3)))
        elif kind == "choice":
            w = Gtk.DropDown.new_from_strings(o["choices"]); w.set_valign(Gtk.Align.CENTER)
            if cur in o["choices"]: w.set_selected(o["choices"].index(cur))
            w.connect("notify::selected", lambda d, _: put(o["choices"][d.get_selected()]))
        elif kind == "color":
            w = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=True), valign=Gtk.Align.CENTER)
            w.set_rgba(hex_to_rgba(str(cur)))
            w.connect("notify::rgba", lambda b, _: put(rgba_to_hex(b.get_rgba())))
        else:
            w = Gtk.Entry(text=str(cur), width_chars=22, valign=Gtk.Align.CENTER)
            w.connect("changed", lambda e: put(e.get_text()))
        return w

    # --- modules page
    def modules_page(self):
        m = self.store.merged; layout, mods = m.get("layout", {}), m.get("modules", {})
        kids = {k for c in mods.values() if c.get("type") == "combo" for k in c.get("modules", [])}
        names = [n for s in ("left", "center", "right") for n in layout.get(s, [])]
        names += [n for n in list(mods) + BUILTIN_MODULES if n not in names]
        page = pad(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10))
        page.append(Gtk.Label(label="Choose where each module sits. Order inside a side follows config.toml.", xalign=0, wrap=True))
        for n in (n for n in names if n not in kids):
            page.append(self.module_card(n, layout))
        if kids:
            note = Gtk.Label(label="Parts of a combo strip (edit in config.toml): " + ", ".join(sorted(kids)), xalign=0, wrap=True)
            note.add_css_class("dim-label"); page.append(note)
        return scrolled(page)

    def module_card(self, name, layout):
        cur = next((s for s in ("left", "center", "right") if name in layout.get(s, [])), "off")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = pad(Gtk.Box(spacing=12), 8)
        head.append(Gtk.Label(label=name, xalign=0, hexpand=True))
        dd = Gtk.DropDown.new_from_strings(SIDES); dd.set_selected(SIDES.index(cur))
        dd.connect("notify::selected", lambda d, _: self.place(name, SIDES[d.get_selected()]))
        head.append(dd); box.append(head)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for o in MODULE_OPTIONS: inner.append(self.row({**o, "key": f"modules.{name}.{o['key']}"}))
        box.append(Gtk.Expander(label="options", child=inner, margin_start=12, margin_bottom=8))
        return Gtk.Frame(child=box)

    def place(self, name, side):
        lay = {s: list(self.store.get(f"layout.{s}", [])) for s in ("left", "center", "right")}
        for lst in lay.values():
            if name in lst: lst.remove(name)
        if side != "off": lay[side].append(name)
        for s, lst in lay.items(): self.store.set(f"layout.{s}", lst)
        self.schedule()

    # --- saving (debounced so dragging a slider doesn't reload the bar 50 times)
    def change(self, path, value):
        self.store.set(path, value); self.schedule()

    def schedule(self):
        if self.save_id: GLib.source_remove(self.save_id)
        self.status.set_text("Unsaved changes...")
        self.save_id = GLib.timeout_add(700, self.tick)

    def tick(self):
        self.save_id = 0; self.flush(); return False

    def flush(self):
        self.store.save()
        try: ipc.send("reload"); self.status.set_text("Saved. Changes applied to the running bar.")
        except OSError: self.status.set_text("Saved. mfutils isn't running; start it to see the changes.")

    def on_close(self, _win):
        if self.save_id: GLib.source_remove(self.save_id); self.save_id = 0; self.flush()
        return False

    def on_reset(self, _btn):
        self.store.reset(); self.flush(); self.status.set_text("Everything reset. Close and reopen this window.")

def run_settings():
    sys.exit(Settings().run([sys.argv[0]]))
