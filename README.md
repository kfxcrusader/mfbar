# mfutils

(Formerly pybar. The `pybar` command still works as an alias, and `bash install.sh` migrates your old config.)

A hackable Wayland desktop toolkit written in Python. It includes configurable status bars, a settings menu,
a reactive state store, system providers, named profiles, multiple bars and a control socket.

Bars support a bending edge, warped text, scrolling (marquee) modules, dropdown trays and plugins.
A normal setup uses one TOML config; named bar sections can define multiple independent bars.

Requires a compositor that supports `wlr-layer-shell` (dwl and its forks, Sway, Hyprland, KDE, ...),
GTK4, `gtk4-layer-shell`, PyGObject, pycairo and Python 3.11+. The `workspaces` module also needs
`pywayland` and a compositor that offers `ext-workspace-v1`.

## Install

```sh
bash install.sh              # packages (pacman/apt/dnf/xbps), files, venv with pywayland
bash install.sh --no-deps    # skip system packages
bash install.sh --no-pywayland
bash install.sh --uninstall [--purge]   # --purge also deletes ~/.config/mfutils
```

| What | Where |
|---|---|
| Program | `~/.local/share/mfutils/` |
| Launcher | `~/.local/bin/mfutils` |
| Your config | `~/.config/mfutils/config.toml` (never overwritten by the installer) |
| Your CSS | `~/.config/mfutils/style.css` |\n| Service settings | `~/.config/mfutils/services.toml` |
| Your plugins | `~/.config/mfutils/modules/*.py` |
| Ready-made presets | `~/.local/share/mfutils/examples/` |

Config lookup order: a path given as the first argument, then `~/.config/mfutils/config.toml`,
then the config in the install folder. The same order applies to `style.css`.

**Reload** after editing: `mfutils reload` or `pkill -USR1 -f mfutils.py`. The running process rebuilds the bar and trays in place; the control socket stays available.

**Autostart:** use the full path to the launcher, because autostart often has a minimal `PATH`:
`/home/YOU/.local/bin/mfutils`.

## How it works

- Each bar is a GTK4 window turned into a layer-shell surface, anchored to the top or bottom edge of its
  selected monitor, with an exclusive zone equal to `height` so windows don't cover it.
- Everything inside it is drawn by hand with Cairo in one drawing area: the bar shape, the module
  boxes and the text. That is what makes bending shapes and warped text possible.
- When something moves (a wave, a marquee), the bar redraws every frame. When nothing moves, it
  only redraws when a module's text changes.
- Modules are small Python objects. Each refreshes on its own timer. `exec` modules run their
  command in a background thread, so a slow command never freezes the bar.
- Dropdown trays are separate layer-shell windows with a slide animation.
- One TOML config describes all bars, modules and trays; each named bar can override the shared defaults.

## Unified Settings Center

`mfutils settings` and `mfutils configure` open the unified GTK4 Settings Center.
It provides one searchable navigation area for the bar, modules, widgets, desktop behavior,
gestures, keybinding reference and custom CSS. The overview also links to runtime tools such as
the Control Center, Screen Tools and visual Widget Editor.

Configuration remains in the existing TOML files under `~/.config/mfutils` so scripts and
manual edits remain compatible. Each section validates its data before saving and creates a
timestamped backup of the previous file under `~/.local/state/mfutils/config-backups`.
The Advanced TOML editor is available within each TOML section for options that are not yet
represented by dedicated controls. CSS has its own editor. The installer creates
`services.toml` on first install without overwriting an existing file. It controls notification
size/timing, launcher and clipboard dimensions/history limits, emoji layout, OSD timing, power
confirmation, night-light temperature, dynamic-island sizing/timing, screenshot/recording
destinations, and wallpaper transition behavior.

The Settings Center can be opened while the bar is not running; configuration files can still
be edited. Runtime actions and live bar reloads require the mfutils desktop process to be active.
The previous `mfutils widget-editor` and `mfutils screen-tools` commands remain available.

New profiles now include all supported configuration files (bar config, overrides, widgets,
desktop, gestures, keybinds and CSS). Older profiles remain compatible and do not erase settings
that they never contained.

## Settings menu and control commands

**`mfutils settings`** opens a window with toggles, sliders, color pickers and a Modules page (put each
module on the left, center, right, or turn it off). Changes are saved after you stop touching a control for
about 0.7 seconds, and the bar reloads itself.

The menu never edits `config.toml`. It writes `~/.config/mfutils/settings.toml`, which is layered over your
config: anything in settings.toml wins. That keeps your comments and hand-written parts safe. **Reset all** (or
deleting `settings.toml`) goes back to your plain config. Note that once the menu has saved a layout, later edits
to `[layout]` in `config.toml` are ignored until you reset.

**`mfutils COMMAND`** talks to the running instance through a socket (`$XDG_RUNTIME_DIR/mfutils.sock`):

| Command | What it does |
|---|---|
| `mfutils ping` | prints `pong` if it is running |
| `mfutils reload` | restarts the bar with the current config |
| `mfutils modules` | lists modules across all bars and their current text |
| `mfutils bars` | lists configured bars and their monitor/edge |
| `mfutils state` | prints the reactive state snapshot |
| `mfutils state system.cpu` | prints one state value |
| `mfutils profile list` | lists saved profiles |
| `mfutils profile save NAME` | saves all supported configuration files as a profile |
| `mfutils profile use NAME` | activates a profile and reloads |
| `mfutils profile delete NAME` | deletes a saved profile |
| `mfutils template list` | lists bundled TOML templates |
| `mfutils template use NAME` | backs up the current config, applies a template and reloads |
| `mfutils quit` | stops it |
| `mfutils help` | lists every command |

Phase 2, Phase 3 and Phase 4 desktop commands are documented below. You can bind any of them to a key in your compositor.

## Phase 2 desktop services

mfutils now includes a small desktop-services layer alongside the bar:

| Command | Purpose |
|---|---|
| `mfutils power` | Power menu with confirmation before lock, suspend, logout, reboot or power off |
| `mfutils osd MESSAGE` | Brief on-screen display |
| `mfutils launcher` | Search and launch installed desktop applications |
| `mfutils clipboard` | Search recent text clipboard history and copy an item back |
| `mfutils clipboard clear` | Delete stored clipboard history |
| `mfutils emoji` | Pick an emoji and copy it to the clipboard |
| `mfutils keybinds` | Search the keybinding cheatsheet |

The notification service registers `org.freedesktop.Notifications` on the session D-Bus. Applications that
use the freedesktop notification specification (including `notify-send`) can send notifications while
mfutils is running. If another notification daemon already owns that D-Bus name, mfutils leaves it alone.

Clipboard history uses `wl-paste` and `wl-copy` from `wl-clipboard`. It stores up to 50 recent text entries
under `~/.local/state/mfutils/clipboard.json`; it does not store images or other binary clipboard data.
Install `wl-clipboard` with your distribution's package manager if the clipboard command reports it missing.

Power actions can be customized in `config.toml`. Commands are argument arrays (or shell strings) and
the menu always asks for confirmation before running them:

```toml
[power]
lock = ["loginctl", "lock-session"]
suspend = ["systemctl", "suspend"]
logout = ["swindle", "msg", "action", "quit"]
reboot = ["systemctl", "reboot"]
poweroff = ["systemctl", "poweroff"]
```

The keybind viewer checks `~/.config/mfutils/keybinds.toml` first, then common Swindle/Niri config paths.
A portable explicit cheatsheet can be maintained with:

```toml
[keybinds]
"Super + T" = "Open terminal"
"Super + Space" = "Open mfutils launcher"
"Super + V" = "Open clipboard history"
"Super + E" = "Open emoji picker"
```

Bind commands in your compositor to `mfutils launcher`, `mfutils clipboard`, `mfutils emoji`,
`mfutils power`, and `mfutils keybinds`. The notification service and clipboard watcher start with
the main mfutils process and stop cleanly when it exits.

## Phase 3 desktop integration

Phase 3 adds an integrated control center and live desktop information surfaces:

| Command | Purpose |
|---|---|
| `mfutils control` | Open the control center for audio, display brightness, media, night light and system status |
| `mfutils media` | Open standalone MPRIS media controls |
| `mfutils telemetry` | Open a live system telemetry window |
| `mfutils widgets` | Toggle a small desktop clock/date/system widget |
| `mfutils nightlight [on|off|toggle]` | Enable or disable a warm color temperature |
| `mfutils island MESSAGE` | Show a compact top-center dynamic-island message |

The control center and telemetry reuse the shared `StateStore`. CPU, memory, battery, uptime and network
come from the existing providers. Audio volume is read and controlled with `wpctl`; display brightness
uses `brightnessctl`; MPRIS media controls use `playerctl`. Night light uses `gammastep` and applies a
4500K color temperature. These command-line utilities are optional: controls report unavailable values
when their helper is not installed. Install the relevant Fedora packages with:

```sh
sudo dnf install playerctl wireplumber brightnessctl gammastep
```

Desktop widgets are user-invoked with `mfutils widgets`; they are not forced onto the desktop at startup.
The dynamic island is currently a compact transient message surface, not yet a persistent media/status island.
Bars can opt into edge-triggered auto-hide with `[style]` options `auto_hide = true` and
`auto_hide_delay = 900`; the settings menu exposes both controls. The hidden bar leaves a narrow edge
trigger so it can be revealed again.

## Phase 4 declarative widget engine

Phase 4 includes a TOML-driven desktop widget runtime and a visual editor. The installer creates
`~/.config/mfutils/widgets.toml` on first install without overwriting an existing file.

| Command | Purpose |
|---|---|
| `mfutils widgets` | Toggle all enabled declarative desktop widgets |
| `mfutils widget-editor` | Open the visual widget editor |
| `mfutils widget-inspect` | Inspect live reactive state values and filter by key |

The visual editor has three main areas:

- **Element palette:** add labels, clocks, state values, progress bars, buttons, separators, spacers, and row/column/grid containers. Palette elements can be dragged onto the preview canvas or added with a click.
- **Desktop preview:** see the widget's approximate position based on its selected screen corner. Select an element to edit it; drag elements to reorder them, or use the move buttons.
- **Properties inspector:** change widget title, screen corner, layout, dimensions, monitor, spacing, colors and enabled state. Element properties include text, state keys, formats, commands, font size, weight, and container spacing.

Choose **Save and preview** to validate and write the changes to `widgets.toml`, then reload the active desktop widgets. The State Inspector remains available from the editor. The TOML file remains the source of truth and can still be edited by hand.

Example:

```toml
[widgets.system]
title = "SYSTEM"
anchor = "top-right"
width = 280
items = [
  { type = "clock", format = "%H:%M:%S" },
  { type = "state", key = "system.cpu", label = "CPU", format = "{}%" },
  { type = "progress", key = "system.memory", label = "Memory" },
  { type = "button", label = "Control Center", command = "mfutils control" },
]
```

The visual canvas is an editor preview, not a screenshot of the live desktop; use **Save and preview** to check the actual layer-shell result. Button commands are executed by the user's shell, so only add commands you trust. The editor writes normalized TOML when saving, so comments in the file are not retained.

## Phase 5 screen tools

Phase 5 begins with Wayland screenshot and recording tools, session locking, and display inspection.
The tools detect optional utilities at runtime; they do not require every feature to be installed.

| Command | Purpose |
|---|---|
| `mfutils screen-tools` | Open the screen tools window |
| `mfutils screenshot` | Capture the full screen with `grim` |
| `mfutils screenshot region` | Select and capture a region with `slurp` and `grim` |
| `mfutils record start` | Start a screen recording with `wf-recorder` |
| `mfutils record stop` | Stop and save the current recording |
| `mfutils displays` | List connected displays with `wlr-randr` |
| `mfutils lock` | Request that the current login session lock |
| `mfutils display OUTPUT OPTIONS` | Change display mode, position, scale or disable an output |
| `mfutils brightness [list|set PERCENT [DEVICE]]` | Inspect and set supported backlight devices |
| `mfutils icc [devices|profiles|assign DEVICE PROFILE]` | Inspect and assign installed ICC profiles |
| `mfutils gesture [list|set|remove ...]` | Configure touchpad gesture command bindings |
| `mfutils windows` | Open the window-aware switcher |
| `mfutils dock` | Open the compact running-window dock |
| `mfutils stack NAME` | Open a configured folder stack |
| `mfutils wallpaper [status|set IMAGE]` | Inspect or manually set the wallpaper |

Screenshots are saved under `~/Pictures/Screenshots`; recordings are saved under
`~/Videos/Recordings`. The file names include a timestamp. Install the optional Fedora packages with:

```sh
sudo dnf install grim slurp wf-recorder wlr-randr
```

The screen tools window includes display, backlight, ICC and gesture controls. Matching CLI examples:

```sh
mfutils displays
mfutils display eDP-1 --mode 1920x1080@60Hz --pos 0,0 --scale 1
mfutils display HDMI-A-1 --off
mfutils brightness list
mfutils brightness set 65
mfutils icc devices
mfutils icc profiles
mfutils icc assign DEVICE_ID PROFILE_ID
mfutils gesture set swipe-up-3 "mfutils control"
mfutils gesture list
mfutils gesture remove swipe-up-3
```

Display configuration uses `wlr-randr` and requires Swindle to expose the wlr-output-management
protocol. Check `mfutils displays` first and use exact output names and supported modes. A monitor
may briefly go blank when changing modes; keep a known-good recovery path available.
Backlight control uses `brightnessctl` and only works for devices exposing a controllable backlight;
it cannot control ordinary external-monitor brightness over every connection.

ICC inspection and profile assignment use `colormgr` from colord. Only installed profiles can be
assigned, and the display/colord service must expose the device. This does not create or calibrate
ICC profiles. RGB keyboard/peripheral lighting is not included because there is no universal Linux interface.

Gesture bindings are saved in `~/.config/mfutils/gestures.toml`. If `libinput-gestures-setup` is
installed, mfutils generates `~/.config/libinput-gestures.conf` and asks the daemon to restart.
Support depends on a compatible touchpad, libinput, permissions and the gesture daemon. Commands
are user-provided and execute when the matching gesture fires.

Locking delegates to `loginctl lock-session` and requires a working session-lock integration.

## Phase 6 advanced desktop integration

Phase 6 adds a compact window-aware dock/switcher, configurable folder stacks, per-workspace
wallpapers and time-based wallpaper rules. These features use compositor and wallpaper tools when
available; they do not require changing the existing bar configuration.

| Command | Purpose |
|---|---|
| `mfutils windows` | Show open windows and focus the selected one |
| `mfutils dock` | Open the compact running-window dock |
| `mfutils stack NAME` | Open a configured folder stack |
| `mfutils wallpaper status` | Show active wallpaper and detected workspace |
| `mfutils wallpaper set IMAGE` | Set a wallpaper immediately |

Configuration lives in `~/.config/mfutils/desktop.toml`. The installer creates it from
`examples/desktop.toml` only when it does not already exist, so existing customizations are preserved.

```toml
[wallpaper]
default = "~/Pictures/Wallpapers/default.jpg"

[wallpaper.workspaces]
"1" = "~/Pictures/Wallpapers/work.jpg"
"2" = "~/Pictures/Wallpapers/browsing.jpg"

[[wallpaper.time_rules]]
start = "07:00"
end = "18:00"
image = "~/Pictures/Wallpapers/day.jpg"

[stacks.downloads]
path = "~/Downloads"
```

Workspace rules use compositor workspace IDs. Time rules are checked in order and the first
matching rule wins; overnight ranges are supported. The wallpaper watcher checks for changes every
five seconds. Wallpaper application uses `swww` when installed, otherwise `swaybg`.

Install optional tools:

```sh
sudo dnf install swww
```

Window enumeration/focus supports the Niri command interface (`niri msg`) and the XWayland
`wmctrl` fallback. The window-aware dock is currently a popup rather than a permanently pinned
panel; a persistent dock needs reliable compositor activation and output/workspace events. Folder
stacks are GTK file popups; opening a folder launches the system file manager, while opening a file
uses its default application. These features gracefully report when their optional backend is missing.

## Config reference

A config can use `[style]`, `[bar_bend]`, `[text_bend]`, `[layout]`, `[modules.NAME]`,
`[trays.NAME]` and optional `[bars.NAME]` tables. Colors are `"#RRGGBB"` or `"#RRGGBBAA"` (the last two
digits are opacity).

### `[style]`

| Key | Default | Meaning |
|---|---|---|
| `position` | `"top"` | `"top"` or `"bottom"`. Trays open away from the bar. |
| `height` | `36` | Bar height in px. Use 14 to 20 for a thin bar. |
| `auto_hide` | `false` | Hide the bar until the pointer reaches its screen edge. |
| `auto_hide_delay` | `900` | Milliseconds to wait before hiding after the pointer leaves. |
| `font` | `"Sans 10"` | A Pango font string, such as `"monospace 7"`. The size has to fit the height. |
| `bg` | `#11111bf2` | Bar background. |
| `bg2` | none | If set, the bar becomes a vertical gradient from `bg` to `bg2`. |
| `fg` | `#cdd6f4` | Default text color. |
| `border` | `#89b4fa` | Color of the line along the bar's edge. |
| `border_width` | `0` | Width of that line. `0` means none. |
| `pills` | `true` | Draw a box behind every module. |
| `pill_bg` | `#313244` | Box color. |
| `hover_bg` | `#45475a` | Box color under the mouse. The hover box shows even when `pills = false`. |
| `pill_inset` | `6` | Space above and below each box. Use 1 or 2 on a thin bar. |
| `radius` | `12` | Box corner roundness. `0` gives square corners. |
| `gap` | `6` | Space between boxes. |
| `margin` | `12` | Space at the left and right ends of the bar. |
| `padding` | `10` | Space inside each box, on the left and right of the text. |

### `[bar_bend]`: the bar's curved edge

| Key | Meaning |
|---|---|
| `kind` | `"none"` (flat), `"arc"` (bulges in the middle) or `"wave"` (ripples). |
| `amplitude` | How far the edge moves, in px. |
| `frequency` | Waves across the screen width. Only for `wave`. |
| `speed` | Animation speed in radians per second. `0` means static. |

The window grows by twice the amplitude to make room, but only `height` px are reserved, and
the extra area lets clicks through.

### `[text_bend]`: warped text

Text is converted to outlines and each point is moved up or down following a curve.

| Key | Meaning |
|---|---|
| `follow_bar` | `true` makes the text use the same curve as `[bar_bend]` (same kind, frequency, speed) so it rides the edge. |
| `kind`, `frequency`, `speed` | Same as `[bar_bend]`. Only needed when `follow_bar` is off. |
| `amplitude` | How far the text moves, in px. The text's own value always wins. |

Warping costs more CPU than plain text, so keep it to small amplitudes and short text. Leave out the
whole section for crisp text.

### `[layout]`

```toml
[layout]
left = ["workspaces", "media"]
center = ["clock"]
right = ["cpu", "ram"]
```

Each entry is a module name. A module with empty text is hidden, and so is its box.

### `[modules.NAME]`

`NAME` is whatever you call it in `[layout]`. If you leave out `type`, the name is used as the type,
so `cpu` works without a block. Options common to every module:

| Key | Meaning |
|---|---|
| `type` | `clock`, `cpu`, `ram`, `battery`, `network`, `exec`, `workspaces`, `uptime` (example plugin), `combo`, or any plugin. |
| `format` | Wraps the text. `{}` is replaced by the value, for example `"cpu {}"`. |
| `interval` | Seconds between refreshes. |
| `color` | Text color for this module. |
| `bg` | Box color for this module. |
| `pill` | `true` or `false`. Overrides `pills` for this module. |
| `padding` | Overrides the inner padding for this module. |
| `tray` | Name of a `[trays.NAME]` to open when the module is clicked. |
| `on_click`, `on_middle`, `on_right` | Shell command for a left, middle or right click. |
| `on_scroll_up`, `on_scroll_down` | Shell command for the scroll wheel while the mouse is over the module. |

**Built-in types**

| Type | Options | Default interval |
|---|---|---|
| `clock` | `fmt`: a `strftime` pattern, default `"%a %d %b  %H:%M"` | 1 |
| `cpu` | none | 2 |
| `ram` | none | 3 |
| `battery` | none (shows nothing without a battery) | 30 |
| `network` | none; shows the active interface or offline | event-driven |
| `exec` | `cmd`: shell command, whose first-line output becomes the text | 2 |
| `workspaces` | `active`, `idle`, `urgent` (glyphs), `names = true` for names instead of dots | event-driven |
| `uptime` | none | 30 |
| `combo` | `modules` and `separator`, described below | 1 |

**Scrolling text** applies to any module:

| Key | Default | Meaning |
|---|---|---|
| `max_width` | none | Width of the viewport in px. If the text is wider than this, it slides. |
| `always_scroll` | `false` | Slide even when the text fits. If `max_width` is missing, 200 is used. |
| `scroll_speed` | `40` | Pixels per second. |
| `scroll_gap` | `40` | Empty space between one copy of the text and the next. |
| `direction` | `"left"` | `"left"` or `"right"`. |
| `fill` | `false` | Stretch the module over all the free width on the bar. Combine it with `always_scroll`. A `fill` module in `center` starts right after the left modules. |

A scrolling module's text moves, so a click's position inside it no longer matches the text. That is why
`workspaces` shouldn't scroll.

**`combo`: one long text from several modules**

```toml
[modules.strip]
type = "combo"
modules = ["msg", "cpu", "ram", "clock"]   # order matters; each needs its own block or built-in type
separator = "   •   "
fill = true
always_scroll = true
```

The listed modules are not placed in `[layout]`. Only the combo is. Each child keeps its own `format` and
`interval`. A child's scroll options, clicks and tray are ignored, because the combo is the box that
users see and click.

### `[trays.NAME]`: dropdown panels

```toml
[trays.audio]
width = 300
[[trays.audio.widgets]]
type = "slider"
label = "Vol"
get = "wpctl get-volume @DEFAULT_AUDIO_SINK@ | awk '{print $2*100}'"
cmd = "wpctl set-volume @DEFAULT_AUDIO_SINK@ {}%"
[[trays.audio.widgets]]
type = "button"
label = "Mute"
cmd = "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"
```

| Key | Default | Meaning |
|---|---|---|
| `width` | `320` | Tray width in px. |
| `gap` | `0` | Extra distance between the bar and the tray. |
| `duration` | `220` | Slide animation time, in ms. |
| `autoclose` | `true` | Close 0.6 s after the mouse leaves. |

Widget types (each one is a `[[trays.NAME.widgets]]` block):

| Type | Keys |
|---|---|
| `label` | `text`, or `exec` (command whose output is shown, refreshed each time the tray opens), `mono = true` for a monospace font |
| `button` | `label`, `cmd` |
| `buttons` | `items = [{ label = "Lock", cmd = "..." }, ...]` |
| `slider` | `label`, `min` (0), `max` (100), `get` (command that prints the current value), `cmd` (where `{}` is the new value) |

A tray appears under the module that opened it, centered on it and kept on screen. Only one is open at a
time. It closes when you click the module again, press Escape, or move the mouse away.

### Styling trays: `style.css`

Trays are normal GTK widgets, so they are styled with CSS. Useful selectors: `window.mfutils`,
`window.tray`, `window.tray-up` (a tray above a bottom bar), `.tray-body`, `.tray-label`,
`.tray-label.mono`, `.tray-body button`, `.tray-body scale`.

## Reactive state and providers

Every running instance owns one shared, thread-safe state store. Values are published under names such as
`system.cpu`, `system.memory`, `system.battery`, `system.uptime`, `system.clock` and `system.network`.
Module text is published under `bars.BAR_NAME.modules.MODULE_NAME`; `modules.MODULE_NAME` is also
available as a convenience alias. The built-in providers update system values automatically; consumers
can subscribe instead of polling the same system information themselves.

Plugin modules receive `self.state` and can use `self.watch(key, callback, immediate=False)`,
`self.publish(key, value)` and `self.unwatch_all()`. A callback receives `(key, value, version)`.
Provider callbacks run on the GTK main loop. If a plugin publishes from its own worker thread, marshal GTK
updates through `GLib.idle_add`.

```python
@module("cpu_label")
class CpuLabel(Module):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.watch("system.cpu", self.on_cpu)

    def on_cpu(self, key, value, version):
        self.set(f"CPU {value}%")
```

## Profiles and templates

Profiles are named snapshots of `config.toml` and `settings.toml`, stored under
`~/.config/mfutils/profiles/`. Activating a profile backs up the current files before replacing them.
Bundled templates live in `~/.local/share/mfutils/examples/`; applying one backs up the current config and
clears the settings overlay so the template is not masked by older settings.

```sh
mfutils profile save work
mfutils profile list
mfutils profile use work
mfutils template list
mfutils template use developer
```

## Multiple bars

The original root-level config remains a single-bar configuration. To define multiple bars, add one or more
named `[bars.NAME]` tables. Each bar inherits the root config and can override `monitor`, `style`,
`layout`, `modules` or `trays`. Monitor numbers are zero-based. For example:

```toml
[bars.top]
monitor = 0

[bars.top.style]
position = "top"
height = 32

[bars.top.layout]
left = ["workspaces"]
center = ["clock"]
right = ["battery"]

[bars.bottom]
monitor = 0

[bars.bottom.style]
position = "bottom"
height = 28

[bars.bottom.layout]
left = ["cpu", "ram"]
center = []
right = ["clock"]
```

See `examples/multi-bar.toml` for a complete configuration. Each bar has its own module instances and trays,
while all bars share the same reactive state store.

## Writing a plugin module

Drop a `.py` file into `~/.config/mfutils/modules/`. These names are available without importing:
`module`, `Module`, `sh` (run a command and return its output), `run` (start a command), `GLib`.

```python
@module("uptime")
class Uptime(Module):
    interval = 30
    def update(self):
        s = float(open("/proc/uptime").read().split()[0])
        self.set(f"up {int(s // 3600)}h{int(s % 3600 // 60):02d}m")
```

Use it with `type = "uptime"`. Optional hooks: `press(self, x, button)` and `wheel(self, dy)`.
Call `self.set(text)` from the main thread, or via `GLib.idle_add(self.set, text)` from a worker thread.

## Presets

`examples/ultrathin.toml`, `thin.toml`, and `one-strip.toml` are complete configs. Use one with:

```sh
cp ~/.local/share/mfutils/examples/one-strip.toml ~/.config/mfutils/config.toml
pkill -USR1 -f mfutils.py
```

## Troubleshooting

- **Nothing appears:** run `mfutils` in a terminal and read the output. A second copy of `mfutils` just exits
  because the bar is single-instance, so run `pkill -f mfutils.py` first.
- **Doesn't start from autostart:** use the full path to the launcher (see Install).
- **`Gdk-WARNING ... portal` lines:** harmless. They mean `xdg-desktop-portal` isn't running.
- **Workspaces module empty:** it needs `pywayland` and a compositor with `ext-workspace-v1`.
  The terminal prints which of the two is missing.
- **Text clipped at the top or bottom:** raise `height` or lower the font size.
- **A module disappears:** its text is empty, for example nothing is playing or an `exec` command failed.

## Current limits

Bars can be placed on the top or bottom edge of a selected monitor. A StatusNotifier system tray is still
planned for a later phase. Notification actions and image attachments are not yet implemented; current
notifications support text summaries and bodies.
