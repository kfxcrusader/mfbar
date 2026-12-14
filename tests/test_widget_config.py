import pathlib
import tempfile
import unittest

import widget_config


class WidgetConfigTests(unittest.TestCase):
    def test_shipped_widgets_file_is_valid(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        data = widget_config.load(str(root / "examples" / "widgets.toml"))
        self.assertIn("system", data["widgets"])

    def test_example_is_valid(self):
        import tomllib
        data = widget_config.validate(tomllib.loads(widget_config.example_text()))
        self.assertEqual(set(data["widgets"]), {"system", "shortcuts"})

    def test_accepts_state_and_progress_items(self):
        import tomllib
        data = widget_config.validate(tomllib.loads('''
[widgets.demo]
items = [
  { type = "state", key = "system.cpu" },
  { type = "progress", key = "system.memory", min = 0, max = 100 },
]
'''))
        self.assertEqual(len(data["widgets"]["demo"]["items"]), 2)

    def test_rejects_invalid_anchor(self):
        import tomllib
        with self.assertRaises(widget_config.WidgetConfigError):
            widget_config.validate(tomllib.loads('''
[widgets.demo]
anchor = "center"
'''))

    def test_rejects_unknown_item_type(self):
        import tomllib
        with self.assertRaises(widget_config.WidgetConfigError):
            widget_config.validate(tomllib.loads('''
[widgets.demo]
items = [{ type = "webview" }]
'''))

    def test_accepts_grid_and_nested_row_layout(self):
        import tomllib
        data = widget_config.validate(tomllib.loads('''
[widgets.demo]
layout = "grid"
columns = 2
items = [{ type = "row", items = [
  { type = "label", text = "A" },
  { type = "state", key = "system.cpu" },
] }]
'''))
        self.assertEqual(data["widgets"]["demo"]["layout"], "grid")

    def test_rejects_invalid_progress_range(self):
        import tomllib
        with self.assertRaises(widget_config.WidgetConfigError):
            widget_config.validate(tomllib.loads('''
[widgets.demo]
items = [{ type = "progress", key = "system.cpu", min = 10, max = 10 }]
'''))

    def test_button_requires_command(self):
        import tomllib
        with self.assertRaises(widget_config.WidgetConfigError):
            widget_config.validate(tomllib.loads('''
[widgets.demo]
items = [{ type = "button", label = "Click" }]
'''))

    def test_visual_editor_serializer_round_trips_nested_items(self):
        import tomllib
        data = {
            "widgets": {
                "preview": {
                    "title": "Preview",
                    "anchor": "bottom-left",
                    "width": 300,
                    "items": [
                        {"type": "label", "text": "Hello, world", "font_size": 16},
                        {"type": "row", "spacing": 6, "items": [
                            {"type": "state", "key": "system.cpu", "label": "CPU"},
                            {"type": "button", "label": "Open", "command": "mfutils control"},
                        ]},
                    ],
                }
            }
        }
        encoded = widget_config.serialize(data)
        decoded = widget_config.validate(tomllib.loads(encoded))
        self.assertEqual(decoded, data)

    def test_visual_editor_serializer_quotes_widget_names(self):
        import tomllib
        data = {"widgets": {"my widget": {"title": "A \\"quoted\\" title", "items": []}}}
        decoded = tomllib.loads(widget_config.serialize(data))
        self.assertEqual(decoded["widgets"]["my widget"]["title"], 'A "quoted" title')

    def test_save_is_atomic_and_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "widgets.toml"
            saved = widget_config.save_text(widget_config.example_text(), str(path))
            self.assertEqual(set(widget_config.load(str(path))["widgets"]), set(saved["widgets"]))
            self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()
