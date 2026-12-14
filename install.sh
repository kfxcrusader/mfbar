#!/usr/bin/env bash
# mfutils installer. Usage: ./install.sh [--no-deps] [--no-pywayland] [--uninstall [--purge]]
set -euo pipefail

SRC=$(cd "$(dirname "$0")" && pwd)
PREFIX=${PREFIX:-$HOME/.local/share/mfutils}
BIN=${BIN:-$HOME/.local/bin}
CFG=${XDG_CONFIG_HOME:-$HOME/.config}
CONF=$CFG/mfutils
OLDCONF=$CFG/pybar               # from before the rename

DEPS=1; PYWL=1; UNINSTALL=0; PURGE=0
for a in "$@"; do
  case $a in
    --no-deps) DEPS=0 ;;
    --no-pywayland) PYWL=0 ;;
    --uninstall) UNINSTALL=1 ;;
    --purge) PURGE=1 ;;
    -h|--help) sed -n '2p' "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 1 ;;
  esac
done

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarn:\033[0m %s\n' "$*" >&2; }

if [ "$UNINSTALL" = 1 ]; then
  say "removing $PREFIX and the mfutils/pybar commands in $BIN"
  rm -rf "$PREFIX"; rm -f "$BIN/mfutils" "$BIN/pybar"
  if [ "$PURGE" = 1 ]; then say "removing $CONF"; rm -rf "$CONF"; else echo "config kept in $CONF (use --purge to remove)"; fi
  exit 0
fi

# ---- privilege helper
SU=""
if [ "$(id -u)" -ne 0 ]; then
  if command -v sudo >/dev/null 2>&1; then SU=sudo
  elif command -v doas >/dev/null 2>&1; then SU=doas
  fi
fi

# ---- system packages (names are best-effort outside Arch/Fedora; adjust if your distro differs)
install_deps() {
  if command -v pacman >/dev/null 2>&1; then
    say "pacman: installing dependencies"
    $SU pacman -S --needed --noconfirm gtk4 gtk4-layer-shell python-gobject python-cairo
  elif command -v apt-get >/dev/null 2>&1; then
    say "apt: installing dependencies"
    $SU apt-get update
    $SU apt-get install -y python3 python3-venv python3-gi python3-gi-cairo gir1.2-gtk-4.0 \
      gir1.2-gtk4layershell-1.0 libgtk4-layer-shell0 libwayland-client0
  elif command -v dnf >/dev/null 2>&1; then
    say "dnf: installing dependencies"
    $SU dnf install -y python3 python3-gobject python3-cairo gtk4 gtk4-layer-shell
  elif command -v xbps-install >/dev/null 2>&1; then
    say "xbps: installing dependencies"
    $SU xbps-install -Sy python3 python3-gobject python3-cairo gtk4 gtk4-layer-shell
  else
    warn "no known package manager found. Install by hand: GTK4, gtk4-layer-shell (with GObject typelib),"
    warn "PyGObject and pycairo for Python 3. Then re-run with --no-deps."
    return 1
  fi
}
if [ "$DEPS" = 1 ]; then
  install_deps || warn "dependency install failed or was skipped, continuing"
fi

# ---- copy files
say "installing to $PREFIX"
mkdir -p "$PREFIX/modules" "$PREFIX/examples" "$BIN" "$CONF"
install -m 755 "$SRC/mfutils.py" "$SRC/run.sh" "$PREFIX/"
install -m 644 "$SRC/desktop.py" "$SRC/phase3.py" "$SRC/widget_config.py" "$SRC/widget_engine.py" "$SRC/widget_visual_editor.py" "$SRC/phase5.py" "$SRC/phase6.py" "$PREFIX/"
install -m 644 "$SRC/ipc.py" "$SRC/config.py" "$SRC/schema.py" "$SRC/settings.py" "$SRC/settings_center.py" "$SRC/configuration_service.py" "$SRC/state.py" "$SRC/providers.py" "$PREFIX/"
install -m 644 "$SRC"/modules/*.py "$PREFIX/modules/"
install -m 644 "$SRC"/examples/*.toml "$PREFIX/examples/"
install -m 644 "$SRC/config.toml" "$SRC/style.css" "$PREFIX/"   # shipped defaults / fallback
ln -sf "$PREFIX/run.sh" "$BIN/mfutils"
ln -sf "$PREFIX/run.sh" "$BIN/pybar"        # old name keeps working (autostart lines, scripts)

# ---- the pre-rename install is replaced by this one
if [ "$PREFIX" = "$HOME/.local/share/mfutils" ] && [ -d "$HOME/.local/share/pybar" ]; then
  say "removing the old pybar install"; rm -rf "$HOME/.local/share/pybar"
fi

# ---- user config: carry over the pybar config once, then never overwrite edits
if [ ! -e "$CONF/config.toml" ] && [ -e "$OLDCONF/config.toml" ]; then
  say "migrating your config from $OLDCONF"
  for f in config.toml style.css; do [ -e "$OLDCONF/$f" ] && cp "$OLDCONF/$f" "$CONF/$f"; done
  [ -d "$OLDCONF/modules" ] && cp -r "$OLDCONF/modules" "$CONF/" || true
fi
for f in config.toml style.css; do
  if [ -e "$CONF/$f" ]; then echo "keeping existing $CONF/$f"
  else cp "$SRC/$f" "$CONF/$f"; echo "created $CONF/$f"; fi
done
mkdir -p "$CONF/modules"
if [ ! -e "$CONF/widgets.toml" ]; then
  cp "$SRC/examples/widgets.toml" "$CONF/widgets.toml"
  echo "created $CONF/widgets.toml"
fi
if [ ! -e "$CONF/desktop.toml" ] && [ -e "$SRC/examples/desktop.toml" ]; then
  cp "$SRC/examples/desktop.toml" "$CONF/desktop.toml"
  echo "created $CONF/desktop.toml"
fi
if [ ! -e "$CONF/services.toml" ] && [ -e "$SRC/examples/services.toml" ]; then
  cp "$SRC/examples/services.toml" "$CONF/services.toml"
  echo "created $CONF/services.toml"
fi

# ---- pywayland (workspaces module) in a venv that can still see the system PyGObject
if [ "$PYWL" = 1 ]; then
  say "setting up venv with pywayland"
  if python3 -m venv --system-site-packages "$PREFIX/venv" 2>/dev/null \
     && "$PREFIX/venv/bin/pip" install --quiet pywayland; then
    echo "pywayland installed"
  else
    rm -rf "$PREFIX/venv"
    warn "could not install pywayland; the workspaces module will be inactive (retry later without --no-deps)"
  fi
fi

# ---- sanity checks
say "checking"
PY="$PREFIX/venv/bin/python3"; [ -x "$PY" ] || PY=python3
"$PY" - <<'PYEOF' || warn "Python check failed; see message above"
import sys
if sys.version_info < (3, 11): sys.exit("need Python 3.11+ (tomllib), found %d.%d" % sys.version_info[:2])
try:
    import gi, cairo
    gi.require_version("Gtk", "4.0"); gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk, Gtk4LayerShell
    print("GTK4 + gtk4-layer-shell: ok")
    print("settings menu needs GTK 4.10+: %s" % ("ok" if Gtk.get_minor_version() >= 10 else "TOO OLD"))
except Exception as e:
    sys.exit("missing dependency: %s" % e)
try:
    import pywayland; print("pywayland: ok")
except ImportError:
    print("pywayland: not installed (workspaces module disabled)")
PYEOF

case ":$PATH:" in *":$BIN:"*) ;; *) warn "$BIN is not in your PATH; use the full path $BIN/mfutils (also in autostart)" ;; esac
say "done. Start: mfutils    Settings: mfutils settings (or mfutils configure)    Reload: mfutils reload"
