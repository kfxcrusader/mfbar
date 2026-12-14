"""Parsing, validation and persistence for declarative desktop widgets."""
import os
import tempfile
import tomllib

from config import CONF

WIDGETS_FILE = os.path.join(CONF, "widgets.toml")

WIDGET_KEYS = {
    "title", "enabled", "anchor", "width", "height", "margin", "background",
    "foreground", "padding", "gap", "columns", "monitor", "layout",
}
ITEM_KEYS = {
    "type", "text", "key", "format", "label", "command", "min", "max",
    "show_value", "font_size", "color", "weight", "spacing", "items", "columns", "strftime",
}
ITEM_TYPES = {"label", "clock", "state", "progress", "button", "separator", "spacer", "row", "column", "grid"}


class WidgetConfigError(ValueError):
    pass


def validate(data):
    if not isinstance(data, dict):
        raise WidgetConfigError("top-level TOML must contain tables")
    widgets = data.get("widgets", {})
    if not isinstance(widgets, dict):
        raise WidgetConfigError("[widgets] must be a table")
    for name, cfg in widgets.items():
        if not name.replace("_", "").replace("-", "").isalnum():
            raise WidgetConfigError(f"invalid widget name: {name}")
        if not isinstance(cfg, dict):
            raise WidgetConfigError(f"widgets.{name} must be a table")
        unknown = set(cfg) - WIDGET_KEYS - {"items"}
        if unknown:
            raise WidgetConfigError(f"widgets.{name}: unknown options: {', '.join(sorted(unknown))}")
        layout = cfg.get("layout", "vertical")
        if layout not in {"vertical", "horizontal", "grid"}:
            raise WidgetConfigError(f"widgets.{name}.layout must be vertical, horizontal or grid")
        anchor = cfg.get("anchor", "top-right")
        if anchor not in {"top-left", "top-right", "bottom-left", "bottom-right"}:
            raise WidgetConfigError(f"widgets.{name}.anchor must be top-left, top-right, bottom-left or bottom-right")
        for field, low, high in (("width", 120, 1200), ("height", 80, 1600),
                                 ("margin", 0, 500), ("padding", 0, 80),
                                 ("gap", 0, 80), ("columns", 1, 6), ("monitor", 0, 15)):
            if field in cfg and (not isinstance(cfg[field], int) or isinstance(cfg[field], bool)
                                 or not low <= cfg[field] <= high):
                raise WidgetConfigError(f"widgets.{name}.{field} must be an integer from {low} to {high}")
        for color_field in ("background", "foreground"):
            color = cfg.get(color_field)
            if color is not None and (not isinstance(color, str) or not __import__("re").fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", color)):
                raise WidgetConfigError(f"widgets.{name}.{color_field} must be a hex color")
        if not isinstance(cfg.get("enabled", True), bool):
            raise WidgetConfigError(f"widgets.{name}.enabled must be true or false")
        items = cfg.get("items", [])
        if not isinstance(items, list):
            raise WidgetConfigError(f"widgets.{name}.items must be an array of tables")
        for index, item in enumerate(items):
            where = f"widgets.{name}.items[{index}]"
            if not isinstance(item, dict):
                raise WidgetConfigError(f"{where} must be a table")
            unknown = set(item) - ITEM_KEYS
            if unknown:
                raise WidgetConfigError(f"{where}: unknown options: {', '.join(sorted(unknown))}")
            kind = item.get("type", "label")
            if kind not in ITEM_TYPES:
                raise WidgetConfigError(f"{where}.type must be one of: {', '.join(sorted(ITEM_TYPES))}")
            if kind in {"row", "column", "grid"}:
                children = item.get("items", [])
                if not isinstance(children, list):
                    raise WidgetConfigError(f"{where}.items must be an array of tables")
                for child_index, child in enumerate(children):
                    child_where = f"{where}.items[{child_index}]"
                    if not isinstance(child, dict):
                        raise WidgetConfigError(f"{child_where} must be a table")
                    if set(child) - ITEM_KEYS:
                        raise WidgetConfigError(f"{child_where} contains unknown options")
                    child_kind = child.get("type", "label")
                    if child_kind not in ITEM_TYPES - {"row", "column", "grid"}:
                        raise WidgetConfigError(f"{child_where} has an unsupported nested widget type")
                    if child_kind == "state" and not isinstance(child.get("key"), str):
                        raise WidgetConfigError(f"{child_where}: state items require a string key")
                    if child_kind == "button" and not isinstance(child.get("command"), str):
                        raise WidgetConfigError(f"{child_where}: button items require a command")
            if kind == "state" and not isinstance(item.get("key"), str):
                raise WidgetConfigError(f"{where}: state items require a string key")
            if "color" in item and (not isinstance(item["color"], str) or not __import__("re").fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", item["color"])):
                raise WidgetConfigError(f"{where}.color must be a hex color")
            if "font_size" in item and (not isinstance(item["font_size"], int) or not 6 <= item["font_size"] <= 72):
                raise WidgetConfigError(f"{where}.font_size must be between 6 and 72")
            if item.get("weight", "normal") not in {"normal", "bold"}:
                raise WidgetConfigError(f"{where}.weight must be normal or bold")
            if kind == "button" and not isinstance(item.get("command"), str):
                raise WidgetConfigError(f"{where}: button items require a command")
            if "columns" in item and (not isinstance(item["columns"], int) or isinstance(item["columns"], bool) or not 1 <= item["columns"] <= 6):
                raise WidgetConfigError(f"{where}.columns must be an integer from 1 to 6")
            if "spacing" in item and (not isinstance(item["spacing"], int) or isinstance(item["spacing"], bool) or not 0 <= item["spacing"] <= 80):
                raise WidgetConfigError(f"{where}.spacing must be an integer from 0 to 80")
            if kind == "progress":
                if not isinstance(item.get("key"), str):
                    raise WidgetConfigError(f"{where}: progress items require a state key")
                minimum, maximum = item.get("min", 0), item.get("max", 100)
                if not isinstance(minimum, (int, float)) or isinstance(minimum, bool) or not isinstance(maximum, (int, float)) or isinstance(maximum, bool) or minimum >= maximum:
                    raise WidgetConfigError(f"{where}: progress min and max must be numbers and min must be lower than max")
            if kind == "label" and not isinstance(item.get("strftime", False), bool):
                raise WidgetConfigError(f"{where}.strftime must be true or false")
    return data


def load(path=None):
    path = path or WIDGETS_FILE
    if not os.path.isfile(path):
        return {"widgets": {}}
    try:
        with open(path, "rb") as stream:
            return validate(tomllib.load(stream))
    except tomllib.TOMLDecodeError as exc:
        raise WidgetConfigError(f"invalid TOML: {exc}") from exc


def save_text(text, path=None):
    import tomllib
    try:
        data = validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise WidgetConfigError(f"invalid TOML: {exc}") from exc
    path = path or WIDGETS_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".widgets-", suffix=".toml", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text.rstrip() + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    return data



def _toml_key(value):
    value = str(value)
    return value if __import__("re").fullmatch(r"[A-Za-z0-9_-]+", value) else __import__("json").dumps(value)


def _toml_value(value):
    import json
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        pairs = [f"{_toml_key(key)} = {_toml_value(item)}" for key, item in value.items()]
        return "{ " + ", ".join(pairs) + " }"
    raise WidgetConfigError(f"cannot write TOML value: {type(value).__name__}")


def serialize(data):
    """Serialize validated widget data as TOML, including nested inline item tables."""
    validate(data)
    lines = []
    for name, cfg in data.get("widgets", {}).items():
        lines.append(f"[widgets.{_toml_key(name)}]")
        for key, value in cfg.items():
            if key != "items":
                lines.append(f"{_toml_key(key)} = {_toml_value(value)}")
        if cfg.get("items"):
            lines.append("items = [")
            for item in cfg["items"]:
                lines.append(f"  {_toml_value(item)},")
            lines.append("]")
        lines.append("")
    return "\\n".join(lines).rstrip() + "\\n"


def example_text():
    return '''# Declarative mfutils desktop widgets.
# Save changes with: mfutils widget-editor

[widgets.system]
title = "SYSTEM"
anchor = "top-right"
width = 280
padding = 14
gap = 9
background = "#11111bf2"
foreground = "#cdd6f4"
items = [
  { type = "clock", format = "%H:%M:%S", font_size = 25, weight = "bold" },
  { type = "label", text = "%A, %d %B", color = "#a6adc8" },
  { type = "separator" },
  { type = "state", key = "system.cpu", label = "CPU", format = "{}%" },
  { type = "state", key = "system.memory", label = "Memory", format = "{}%" },
  { type = "state", key = "system.battery", label = "Battery", format = "{}%" },
  { type = "state", key = "system.network", label = "Network", format = "{}" },
  { type = "progress", key = "system.cpu", label = "Processor", min = 0, max = 100 },
]

[widgets.shortcuts]
title = "QUICK ACTIONS"
anchor = "bottom-right"
width = 240
items = [
  { type = "button", label = "Open control center", command = "mfutils control" },
  { type = "button", label = "Open media controls", command = "mfutils media" },
]
'''
