import pathlib
import tomllib
import unittest


class Phase6ExampleConfigTests(unittest.TestCase):
    def test_desktop_example_has_all_phase6_sections(self):
        path = pathlib.Path(__file__).parents[1] / "examples" / "desktop.toml"
        with path.open("rb") as stream:
            config = tomllib.load(stream)
        self.assertIn("default", config["wallpaper"])
        self.assertIn("workspaces", config["wallpaper"])
        self.assertTrue(config["wallpaper"]["time_rules"])
        self.assertIn("downloads", config["stacks"])
        self.assertTrue(config["stacks"]["downloads"]["path"])


if __name__ == "__main__":
    unittest.main()
