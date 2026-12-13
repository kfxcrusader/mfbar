"""Describes every option the settings menu can edit. The menu is generated from this list,
so a new option only needs an entry here."""
SIDES = ["off", "left", "center", "right"]
BUILTIN_MODULES = ["workspaces", "clock", "cpu", "ram", "battery", "network", "uptime"]

def opt(key, type, label, default, desc="", **kw):
    return {"key": key, "type": type, "label": label, "default": default, "desc": desc, **kw}

PAGES = [
    {"id": "look", "title": "Bar look", "options": [
        opt("style.position", "choice", "Position", "top", "Which screen edge the bar sits on", choices=["top", "bottom"]),
        opt("style.height", "int", "Height", 36, "Pixels. 14 to 20 makes a thin bar", min=8, max=100),
        opt("style.auto_hide", "bool", "Auto-hide bar", False, "Reveal the bar when the pointer reaches its screen edge"),
        opt("style.auto_hide_delay", "int", "Auto-hide delay", 900, "Milliseconds before the bar hides", min=150, max=5000, step=100),
        opt("style.font", "str", "Font", "Sans 10", 'A font name and size, such as "monospace 7"'),
        opt("style.bg", "color", "Background", "#11111bf2"),
        opt("style.fg", "color", "Text color", "#cdd6f4"),
        opt("style.border", "color", "Border color", "#89b4fa"),
        opt("style.border_width", "int", "Border width", 0, "0 for none", min=0, max=12),
        opt("style.pills", "bool", "Boxes behind modules", True),
        opt("style.pill_bg", "color", "Box color", "#313244"),
        opt("style.hover_bg", "color", "Hover color", "#45475a"),
        opt("style.radius", "int", "Box corner radius", 12, "0 for square corners", min=0, max=40),
        opt("style.pill_inset", "int", "Box inset", 6, "Space above and below each box", min=0, max=30),
        opt("style.gap", "int", "Gap between modules", 6, min=0, max=60),
        opt("style.margin", "int", "Edge margin", 12, min=0, max=100),
        opt("style.padding", "int", "Box padding", 10, min=0, max=60),
    ]},
    {"id": "bend", "title": "Bending", "options": [
        opt("bar_bend.kind", "choice", "Bar edge shape", "none", "flat, arc or wave", choices=["none", "arc", "wave"]),
        opt("bar_bend.amplitude", "int", "Bar bend size", 0, "Pixels", min=0, max=60),
        opt("bar_bend.frequency", "float", "Waves across the screen", 1.0, "Wave shape only", min=0.1, max=12, step=0.1),
        opt("bar_bend.speed", "float", "Wave speed", 0.0, "Radians per second, 0 is still", min=0, max=10, step=0.1),
        opt("text_bend.follow_bar", "bool", "Text follows the bar curve", False),
        opt("text_bend.amplitude", "float", "Text bend size", 0.0, "Pixels, 0 keeps text crisp", min=0, max=20, step=0.5),
    ]},
]

# shown for every module on the Modules page (keys are relative to modules.NAME)
MODULE_OPTIONS = [
    opt("format", "str", "Format", "{}", "{} is replaced by the value"),
    opt("interval", "float", "Refresh every (s)", 1.0, "Seconds between updates", min=0.2, max=3600, step=0.5),
    opt("always_scroll", "bool", "Always scroll", False),
    opt("max_width", "int", "Scroll window width", 0, "Pixels. 0 uses the default", min=0, max=4000, step=10),
    opt("scroll_speed", "int", "Scroll speed", 40, "Pixels per second", min=1, max=400),
    opt("fill", "bool", "Fill free width", False, "Stretch over the space the other modules leave"),
]
