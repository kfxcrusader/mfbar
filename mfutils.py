#!/usr/bin/env python3
"""mfutils: a hackable Wayland rice kit. Bar with bending shapes and text, marquees, dropdown trays,
settings menu and a control socket."""
import glob, importlib.util, json, math, os, signal, subprocess, sys, threading, time, tomllib
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo
from gi.repository import Gtk4LayerShell as LS
import cairo

import config, ipc
from state import StateStore
from providers import ProviderManager

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = config.CONF

def reexec():  # reload = start over with the same arguments
    os.execv(sys.executable, [sys.executable] + sys.argv)

try:
    from gi.repository import GLibUnix
    sig_add = GLibUnix.signal_add
except ImportError:
    sig_add = GLib.unix_signal_add

# ---------------------------------------------------------------- helpers
def rgba(s):
    s = s.lstrip("#"); s += "ff" if len(s) == 6 else ""
    return tuple(int(s[i:i + 2], 16) / 255 for i in (0, 2, 4, 6))

def run(cmd):  # fire and forget
    subprocess.Popen(cmd, shell=True, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def sh(cmd, timeout=5):  # capture output (call from a thread)
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""

def rrect(ctx, x, y, w, h, r):
    r = min(r, h / 2, w / 2)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0); ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi); ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()

class Bend:
    """x -> vertical offset in [-amp, amp]. Drives both the bar's edge and the text warp."""
    def __init__(self, c):
        self.kind = c.get("kind", "none")
        self.amp = float(c.get("amplitude", 0)) if self.kind != "none" else 0.0
        self.freq = c.get("frequency", 1.0)
        self.speed = c.get("speed", 0.0)
    def __call__(self, x, w, t):
        if self.kind == "arc":
            u = 2 * x / w - 1
            return self.amp * (1 - 2 * u * u)
        if self.kind == "wave":
            return self.amp * math.sin(2 * math.pi * self.freq * x / w + self.speed * t)
        return 0.0

def warped_path(ctx, layout, ox, fn):
    """Turn a Pango layout into outlines and push every point through fn(x) -> dy."""
    ctx.new_path(); PangoCairo.layout_path(ctx, layout)
    path = ctx.copy_path_flat(); ctx.new_path()
    cur = (0, 0)
    for kind, p in path:
        if kind == cairo.PATH_MOVE_TO:
            ctx.move_to(p[0], p[1] + fn(ox + p[0])); cur = p
        elif kind == cairo.PATH_LINE_TO:
            n = max(1, int(math.hypot(p[0] - cur[0], p[1] - cur[1]) / 2))  # subdivide long edges
            for i in range(1, n + 1):
                px = cur[0] + (p[0] - cur[0]) * i / n; py = cur[1] + (p[1] - cur[1]) * i / n
                ctx.line_to(px, py + fn(ox + px))
            cur = p
        elif kind == cairo.PATH_CLOSE_PATH:
            ctx.close_path()

# ---------------------------------------------------------------- modules
REGISTRY = {}
def module(name):
    def deco(cls): REGISTRY[name] = cls; return cls
    return deco

class Module:
    interval = 1.0
    event_driven = False
    def __init__(self, cfg):
        self.cfg, self.text, self.layout, self.bar, self.parent = cfg, "", None, None, None
        self.state, self.name, self.subscriptions = None, None, []
        self.pending_watches = []
        self.x = self.w = self.tw = 0
    def publish(self, key, value):
        if self.state: self.state.set(key, value)
    def watch(self, key, callback, immediate=False):
        if not self.state:
            self.pending_watches.append((key, callback, immediate))
            return None
        sub = self.state.subscribe(key, callback, immediate)
        self.subscriptions.append(sub)
        return sub
    def attach_state(self):
        if self.state:
            for key, callback, immediate in self.pending_watches:
                self.subscriptions.append(self.state.subscribe(key, callback, immediate))
        self.pending_watches.clear()
    def unwatch_all(self):
        if self.state:
            for sub in self.subscriptions: self.state.unsubscribe(sub)
        self.subscriptions.clear()
        self.pending_watches.clear()
    def update(self): pass
    def press(self, x, button): return False   # x is relative to the text's left edge; True = handled
    def wheel(self, dy): return False         # scroll hook; True = handled
    def set(self, text):  # safe to call from GLib.idle_add
        if text != self.text:
            self.text, self.layout = text, None
            if self.state and self.name:
                self.state.set(f"bars.{self.bar.name}.modules.{self.name}", text)
                self.state.set(f"modules.{self.name}", text)
            if self.parent: self.parent.render()
            da = getattr(self.bar, "da", None)   # the bar may still be under construction
            if da: da.queue_draw()
        return False
    def get_layout(self, da, font):
        if self.layout is None:
            self.layout = da.create_pango_layout(self.cfg.get("format", "{}").format(self.text))
            self.layout.set_font_description(font)
        return self.layout

@module("clock")
class Clock(Module):
    event_driven = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.clock", self.on_clock)
    def on_clock(self, key, value, version):
        self.set(time.strftime(self.cfg.get("fmt", "%a %d %b  %H:%M")))
    def update(self): pass

@module("cpu")
class Cpu(Module):
    interval = 2
    event_driven = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.cpu", self.on_cpu)
    def on_cpu(self, key, value, version):
        self.set(f"{value}%")
    def update(self): pass

@module("ram")
class Ram(Module):
    interval = 3
    event_driven = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.memory", self.on_memory)
    def on_memory(self, key, value, version):
        self.set(f"{value}%")
    def update(self): pass

@module("battery")
class Battery(Module):
    interval = 30
    event_driven = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.battery", self.on_battery)
    def on_battery(self, key, value, version):
        self.set(f"{value}%")
    def update(self): pass

@module("network")
class Network(Module):
    event_driven = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.network", self.on_network)
    def on_network(self, key, value, version):
        if value.get("connected"):
            self.set(value.get("interface", "online"))
        else:
            self.set("offline")
    def update(self): pass

@module("exec")
class Exec(Module):
    interval = 2
    def update(self):
        threading.Thread(target=lambda: GLib.idle_add(self.set, sh(self.cfg["cmd"])), daemon=True).start()

@module("combo")
class Combo(Module):
    """One long text built from several modules (listed in `modules`), joined by `separator`."""
    interval = 1
    def __init__(self, cfg):
        super().__init__(cfg); self.kids, self.seen = [], {}
    def render(self):
        parts = [k.cfg.get("format", "{}").format(k.text) for k in self.kids if k.text]
        self.set(self.cfg.get("separator", "   \u2022   ").join(parts))
    def update(self):
        now = time.monotonic()
        for k in self.kids:   # each child keeps its own refresh interval
            if now - self.seen.get(id(k), -1e9) >= k.cfg.get("interval", k.interval):
                self.seen[id(k)] = now; k.update()
        self.render()

def load_plugins():
    for d in (os.path.join(HERE, "modules"), os.path.join(CONF, "modules")):
        for f in sorted(glob.glob(d + "/*.py")):
            spec = importlib.util.spec_from_file_location(os.path.basename(f)[:-3], f)
            m = importlib.util.module_from_spec(spec)
            m.module, m.Module, m.sh, m.run, m.GLib = module, Module, sh, run, GLib
            spec.loader.exec_module(m)

# ---------------------------------------------------------------- dropdown tray
class Tray(Gtk.Window):
    def __init__(self, app, cfg, top, bottom=False, monitor=None):
        super().__init__(application=app)
        self.add_css_class("tray"); bottom and self.add_css_class("tray-up"); self.cfg, self.dyn, self.busy, self.timer = cfg, [], False, 0
        self.width = cfg.get("width", 320)
        LS.init_for_window(self); LS.set_layer(self, LS.Layer.OVERLAY); LS.set_namespace(self, "mfutils-tray")
        if monitor is not None: LS.set_monitor(self, monitor)
        edge = LS.Edge.BOTTOM if bottom else LS.Edge.TOP
        LS.set_anchor(self, edge, True); LS.set_anchor(self, LS.Edge.LEFT, True)
        LS.set_margin(self, edge, top + cfg.get("gap", 0))
        LS.set_keyboard_mode(self, LS.KeyboardMode.ON_DEMAND)
        self.rev = Gtk.Revealer(transition_type=(Gtk.RevealerTransitionType.SLIDE_UP if bottom else Gtk.RevealerTransitionType.SLIDE_DOWN),
                                transition_duration=cfg.get("duration", 220))
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.add_css_class("tray-body"); body.set_size_request(self.width, -1)
        for wc in cfg.get("widgets", []): body.append(self.make(wc))
        self.rev.set_child(body); self.set_child(self.rev)
        self.rev.connect("notify::child-revealed",
                         lambda r, _: self.hide() if not (r.get_child_revealed() or r.get_reveal_child()) else None)
        mc = Gtk.EventControllerMotion()
        mc.connect("enter", lambda *a: self.timer and (GLib.source_remove(self.timer), setattr(self, "timer", 0)))
        mc.connect("leave", self.on_leave); self.add_controller(mc)
        kc = Gtk.EventControllerKey()
        kc.connect("key-pressed", lambda c, k, *a: self.close_tray() if k == Gdk.KEY_Escape else None)
        self.add_controller(kc)

    def make(self, wc):
        t = wc.get("type", "label")
        if t == "label":
            l = Gtk.Label(label=wc.get("text", ""), xalign=0); l.add_css_class("tray-label")
            if wc.get("mono"): l.add_css_class("mono")
            self.dyn.append(("label", l, wc)); return l
        if t == "button":
            b = Gtk.Button(label=wc.get("label", "")); b.connect("clicked", lambda *_: run(wc["cmd"])); return b
        if t == "buttons":
            row = Gtk.Box(spacing=8, homogeneous=True)
            for it in wc.get("items", []):
                b = Gtk.Button(label=it["label"]); b.connect("clicked", lambda _b, c=it["cmd"]: run(c)); row.append(b)
            return row
        if t == "slider":
            row = Gtk.Box(spacing=10); row.append(Gtk.Label(label=wc.get("label", "")))
            s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, wc.get("min", 0), wc.get("max", 100), 1)
            s.set_hexpand(True)
            s.connect("value-changed", lambda s: None if self.busy else run(wc["cmd"].replace("{}", str(int(s.get_value())))))
            row.append(s); self.dyn.append(("slider", s, wc)); return row
        return Gtk.Label(label=f"unknown widget: {t}")

    def refresh(self):
        for kind, w, wc in self.dyn:
            cmd = wc.get("exec") if kind == "label" else wc.get("get")
            if cmd:
                threading.Thread(target=lambda w=w, k=kind, c=cmd: GLib.idle_add(self.apply, k, w, sh(c)), daemon=True).start()

    def apply(self, kind, w, out):
        if kind == "label": w.set_text(out)
        else:
            self.busy = True
            try: w.set_value(float(out))
            except ValueError: pass
            self.busy = False
        return False

    def open_at(self, cx, bar_w):
        LS.set_margin(self, LS.Edge.LEFT, int(max(8, min(cx - self.width / 2, bar_w - self.width - 8))))
        self.refresh(); self.present(); self.rev.set_reveal_child(True)

    def close_tray(self): self.rev.set_reveal_child(False)

    def on_leave(self, *_):
        if self.cfg.get("autoclose", True):
            self.timer = GLib.timeout_add(600, lambda: (self.close_tray(), setattr(self, "timer", 0), False)[2])

# ---------------------------------------------------------------- the bar
class Bar(Gtk.Window):
    def __init__(self, app, cfg, name="main", state=None):
        super().__init__(application=app)
        self.name, self.state, self.trays = name, state, {}
        self.add_css_class("mfutils"); self.add_css_class("pybar"); self.app = app   # "pybar" = legacy class for old style.css files
        st = self.st = cfg.get("style", {})
        self.h = st.get("height", 36)
        self.bottom = st.get("position", "top") == "bottom"
        self.font = Pango.FontDescription.from_string(st.get("font", "Sans 10"))
        bc = cfg.get("bar_bend", {}); tc = dict(cfg.get("text_bend", {}))
        if tc.pop("follow_bar", False): tc = {**bc, **tc}   # same wave/arc as the bar, own amplitude
        self.bend, self.tbend = Bend(bc), Bend(tc)
        self.amp = int(self.bend.amp); self.yoff = 2 * self.amp if self.bottom else 0; self.W = 1; self.hover = None; self.t0 = time.monotonic()
        c = lambda k, d: rgba(st.get(k, d))
        self.bg, self.bg2 = c("bg", "#11111bf2"), (rgba(st["bg2"]) if "bg2" in st else None)
        self.fg, self.border = c("fg", "#cdd6f4"), c("border", "#89b4fa")
        self.pill_bg, self.hover_bg = c("pill_bg", "#313244"), c("hover_bg", "#45475a")

        LS.init_for_window(self); LS.set_layer(self, LS.Layer.TOP); LS.set_namespace(self, f"mfutils-{name}")
        monitor_index = int(cfg.get("monitor", 0))
        monitors = Gdk.Display.get_default().get_monitors()
        self.monitor = monitors.get_item(monitor_index) if 0 <= monitor_index < monitors.get_n_items() else None
        if self.monitor is not None: LS.set_monitor(self, self.monitor)
        for e in (LS.Edge.BOTTOM if self.bottom else LS.Edge.TOP, LS.Edge.LEFT, LS.Edge.RIGHT): LS.set_anchor(self, e, True)
        self.auto_hide = bool(st.get("auto_hide", False))
        self.auto_hide_delay = max(150, int(st.get("auto_hide_delay", 900)))
        self.hide_timer = 0
        LS.set_exclusive_zone(self, 2 if self.auto_hide else self.h)

        self.sides, self.mods = {}, []
        self.timer_ids = []
        for side in ("left", "center", "right"):
            self.sides[side] = []
            for name in cfg.get("layout", {}).get(side, []):
                mc = cfg.get("modules", {}).get(name, {}); cls = REGISTRY.get(mc.get("type", name))
                if not cls: print(f"mfutils: unknown module '{name}'"); continue
                m = cls(mc); m.bar, m.state, m.name = self, state, name
                m.attach_state()
                self.sides[side].append(m); self.mods.append(m)
                if isinstance(m, Combo):
                    for kn in mc.get("modules", []):
                        kc = cfg.get("modules", {}).get(kn, {}); kcls = REGISTRY.get(kc.get("type", kn))
                        if kcls:
                            k = kcls(kc); k.bar, k.parent, k.state, k.name = self, m, state, kn
                            k.attach_state()
                            m.kids.append(k)
                        else: print(f"mfutils: unknown module '{kn}' in combo")
                m.update()
                if not m.event_driven:
                    self.timer_ids.append(GLib.timeout_add(int(mc.get("interval", m.interval) * 1000), lambda m=m: (m.update(), True)[1]))

        self.da = Gtk.DrawingArea(hexpand=True); self.da.set_content_height(self.h + 2 * self.amp)
        self.da.set_draw_func(self.draw); self.da.connect("resize", self.on_resize); self.set_child(self.da)
        if self.auto_hide: self._hide_bar()
        if self.bend.speed or self.tbend.speed or any(m.cfg.get("max_width") or m.cfg.get("always_scroll") or m.cfg.get("fill") for m in self.mods):
            self.da.add_tick_callback(lambda w, clk: (w.queue_draw(), True)[1])
        g = Gtk.GestureClick(); g.set_button(0); g.connect("pressed", self.on_click); self.da.add_controller(g)
        mo = Gtk.EventControllerMotion(); mo.connect("motion", self.on_motion)
        mo.connect("enter", self.on_enter)
        mo.connect("leave", self.on_leave); self.da.add_controller(mo)
        sc = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        sc.connect("scroll", self.on_scroll); self.da.add_controller(sc)

    def stop(self):
        """Stop module timers before this bar is replaced during a live reload."""
        for source_id in self.timer_ids:
            try: GLib.source_remove(source_id)
            except Exception: pass
        self.timer_ids.clear()
        if self.hide_timer:
            try: GLib.source_remove(self.hide_timer)
            except Exception: pass
            self.hide_timer = 0
        for m in self.mods:
            m.unwatch_all()
            if isinstance(m, Combo):
                for child in m.kids: child.unwatch_all()

    # --- input
    def hit(self, x, y):
        y -= self.yoff
        if y < 0 or y > self.h: return None
        return next((m for m in self.mods if m.w and m.x <= x <= m.x + m.w), None)
    def set_hover(self, m):
        if m is not self.hover: self.hover = m; self.da.queue_draw()
    def on_motion(self, _c, x, y): self.set_hover(self.hit(x, y))
    def on_enter(self, *_):
        if not self.auto_hide: return
        if self.hide_timer:
            GLib.source_remove(self.hide_timer); self.hide_timer = 0
        edge = LS.Edge.BOTTOM if self.bottom else LS.Edge.TOP
        LS.set_margin(self, edge, 0)
        LS.set_exclusive_zone(self, self.h)
    def on_leave(self, *_):
        self.set_hover(None)
        if self.auto_hide and not self.hide_timer:
            self.hide_timer = GLib.timeout_add(self.auto_hide_delay, self._hide_bar)
    def _hide_bar(self):
        self.hide_timer = 0
        if self.auto_hide:
            edge = LS.Edge.BOTTOM if self.bottom else LS.Edge.TOP
            LS.set_exclusive_zone(self, 2)
            LS.set_margin(self, edge, -(self.h - 2))
        return False
    def on_click(self, g, n, x, y):
        m = self.hit(x, y)
        if not m: return
        b = g.get_current_button()
        if m.press(x - m.x - m.cfg.get("padding", self.st.get("padding", 10)), b): return
        if b == 1 and m.cfg.get("tray"): self.app.toggle_tray(m.cfg["tray"], m)
        cmd = m.cfg.get({1: "on_click", 2: "on_middle", 3: "on_right"}.get(b, ""))
        if cmd: run(cmd)
    def on_scroll(self, _c, dx, dy):
        m = self.hover
        if m and m.wheel(dy): return True
        cmd = m and m.cfg.get("on_scroll_down" if dy > 0 else "on_scroll_up")
        if cmd: run(cmd)
        return bool(cmd)
    def on_resize(self, da, w, h):  # clicks below the bar's solid part fall through to windows underneath
        try: self.get_surface().set_input_region(cairo.Region(cairo.RectangleInt(0, self.yoff, w, self.h)))
        except Exception: pass

    # --- drawing
    def draw(self, da, ctx, w, h):
        t = time.monotonic() - self.t0; self.W = w; ctx.set_tolerance(0.05)
        ctx.save()
        if self.bottom: ctx.translate(0, h); ctx.scale(1, -1)   # mirror the bar shape
        self.paint_bar(ctx, w, t)
        ctx.restore()
        ctx.translate(0, self.yoff)   # content sits in the solid part
        st = self.st; ip, gap, mg = st.get("padding", 10), st.get("gap", 6), st.get("margin", 12)
        vis = {side: [m for m in mods if m.text] for side, mods in self.sides.items()}
        for mods in self.sides.values():
            for m in mods: m.w = 0
        allv = [m for ms in vis.values() for m in ms]
        for m in allv:
            m.tw = m.get_layout(da, self.font).get_pixel_size()[0]
            if m.cfg.get("fill"): continue   # sized below
            al = m.cfg.get("always_scroll", False)
            mw = m.cfg.get("max_width", 200 if al else 0); m.scroll = bool(mw) and (al or m.tw > mw)
            m.w = (mw if m.scroll else m.tw) + 2 * m.cfg.get("padding", ip)
        fills = [m for m in allv if m.cfg.get("fill")]
        if fills:   # a `fill` module stretches over whatever width the others leave free
            free = w - 2 * mg - sum(m.w for m in allv) - gap * max(0, len(allv) - 1)
            for m in fills:
                m.w = max(40, free / len(fills)); pad = m.cfg.get("padding", ip)
                m.scroll = m.cfg.get("always_scroll", False) or m.tw > m.w - 2 * pad
        left_w = sum(m.w for m in vis["left"]) + gap * max(0, len(vis["left"]) - 1)
        for side, mods in vis.items():
            total = sum(m.w for m in mods) + gap * max(0, len(mods) - 1)
            if side == "center" and any(m.cfg.get("fill") for m in mods):
                x = mg + left_w + (gap if vis["left"] else 0)
            else:
                x = {"left": mg, "center": (w - total) / 2, "right": w - mg - total}[side]
            for m in mods:
                m.x = x; self.paint_module(ctx, m, t, h, ip); x += m.w + gap

    def paint_bar(self, ctx, w, t):
        base = self.h + self.amp; n = max(8, int(w // 6))
        pts = [(w * i / n, base + self.bend(w * i / n, w, t)) for i in range(n + 1)]
        ctx.move_to(0, 0); ctx.line_to(w, 0)
        for x, y in reversed(pts): ctx.line_to(x, y)
        ctx.close_path()
        if self.bg2:
            g = cairo.LinearGradient(0, 0, 0, base); g.add_color_stop_rgba(0, *self.bg); g.add_color_stop_rgba(1, *self.bg2)
            ctx.set_source(g)
        else: ctx.set_source_rgba(*self.bg)
        ctx.fill()
        bw = self.st.get("border_width", 0)
        if bw:
            ctx.set_source_rgba(*self.border); ctx.set_line_width(bw); ctx.move_to(*pts[0])
            for p in pts[1:]: ctx.line_to(*p)
            ctx.stroke()

    def paint_module(self, ctx, m, t, H, ip):
        st = self.st; lay = m.layout; ph = max(4, self.h - 2 * st.get("pill_inset", 6))
        if m.cfg.get("pill", st.get("pills", True)) or m is self.hover:
            ctx.set_source_rgba(*(self.hover_bg if m is self.hover else (rgba(m.cfg["bg"]) if "bg" in m.cfg else self.pill_bg)))
            rrect(ctx, m.x, (self.h - ph) / 2, m.w, ph, st.get("radius", 12)); ctx.fill()
        color = rgba(m.cfg["color"]) if "color" in m.cfg else self.fg
        x0, y0 = m.x + m.cfg.get("padding", ip), (self.h - lay.get_pixel_size()[1]) / 2
        ctx.save()
        if m.scroll:
            ctx.rectangle(x0, 0, m.w - 2 * m.cfg.get("padding", ip), H); ctx.clip()
            cyc = m.tw + m.cfg.get("scroll_gap", 40); vw = m.w - 2 * m.cfg.get("padding", ip)
            off = (t * m.cfg.get("scroll_speed", 40)) % cyc
            if m.cfg.get("direction", "left") == "right": off = cyc - off
            px = x0 - off
            while px < x0 + vw:   # repeat the text until the viewport is full
                self.text(ctx, lay, px, y0, color, t); px += cyc
        else:
            self.text(ctx, lay, x0, y0, color, t)
        ctx.restore()

    def text(self, ctx, lay, x, y, color, t):
        ctx.set_source_rgba(*color)
        if self.tbend.amp == 0:
            ctx.move_to(x, y); PangoCairo.show_layout(ctx, lay); return
        ctx.save(); ctx.translate(x, y)
        warped_path(ctx, lay, x, lambda px: (-1 if self.bottom else 1) * self.tbend(px, self.W, t))
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD); ctx.fill(); ctx.restore()

# ---------------------------------------------------------------- app
class App(Gtk.Application):
    def __init__(self, cfg, explicit=None):
        super().__init__(application_id="dev.mfutils")
        self.cfg, self.explicit = cfg, explicit
        self.state = StateStore()
        self.providers = ProviderManager(self.state)
        from desktop import DesktopServices
        from phase3 import Phase3Services
        from phase5 import Phase5Services
        from phase6 import Phase6Services
        self.desktop = DesktopServices(self)
        self.phase3 = Phase3Services(self, self.state)
        self.phase5 = Phase5Services(self)
        self.phase6 = Phase6Services(self)
        self.widget_engine = None
        self.bars, self.bar, self.css_provider = {}, None, None

    def apply_css(self):
        display = Gdk.Display.get_default()
        if self.css_provider:
            Gtk.StyleContext.remove_provider_for_display(display, self.css_provider)
            self.css_provider = None
        for path in (os.path.join(CONF, "style.css"), os.path.join(HERE, "style.css")):
            if os.path.exists(path):
                provider = Gtk.CssProvider()
                provider.load_from_path(path)
                Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
                self.css_provider = provider
                break

    def make_windows(self, cfg):
        base = {k: v for k, v in cfg.items() if k != "bars"}
        definitions = cfg.get("bars") or {"main": {}}
        bars = {}
        for name, override in definitions.items():
            bar_cfg = config.merge(base, override)
            bar = Bar(self, bar_cfg, name=name, state=self.state)
            top = bar.h + bar.amp
            bar.trays = {n: Tray(self, c, top, bar.bottom, bar.monitor) for n, c in bar_cfg.get("trays", {}).items()}
            bars[name] = bar
        return bars

    def do_activate(self):
        if self.bar: return
        self.apply_css()
        self.bars = self.make_windows(self.cfg)
        self.bar = next(iter(self.bars.values()))
        self.providers.start()
        self.desktop.start()
        self.phase3.start()
        self.phase6.start()
        from widget_engine import WidgetEngine
        self.widget_engine = WidgetEngine(self, self.state)
        for bar in self.bars.values(): bar.present()
        sig_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1,
                lambda *a: (GLib.idle_add(lambda: (self.reload_config(), False)[1]), True)[1])
        self.start_ipc()

    def reload_config(self):
        """Reload config, CSS, bar and trays in-process; keep the IPC socket alive."""
        try:
            cfg = config.load(self.explicit)
            if not cfg:
                return "error: no config found"
            self.apply_css()
            new_bars = self.make_windows(cfg)
        except Exception as e:
            return f"error: reload failed: {e}"

        old_bars = self.bars
        self.cfg, self.bars = cfg, new_bars
        self.bar = next(iter(new_bars.values()))
        for bar in new_bars.values(): bar.present()
        for bar in old_bars.values():
            bar.stop()
            for tray in bar.trays.values(): tray.destroy()
            bar.destroy()
        return f"reloaded {len(new_bars)} bar(s)"

    def do_shutdown(self):
        if self.widget_engine:
            self.widget_engine.stop()
        self.phase6.stop()
        self.phase5.stop()
        self.phase3.stop()
        self.desktop.stop()
        self.providers.stop()
        if hasattr(self, "ipc"): self.ipc.close()
        for bar in self.bars.values():
            bar.stop()
            for tray in bar.trays.values(): tray.destroy()
            bar.destroy()
        Gtk.Application.do_shutdown(self)

    def start_ipc(self):
        s = self.ipc = ipc.Server()
        s.add("reload", lambda a: (GLib.idle_add(lambda: (self.reload_config(), False)[1]), "reloading")[1])
        s.add("quit", lambda a: (GLib.idle_add(self.quit), "bye")[1])
        s.add("modules", lambda a: "\n".join(
            f"[{bar.name}] {type(m).__name__:<10} {m.name}: {m.text!r}"
            for bar in self.bars.values() for m in bar.mods))
        s.add("bars", lambda a: "\n".join(
            f"{name}: monitor={bar.cfg.get('monitor', 0)} position={'bottom' if bar.bottom else 'top'}"
            for name, bar in self.bars.items()))
        s.add("state", self.command_state)
        s.add("profile", self.command_profile)
        s.add("template", self.command_template)
        s.add("osd", self.command_osd)
        s.add("power", lambda a: (GLib.idle_add(lambda: (self.desktop.power(), False)[1]), "opening power menu")[1])
        s.add("launcher", lambda a: (GLib.idle_add(lambda: (self.desktop.launcher(), False)[1]), "opening launcher")[1])
        s.add("clipboard", self.command_clipboard)
        s.add("emoji", lambda a: (GLib.idle_add(lambda: (self.desktop.emoji(), False)[1]), "opening emoji picker")[1])
        s.add("keybinds", lambda a: (GLib.idle_add(lambda: (self.desktop.keybinds(), False)[1]), "opening keybind cheatsheet")[1])
        s.add("control", lambda a: (GLib.idle_add(lambda: (self.phase3.control_center(), False)[1]), "opening control center")[1])
        s.add("media", lambda a: (GLib.idle_add(lambda: (self.phase3.media_controls(), False)[1]), "opening media controls")[1])
        s.add("telemetry", lambda a: (GLib.idle_add(lambda: (self.phase3.telemetry(), False)[1]), "opening telemetry")[1])
        s.add("widgets", lambda a: (GLib.idle_add(lambda: (self.widget_engine.toggle(), False)[1]), "toggling declarative widgets")[1])
        s.add("widget-editor", lambda a: (GLib.idle_add(lambda: (self.widget_engine.editor_window(), False)[1]), "opening widget editor")[1])
        s.add("widget-inspect", lambda a: (GLib.idle_add(lambda: (self.widget_engine.inspector_window(), False)[1]), "opening widget state inspector")[1])
        s.add("screen-tools", lambda a: (GLib.idle_add(lambda: (self.phase5.open_window(), False)[1]), "opening screen tools")[1])
        s.add("screenshot", lambda a: self.phase5.screenshot(a.strip().lower() == "region"))
        s.add("record", lambda a: self.phase5.start_recording() if a.strip().lower() == "start" else self.phase5.stop_recording() if a.strip().lower() == "stop" else "usage: mfutils record [start|stop]")
        s.add("displays", lambda a: self.phase5.displays())
        s.add("lock", lambda a: self.phase5.lock())
        s.add("display", lambda a: self.phase5.display_control(a))
        s.add("brightness", lambda a: self.phase5.brightness(a))
        s.add("icc", lambda a: self.phase5.icc(a))
        s.add("gesture", lambda a: self.phase5.gestures(a))
        s.add("windows", lambda a: (GLib.idle_add(lambda: (self.phase6.window_switcher(), False)[1]), "opening window switcher")[1])
        s.add("dock", lambda a: (GLib.idle_add(lambda: (self.phase6.dock(), False)[1]), "opening dock")[1])
        s.add("stack", lambda a: (GLib.idle_add(lambda: (self.phase6.stack(a.strip()), False)[1]), "opening folder stack")[1])
        s.add("wallpaper", self.command_wallpaper)
        s.add("nightlight", self.command_nightlight)
        s.add("island", lambda a: (GLib.idle_add(lambda: (self.phase3.osd(a.strip() or "mfutils"), False)[1]), "displayed")[1])
        try: s.start()
        except Exception as e: print("mfutils: control socket disabled:", e)

    def command_wallpaper(self, args):
        parts = args.strip().split(maxsplit=1)
        if not parts or parts[0] == "status":
            return self.phase6.wallpaper_status()
        if parts[0] == "set" and len(parts) == 2:
            return self.phase6.set_wallpaper(parts[1])
        return "usage: mfutils wallpaper [status|set IMAGE]"

    def command_nightlight(self, args):
        value = args.strip().lower()
        if value not in ("", "toggle", "on", "off"):
            return "usage: mfutils nightlight [on|off|toggle]"
        enabled = None if value in ("", "toggle") else value == "on"
        GLib.idle_add(lambda: (self.phase3.toggle_night_light(enabled), False)[1])
        return "updating night light"

    def command_clipboard(self, args):
        if args.strip() == "clear":
            return self.desktop.clear_clipboard()
        GLib.idle_add(lambda: (self.desktop.clipboard(), False)[1])
        return "opening clipboard"

    def command_osd(self, args):
        message = args.strip() or "mfutils"
        GLib.idle_add(lambda: (self.desktop.osd(message), False)[1])
        return "displayed"

    def command_state(self, args):
        key = args.strip()
        values = self.state.snapshot()
        if key:
            if key not in values: return f"unknown state key: {key}"
            return json.dumps({key: values[key]}, ensure_ascii=False, sort_keys=True)
        return json.dumps(values, ensure_ascii=False, sort_keys=True)

    def command_profile(self, args):
        parts = args.split()
        if not parts or parts[0] == "list":
            names = config.list_profiles()
            return "\n".join(names) if names else "no saved profiles"
        action = parts[0]
        if action == "save" and len(parts) == 2:
            return config.save_profile(parts[1], self.explicit)
        if action == "delete" and len(parts) == 2:
            return config.delete_profile(parts[1])
        if action == "use" and len(parts) == 2:
            result = config.use_profile(parts[1], self.explicit)
            if result.startswith("error:"): return result
            GLib.idle_add(lambda: (self.reload_config(), False)[1])
            return result + "; reloading"
        return "usage: mfutils profile [list|save NAME|use NAME|delete NAME]"

    def command_template(self, args):
        parts = args.split()
        if not parts or parts[0] == "list":
            names = config.list_templates()
            return "\n".join(names) if names else "no templates found"
        if parts[0] == "use" and len(parts) == 2:
            result = config.use_template(parts[1], self.explicit)
            if result.startswith("error:"): return result
            GLib.idle_add(lambda: (self.reload_config(), False)[1])
            return result + "; reloading"
        return "usage: mfutils template [list|use NAME]"

    def toggle_tray(self, name, mod):
        tray = mod.bar.trays.get(name)
        if not tray: return
        for bar in self.bars.values():
            for t in bar.trays.values():
                if t is not tray: t.close_tray()
        if tray.rev.get_reveal_child(): tray.close_tray()
        else: tray.open_at(mod.x + mod.w / 2, mod.bar.da.get_width())

def main():
    args = sys.argv[1:]
    if args and args[0] in ("settings", "configure"):
        from settings_center import run_settings_center
        return run_settings_center()
    if args and args[0] == "run": args = args[1:]
    explicit = args.pop(0) if args and args[0].endswith(".toml") else None
    if args:   # anything else is a command for the running instance
        try: print(ipc.send(" ".join(args)))
        except OSError: sys.exit("mfutils isn't running (start it with: mfutils)")
        return
    try:
        if ipc.send("ping", 0.3) == "pong": sys.exit("mfutils is already running")
    except OSError: pass
    cfg = config.load(explicit)
    if not cfg: sys.exit(f"no config found (looked in {config.CONF} and {HERE})")
    load_plugins()
    App(cfg, explicit).run([sys.argv[0]])

if __name__ == "__main__":
    main()
