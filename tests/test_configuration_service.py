import pathlib
import tempfile
import tomllib
import unittest
from unittest import mock

import configuration_service as service\nimport config as app_config


class ConfigurationServiceTests(unittest.TestCase):
    def test_registry_covers_every_existing_configuration_file(self):
        files = {item["path"].rsplit("/", 1)[-1] for item in service.available_domains()}
        self.assertEqual(files, {
            "config.toml", "settings.toml", "widgets.toml", "desktop.toml",
            "gestures.toml", "keybinds.toml", "services.toml", "style.css",
        })

    def test_toml_serializer_round_trips_nested_tables_and_inline_arrays(self):
        original = {
            "style": {"height": 36, "auto_hide": False, "font": "JetBrains Mono"},
            "layout": {"left": ["workspaces", "clock"]},
            "widgets": {"system": {"items": [
                {"type": "clock", "format": "%H:%M"},
                {"type": "state", "key": "system.cpu", "enabled": True},
            ]}},
        }
        encoded = service.dump_toml(original)
        self.assertEqual(tomllib.loads(encoded), original)

    def test_invalid_toml_is_rejected_before_save(self):
        with self.assertRaises(ValueError):
            service.validate_domain("bar", "[broken\nvalue = true")

    def test_widget_schema_validation_is_reused(self):
        with self.assertRaises(Exception):
            service.validate_domain("widgets", "[widgets.bad]\nanchor = 'middle'")

    def test_save_creates_backup_and_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            old_conf, old_backups = service.CONF, service.BACKUPS
            try:
                service.CONF = pathlib.Path(directory) / "config"
                service.BACKUPS = pathlib.Path(directory) / "backups"
                path = service.domain_path("desktop")
                path.parent.mkdir(parents=True)
                path.write_text("[stacks.old]\npath = '~/Old'\n")
                service.save_domain("desktop", "[stacks.new]\npath = '~/New'\n")
                self.assertIn("new", tomllib.loads(path.read_text())["stacks"])
                backups = list(service.BACKUPS.glob("*.toml"))
                self.assertEqual(len(backups), 1)
                self.assertIn("old", tomllib.loads(backups[0].read_text())["stacks"])
            finally:
                service.CONF, service.BACKUPS = old_conf, old_backups

    def test_multi_save_validates_every_file_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            old_conf = service.CONF
            try:
                service.CONF = pathlib.Path(directory)
                with self.assertRaises(ValueError):
                    service.save_many({
                        "desktop": "[wallpaper]\ndefault = '~/valid.jpg'",
                        "widgets": "[widgets.bad]\nanchor = 'middle'",
                    })
                self.assertFalse((pathlib.Path(directory) / "desktop.toml").exists())
            finally:
                service.CONF = old_conf

    def test_shipped_service_defaults_are_valid(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        data = service.validate_domain("services", (root / "examples" / "services.toml").read_text())
        self.assertEqual(data["night_light"]["color_temperature"], 4500)
        self.assertEqual(data["clipboard"]["max_items"], 50)

    def test_service_settings_reject_unsafe_numeric_ranges(self):
        with self.assertRaises(ValueError):
            service.validate_domain("services", "[notifications]\\nwidth = 20")

    def test_complete_profiles_include_service_and_widget_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            conf = root / "config"
            profiles = root / "profiles"
            conf.mkdir()
            (conf / "config.toml").write_text("[style]\\nheight = 40\\n")
            (conf / "widgets.toml").write_text("[widgets.test]\\nenabled = true\\n")
            (conf / "services.toml").write_text("[notifications]\\nwidth = 420\\n")
            old_values = (app_config.CONF, app_config.SETTINGS, app_config.PROFILES)
            try:
                app_config.CONF = str(conf)
                app_config.SETTINGS = str(conf / "settings.toml")
                app_config.PROFILES = str(profiles)
                self.assertIn("saved complete", app_config.save_profile("desktop"))
                saved = profiles / "desktop"
                self.assertTrue((saved / "widgets.toml").is_file())
                self.assertTrue((saved / "services.toml").is_file())
                (conf / "services.toml").write_text("[notifications]\\nwidth = 300\\n")
                app_config.use_profile("desktop")
                self.assertIn("width = 420", (conf / "services.toml").read_text())
            finally:
                app_config.CONF, app_config.SETTINGS, app_config.PROFILES = old_values

    def test_css_accepts_plain_text_and_rejects_nul(self):
        self.assertEqual(service.validate_domain("appearance", "window { color: white; }"),
                         "window { color: white; }")
        with self.assertRaises(ValueError):
            service.validate_domain("appearance", "bad\x00css")


if __name__ == "__main__":
    unittest.main()
