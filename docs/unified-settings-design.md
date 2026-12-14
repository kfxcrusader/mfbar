# Unified Configuration & Settings Center

## Goal

Make mfutils approachable without removing its power. A user should be able to install mfutils, open one application, and configure every supported feature without needing to hand-edit TOML or remember separate commands.

This work supersedes the paused compositor-integration track. No new desktop features should be added until the configuration experience is coherent.

## Current configuration audit

The current project has several independent configuration surfaces:

- `config.toml`: bars, layout, modules, trays, power actions and style.
- `settings.toml`: overlay written by the existing bar settings window.
- `widgets.toml`: declarative desktop widgets.
- `desktop.toml`: wallpapers and folder stacks.
- `gestures.toml`: gesture bindings.
- `keybinds.toml`: optional keybinding reference.
- `style.css`: advanced visual overrides.
- Profiles currently save `config.toml` and `settings.toml`, but not every other configuration file.

The existing GUI tools are split between `mfutils settings`, `mfutils widget-editor`, and `mfutils screen-tools`. Control Center and other service windows are separate runtime surfaces.

## Design decisions

1. **One application, not one giant page.** Build a single Settings Center with a searchable navigation sidebar and focused pages. Keep the existing runtime surfaces (launcher, control center, media controls, notification popups) as runtime features, not settings pages.
2. **TOML remains the user-facing format.** It is readable, portable, scriptable, and does not require users to learn Python.
3. **Keep existing files working during migration.** The first implementation should read and write the existing files safely. Do not silently discard user settings or comments. A later migration can offer an explicit "consolidate configuration" action.
4. **A shared configuration registry.** Each feature domain registers its file, schema, defaults, validation, UI page and apply/reload behavior. Adding a new feature should mean adding a domain definition, not rewriting the whole Settings Center.
5. **Beginner-friendly controls with advanced access.** Use labels, descriptions, sensible defaults, inline validation, reset-to-default controls, and contextual help. Put raw TOML/CSS editing behind an Advanced section.
6. **Preview before applying where practical.** Visual settings and widgets should have previews. Risky actions such as display mode changes must be explicit and explain how to recover.
7. **Transactional saves and backups.** Validate all changed files before writing, write atomically, create timestamped backups, and avoid partial multi-file updates.
8. **Feature availability awareness.** Show optional dependencies and compositor support as detected capabilities, not confusing empty controls.

## Settings Center information architecture

- **Overview**: service status, enabled components, missing optional dependencies, quick actions.
- **Bar**: position, size, auto-hide, edge shape, spacing, margins and multiple-bar management.
- **Modules**: enable/disable, placement, ordering, module-specific settings and custom modules.
- **Appearance**: colors, typography, shapes, borders, CSS and theme presets.
- **Trays**: dropdown tray contents, layout, behavior and styling.
- **Desktop widgets**: manage widgets and open the existing visual widget editor inside this workflow.
- **Desktop**: wallpapers, workspace rules, time rules and folder stacks.
- **Services**: notifications, OSD, launcher, clipboard, emoji, power menu and keybind reference.
- **System & hardware**: audio, brightness, night light, display arrangement, ICC profiles and screen tools.
- **Input**: gestures and keybind reference.
- **Profiles & backup**: save/restore complete profiles, import/export configuration bundles, reset individual sections.
- **Advanced**: per-file TOML editor, CSS editor, custom module paths and diagnostics.

## Delivery plan

### Milestone 1 — Configuration foundation
- Add a domain registry describing all existing configuration files and their owners.
- Add a unified configuration service that loads, validates, backs up and atomically saves multiple domains.
- Make profile save/restore include every configuration domain.
- Add migration and recovery tests; never overwrite a user's existing files on install.

### Milestone 2 — Unified Settings Center
- Replace the separate settings entry point with one GTK4 application and searchable navigation.
- Bring bar settings and module configuration into the central application.
- Add overview, diagnostics, save/apply status and per-section reset.
- Keep old commands working as aliases during transition.

### Milestone 3 — Bring every feature into the center
- Add pages for widgets, desktop, services, screen/hardware and input.
- Integrate the widget visual editor as a page/workflow instead of a separate application.
- Ensure every configurable option in the existing TOML files has a GUI control or a clearly documented Advanced editor.

### Milestone 4 — Extensibility and polish
- Make domain registration the documented extension interface.
- Add theme/profile import/export with validation and safe previews.
- Add dependency/capability indicators, contextual help, previews and accessible keyboard navigation.
- Update documentation and installer, then test on a real desktop before merging.

## Compatibility requirements

- Existing `mfutils settings`, `mfutils widget-editor`, and `mfutils screen-tools` commands remain functional during transition.
- Existing TOML files are preserved and loaded.
- GUI edits must not break comments or unknown extension keys where possible. If a particular editor cannot preserve comments, it must warn before rewriting that file.
- Existing profiles must continue to load; new profiles should include all configuration domains.
- The Settings Center must work when mfutils is not currently running; applying runtime changes should gracefully explain when a restart is needed.

## Acceptance criteria

- A user can configure every existing feature from the Settings Center without opening a terminal.
- The Settings Center makes it obvious which features are enabled, available, unavailable, or require optional packages/compositor support.
- Saving one section does not erase unrelated settings.
- Invalid changes are rejected with actionable messages and do not corrupt the previous configuration.
- Complete profiles include every configuration file and can be restored safely.
- The existing CLI remains a supported advanced interface.
