"""Config loading: config.toml (hand-edited) with settings.toml (written by the settings menu) layered on top."""
import copy, json, os, re, tomllib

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


def save_profile(name, explicit=None):
    if not _safe_name(name):
        return "error: profile names may contain only letters, numbers, _ and -"
    source = find("config.toml", explicit)
    if not source:
        return "error: no configuration file found"
    target = os.path.join(PROFILES, name)
    os.makedirs(target, exist_ok=True)
    shutil.copy2(source, os.path.join(target, "config.toml"))
    if os.path.isfile(SETTINGS):
        shutil.copy2(SETTINGS, os.path.join(target, "settings.toml"))
    else:
        try: os.unlink(os.path.join(target, "settings.toml"))
        except FileNotFoundError: pass
    return f"saved profile '{name}'"


def use_profile(name, explicit=None):
    if not _safe_name(name):
        return "error: invalid profile name"
    source = os.path.join(PROFILES, name)
    config_file = os.path.join(source, "config.toml")
    if not os.path.isfile(config_file):
        return f"error: profile '{name}' does not exist"
    target_config = explicit or os.path.join(CONF, "config.toml")
    target_dir = os.path.dirname(os.path.abspath(target_config))
    os.makedirs(target_dir, exist_ok=True)
    backup = os.path.join(PROFILES, f".backup-{int(time.time())}")
    os.makedirs(backup, exist_ok=True)
    for filename in ("config.toml", "settings.toml"):
        current = target_config if filename == "config.toml" else SETTINGS
        if os.path.isfile(current):
            shutil.copy2(current, os.path.join(backup, filename))
    for filename in ("config.toml", "settings.toml"):
        src, dst = os.path.join(source, filename), (target_config if filename == "config.toml" else SETTINGS)
        if os.path.isfile(src):
            tmp = dst + ".profile-tmp"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        elif filename == "settings.toml":
            try: os.unlink(dst)
            except FileNotFoundError: pass
    return f"activated profile '{name}' (previous config backed up)"


def delete_profile(name):
    if not _safe_name(name):
        return "error: invalid profile name"
    target = os.path.join(PROFILES, name)
    if not os.path.isfile(os.path.join(target, "config.toml")):
        return f"error: profile '{name}' does not exist"
    shutil.rmtree(target)
    return f"deleted profile '{name}'"


def list_templates():
    if not os.path.isdir(TEMPLATES):
        return []
    return sorted(os.path.splitext(n)[0] for n in os.listdir(TEMPLATES)
                  if n.endswith(".toml") and os.path.isfile(os.path.join(TEMPLATES, n)))


def use_template(name, explicit=None):
    if not _safe_name(name):
        return "error: invalid template name"
    source = os.path.join(TEMPLATES, name + ".toml")
    if not os.path.isfile(source):
        return f"error: template '{name}' does not exist"
    target_config = explicit or os.path.join(CONF, "config.toml")
    target_dir = os.path.dirname(os.path.abspath(target_config))
    os.makedirs(target_dir, exist_ok=True)
    backup = os.path.join(target_dir, f"backup-{int(time.time())}")
    os.makedirs(backup, exist_ok=True)
    for filename in ("config.toml", "settings.toml"):
        current = target_config if filename == "config.toml" else SETTINGS
        if os.path.isfile(current):
            shutil.copy2(current, os.path.join(backup, filename))
    tmp = target_config + ".tmp"
    shutil.copy2(source, tmp)
    os.replace(tmp, target_config)
    try: os.unlink(SETTINGS)
    except FileNotFoundError: pass
    return f"applied template '{name}' (previous config backed up in {backup})"
