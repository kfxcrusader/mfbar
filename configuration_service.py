"""Unified, safe access to mfutils configuration domains.

The registry is intentionally declarative: new features add a domain entry rather
than teaching the settings application about another hard-coded file path.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
import time
import tomllib
from pathlib import Path

import config

CONF = Path(config.CONF)
STATE = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "mfutils"
BACKUPS = STATE / "config-backups"

# id: (friendly title, description, relative path, kind)
DOMAIN_REGISTRY = {
    "bar": ("Bar & modules", "Bar layout, modules, trays, style and power actions.", "config.toml", "toml"),
    "bar_overrides": ("Bar overrides", "Settings-menu overrides layered over config.toml.", "settings.toml", "toml"),
    "widgets": ("Desktop widgets", "Declarative desktop widgets and their layouts.", "widgets.toml", "toml"),
    "desktop": ("Desktop behavior", "Wallpapers, workspace rules and folder stacks.", "desktop.toml", "toml"),
    "gestures": ("Touchpad gestures", "Gesture-to-command bindings.", "gestures.toml", "toml"),
    "keybinds": ("Keybinding reference", "Your personal keybinding cheatsheet.", "keybinds.toml", "toml"),
    "appearance": ("Custom CSS", "Advanced CSS overrides for the mfutils interface.", "style.css", "css"),
    "services": ("Desktop services", "Notifications, launcher, clipboard, power menu, OSD and hardware helper defaults.", "services.toml", "toml"),
}

NAV_GROUPS = [
    ("General", ["overview", "profiles"]),
    ("Tools", ["tools"]),
    ("Desktop", ["bar", "widgets", "desktop"]),
    ("Behavior", ["bar_overrides", "gestures", "keybinds", "services"]),
    ("Advanced", ["appearance"]),
]


def domain_path(domain: str) -> Path:
    if domain not in DOMAIN_REGISTRY:
        raise KeyError(f"unknown configuration section: {domain}")
    return CONF / DOMAIN_REGISTRY[domain][2]


def read_domain(domain: str) -> str:
    path = domain_path(domain)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def parse_toml(text: str) -> dict:
    try:
        data = tomllib.loads(text) if text.strip() else {}
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("The configuration must contain TOML tables.")
    return data


def _key(value):
    value = str(value)
    return value if re.fullmatch(r"[A-Za-z0-9_-]+", value) else json.dumps(value, ensure_ascii=False)


def _value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_value(v)}" for k, v in value.items()) + " }"
    raise ValueError(f"Unsupported TOML value: {type(value).__name__}")


def dump_toml(data: dict) -> str:
    """Serialize TOML tables, nested tables, arrays and inline tables."""
    lines = []

    def table(mapping, prefix=()):
        scalars = [(k, v) for k, v in mapping.items() if not isinstance(v, dict)]
        children = [(k, v) for k, v in mapping.items() if isinstance(v, dict)]
        if prefix:
            lines.append("[" + ".".join(_key(x) for x in prefix) + "]")
        for key, value in scalars:
            lines.append(f"{_key(key)} = {_value(value)}")
        for key, value in children:
            if lines and lines[-1] != "":
                lines.append("")
            table(value, prefix + (key,))

    table(data)
    return "\n".join(lines).rstrip() + "\n"


def validate_domain(domain: str, text: str) -> dict | str:
    kind = DOMAIN_REGISTRY[domain][3]
    if kind == "css":
        if "\x00" in text:
            raise ValueError("CSS cannot contain a NUL character.")
        return text
    data = parse_toml(text)
    if domain == "widgets":
        import widget_config
        widget_config.validate(data)
    elif domain == "desktop":
        wallpaper = data.get("wallpaper", {})
        if not isinstance(wallpaper, dict):
            raise ValueError("[wallpaper] must be a table.")
        for rule in wallpaper.get("time_rules", []):
            if not isinstance(rule, dict) or not all(k in rule for k in ("start", "end", "image")):
                raise ValueError("Each wallpaper time rule needs start, end and image.")
    elif domain == "gestures":
        bindings = data.get("bindings", {})
        if not isinstance(bindings, dict) or any(not isinstance(v, str) for v in bindings.values()):
            raise ValueError("[bindings] must contain command strings.")
    elif domain == "keybinds":
        bindings = data.get("keybinds", data)
        if not isinstance(bindings, dict) or any(not isinstance(v, str) for v in bindings.values()):
            raise ValueError("Keybinding descriptions must be strings.")
    elif domain == "services":
        numeric = {
            "notifications": {"width": (160, 1200), "timeout_ms": (500, 60000),
                              "critical_timeout_ms": (500, 120000), "right_margin": (0, 500),
                              "top_margin": (0, 500), "stack_gap": (0, 500)},
            "launcher": {"width": (240, 1600), "height": (240, 1600)},
            "clipboard": {"width": (240, 1600), "height": (240, 1600),
                          "max_items": (1, 500), "max_item_characters": (100, 1000000),
                          "poll_interval_seconds": (1, 60)},
            "emoji": {"width": (240, 1200), "height": (200, 1200), "columns": (4, 16)},
            "keybinds": {"width": (240, 1600), "height": (240, 1600)},
            "osd": {"width": (160, 1200), "duration_ms": (500, 60000),
                    "minimum_duration_ms": (100, 10000), "maximum_duration_ms": (500, 120000), "top_margin": (0, 500)},
            "night_light": {"color_temperature": (1000, 10000)},
            "dynamic_island": {"width": (160, 1200), "height": (36, 300),
                               "duration_ms": (500, 30000), "top_margin": (0, 500)},
            "wallpaper": {"transition_duration_seconds": (0, 30), "check_interval_seconds": (1, 300)},
        }
        for section, fields in numeric.items():
            values = data.get(section, {})
            if not isinstance(values, dict):
                raise ValueError(f"[{section}] must be a table.")
            for key, (low, high) in fields.items():
                if key in values and (not isinstance(values[key], (int, float)) or
                                      isinstance(values[key], bool) or not low <= values[key] <= high):
                    raise ValueError(f"{section}.{key} must be between {low} and {high}.")
        for section in ("power_menu", "screen_tools"):
            if section in data and not isinstance(data[section], dict):
                raise ValueError(f"[{section}] must be a table.")
        if "confirm_actions" in data.get("power_menu", {}) and not isinstance(data["power_menu"]["confirm_actions"], bool):
            raise ValueError("power_menu.confirm_actions must be true or false.")
        for key in ("screenshot_directory", "recording_directory"):
            value = data.get("screen_tools", {}).get(key)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"screen_tools.{key} must be a path string.")
        transition = data.get("wallpaper", {}).get("transition_type")
        if transition is not None and transition not in {"none", "simple", "fade", "wipe", "grow", "center"}:
            raise ValueError("wallpaper.transition_type must be a supported swww transition.")
    return data


def save_domain(domain: str, text: str, *, backup=True) -> str:
    """Validate then atomically replace one domain, retaining a timestamped backup."""
    parsed = validate_domain(domain, text)
    path = domain_path(domain)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        BACKUPS.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = BACKUPS / f"{stamp}-{path.name}"
        suffix = 1
        while target.exists():
            target = BACKUPS / f"{stamp}-{suffix}-{path.name}"
            suffix += 1
        shutil.copy2(path, target)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text.rstrip() + "\n" if text.strip() else "")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    return f"Saved {path}"


def validate_all(changes: dict[str, str]) -> dict[str, dict | str]:
    """Validate every changed domain before any writes are attempted."""
    return {domain: validate_domain(domain, text) for domain, text in changes.items()}


def save_many(changes: dict[str, str]) -> list[str]:
    """Validate all files first, then save each atomically with backups."""
    validate_all(changes)
    return [save_domain(domain, text) for domain, text in changes.items()]


def load_domain(domain: str) -> dict | str:
    return validate_domain(domain, read_domain(domain))


def available_domains() -> list[dict]:
    result = []
    for key, (title, description, filename, kind) in DOMAIN_REGISTRY.items():
        path = CONF / filename
        result.append({
            "id": key, "title": title, "description": description,
            "path": str(path), "exists": path.exists(), "kind": kind,
        })
    return result


def backup_all() -> Path:
    """Create a timestamped snapshot of all existing configuration domains."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / ("profile-" + time.strftime("%Y%m%d-%H%M%S"))
    target.mkdir()
    for _key, (_title, _desc, filename, _kind) in DOMAIN_REGISTRY.items():
        source = CONF / filename
        if source.is_file():
            shutil.copy2(source, target / filename)
    return target


def restore_snapshot(snapshot: str) -> str:
    """Restore a snapshot only from the managed backup directory."""
    candidate = (BACKUPS / snapshot).resolve()
    if candidate.parent != BACKUPS.resolve() or not candidate.is_dir():
        raise ValueError("That backup does not exist.")
    changes = {}
    for key, (_title, _desc, filename, _kind) in DOMAIN_REGISTRY.items():
        source = candidate / filename
        if source.is_file():
            changes[key] = source.read_text(encoding="utf-8")
    validate_all(changes)
    save_many(changes)
    return f"Restored {len(changes)} configuration file(s) from {candidate.name}."
