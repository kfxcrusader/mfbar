import pathlib
import tomllib
import unittest


class TemplateTests(unittest.TestCase):
    def test_all_example_configs_are_valid_toml(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for path in sorted((root / "examples").glob("*.toml")):
            with self.subTest(template=path.name):
                with path.open("rb") as stream:
                    data = tomllib.load(stream)
                self.assertIsInstance(data, dict)

    def test_multi_bar_template_defines_both_edges(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        with (root / "examples" / "multi-bar.toml").open("rb") as stream:
            data = tomllib.load(stream)
        self.assertEqual(set(data["bars"]), {"top", "bottom"})
        self.assertEqual(data["bars"]["top"]["style"]["position"], "top")
        self.assertEqual(data["bars"]["bottom"]["style"]["position"], "bottom")


if __name__ == "__main__":
    unittest.main()
