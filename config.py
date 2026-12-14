"""Config loading: config.toml (hand-edited) with settings.toml (written by the settings menu) layered on top."""
import copy, json, os, re, tomllib, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "mfutils")
SETTINGS = os.path.join(CONF, "settings.toml")

def find(name, explicit=None):
    for p in ([explicit] if explicit else [os.path.join(CONF, name), os.path.join(HERE, name)]):
        if p and os.path.exists(p): return p

def read(path):
    if not path or not os.path.exists(path): return {}
    with open(path, "rb") as f: return tomllib.load(f)

def merge(base, over):
    """Deep-merge `over` onto `base`. Tables merge key by key; everything else (lists too) is replaced."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out

def load(explicit=None):
    return merge(read(find("config.toml", explicit)), read(SETTINGS))

# --- a tiny TOML writer (the stdlib only reads TOML)
_BARE = re.compile(r"^[A-Za-z0-9_-]+$")
def _key(k): return k if _BARE.match(k) else json.dumps(k)
def _val(v):
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, (int, float)): return repr(v)
    if isinstance(v, str): return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list): return "[" + ", ".join(_val(i) for i in v) + "]"
    raise TypeError(f"can't write {type(v).__name__} to TOML")

def dump(d, prefix=""):
    out = [f"{_key(k)} = {_val(v)}" for k, v in d.items() if not isinstance(v, dict)]
    for k, v in d.items():
        if isinstance(v, dict):
            name = f"{prefix}.{_key(k)}" if prefix else _key(k)
            out += ["", f"[{name}]", dump(v, name)]
    return "\n".join(out)

class Store:
    """What the settings menu edits: a small overlay that is saved to settings.toml."""
    def __init__(self, explicit=None):
        self.base, self.over = read(find("config.toml", explicit)), read(SETTINGS)
    @property
    def merged(self): return merge(self.base, self.over)
    def get(self, path, default=None):
        d = self.merged
        for k in path.split("."):
            if not isinstance(d, dict) or k not in d: return default
            d = d[k]
        return d
    def set(self, path, value):
        d = self.over; *ks, last = path.split(".")
        for k in ks: d = d.setdefault(k, {})
        d[last] = value
    def reset(self): self.over = {}
    def save(self):
        os.makedirs(CONF, exist_ok=True)
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w") as f:
            f.write("# Written by the mfutils settings menu. Overrides config.toml; delete this file to undo.\n")
            f.write(dump(self.over).lstrip("\n") + "\n")
        os.replace(tmp, SETTINGS)


# --- profiles and starter templates
import shutil
import time

PROFILES = os.path.join(CONF, "profiles")
TEMPLATES = os.path.join(HERE, "examples")


def _safe_name(name):
    return bool(name) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name) is not None


def list_profiles():
    if not os.path.isdir(PROFILES):
        return []
    return sorted(n for n in os.listdir(PROFILES)
                  if _safe_name(n) and os.path.isfile(os.path.join(PROFILES, n, "config.toml")))


PROFILE_FILES = ("config.toml", "settings.toml", "widgets.toml", "desktop.toml",
                 "gestures.toml", "keybinds.toml", "services.toml", "style.css")
PROFILE_COMPLETE = ".mfutils-profile-complete"


def save_profile(name, explicit=None):
    if not _safe_name(name):
        return "error: profile names may contain only letters, numbers, _ and -"
    source_config = find("config.toml", explicit)
    if not source_config:
        return "error: no configuration file found"
    target = os.path.join(PROFILES, name)
    os.makedirs(target, exist_ok=True)
    sources = { "config.toml": source_config }
    sources.update({filename: os.path.join(CONF, filename) for filename in PROFILE_FILES if filename != "config.toml"})
    for filename, source in sources.items():
        destination = os.path.join(target, filename)
        if os.path.isfile(source):
            shutil.copy2(source, destination)
        else:
            try: os.unlink(destination)
            except FileNotFoundError: pass
    with open(os.path.join(target, PROFILE_COMPLETE), "w", encoding="utf-8") as marker:
        marker.write("1\\n")
    return f"saved complete profile '{name}'"


def use_profile(name, explicit=None):
    if not _safe_name(name):
        return "error: invalid profile name"
    source = os.path.join(PROFILES, name)
    config_file = os.path.join(source, "config.toml")
    if not os.path.isfile(config_file):
        return f"error: profile '{name}' does not exist"
    target_config = explicit or os.path.join(CONF, "config.toml")
    os.makedirs(os.path.dirname(os.path.abspath(target_config)), exist_ok=True)
    backup = os.path.join(PROFILES, f".backup-{int(time.time())}")
    os.makedirs(backup, exist_ok=True)
    complete = os.path.isfile(os.path.join(source, PROFILE_COMPLETE))
    files = PROFILE_FILES if complete else ("config.toml", "settings.toml")
    destinations = {filename: (target_config if filename == "config.toml" else os.path.join(CONF, filename))
                    for filename in files}
    existed = set()
    for filename, destination in destinations.items():
        if os.path.isfile(destination):
            existed.add(filename)
            shutil.copy2(destination, os.path.join(backup, filename))

    staged = []
    changed = []
    try:
        for filename, destination in destinations.items():
            src = os.path.join(source, filename)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                fd, temporary = tempfile.mkstemp(prefix=".mfutils-profile-", dir=os.path.dirname(destination))
                os.close(fd)
                shutil.copy2(src, temporary)
                staged.append((filename, temporary, destination))
        for filename, temporary, destination in staged:
            os.replace(temporary, destination)
            changed.append(filename)
        if complete:
            for filename, destination in destinations.items():
                if not os.path.isfile(os.path.join(source, filename)) and os.path.exists(destination):
                    os.unlink(destination)
                    changed.append(filename)
    except Exception as exc:
        # Roll back every path that may have changed, using the snapshot made above.
        rollback_errors = []
        for filename in changed:
            destination = destinations[filename]
            saved = os.path.join(backup, filename)
            try:
                if filename in existed and os.path.isfile(saved):
                    fd, temporary = tempfile.mkstemp(prefix=".mfutils-rollback-", dir=os.path.dirname(destination))
                    os.close(fd)
                    shutil.copy2(saved, temporary)
                    os.replace(temporary, destination)
                else:
                    try: os.unlink(destination)
                    except FileNotFoundError: pass
            except Exception as rollback_error:
                rollback_errors.append(f"{filename}: {rollback_error}")
        for _filename, temporary, _destination in staged:
            try: os.unlink(temporary)
            except FileNotFoundError: pass
        detail = f"; rollback errors: {', '.join(rollback_errors)}" if rollback_errors else ""
        return f"error: profile restore failed; backup retained at {backup}: {exc}{detail}"
    return f"activated profile '{name}' (configuration backup: {backup})"

