"""Run from the repository root with python3 -m unittest discover -s tests."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.kinds import themes_desktop as themes


class DesktopThemeChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "sample"
        self.folder.mkdir()
        self.enterContext(patch.object(themes, "FOLDER", self.folder.parent))

    def manifest(self, extra="", api=2):
        path = self.folder / "theme.toml"
        path.write_text(f"""
id = "sample"
name = "Sample"
author = "Heronite"
license = "MIT"
description = "A desktop theme."
kind = "desktop"
version = "1.0.0"
api = {api}
[palette.dark]
page = "#111111"
panel = "#222222"
lift = "#333333"
text = "#ffffff"
muted = "#cccccc"
accent = "#aaffff"
{extra}
""", encoding="utf-8")
        return themes.check_manifest(self.folder)[0]

    def layout(self, kind, xml, api=2):
        path = self.folder / f"{kind}.xml"
        path.write_text(xml, encoding="utf-8")
        return themes.check_layout(self.folder, path, kind, {}, api)

    def test_api_and_control_radius(self):
        self.assertEqual(self.manifest(api=1)["api"], 1)
        for api in (0, 3, "true", "1.0"):
            with self.subTest(api=api), self.assertRaisesRegex(SystemExit, "api must"):
                self.manifest(api=api)
        for value in (0, 8.5, 24):
            self.manifest(f"[geometry]\ncontrol_radius = {value}")
        for value in (-1, 24.1, "false", '"10"'):
            with self.subTest(value=value), self.assertRaisesRegex(SystemExit, "control_radius"):
                self.manifest(f"[geometry]\ncontrol_radius = {value}")
        with self.assertRaisesRegex(SystemExit, "requires api = 2"):
            self.manifest("[geometry]\ncontrol_radius = 6", api=1)

    def test_layout_glass(self):
        self.manifest("[glass]\nlayout_opacity = 0.5")
        for value in (0.1, 1.2, "true"):
            with self.assertRaisesRegex(SystemExit, "layout_opacity"):
                self.manifest(f"[glass]\nlayout_opacity = {value}")
        with self.assertRaisesRegex(SystemExit, "requires api = 2"):
            self.manifest("[glass]\nlayout_opacity = 0.5", api=1)

    def test_game_title_size(self):
        xml = '<col><widget id="game.title" size="46"/></col>'
        self.layout("focus", xml)
        for bad in (xml.replace("46", "10"), xml.replace("46", "200"), xml.replace("game.title", "game.overview")):
            with self.assertRaisesRegex(SystemExit, "size"):
                self.layout("focus", bad)
        with self.assertRaisesRegex(SystemExit, "api = 2"):
            self.layout("focus", xml, api=1)

    def test_native_tabs(self):
        self.manifest('[interface]\ntabs = ["downloads", "stats", "recomps", "software", "settings"]')
        for value in ('"stats"', '["collection"]', '["ext:custom"]', '["unknown"]', '[12]'):
            with self.subTest(tabs=value), self.assertRaisesRegex(SystemExit, "interface.tabs"):
                self.manifest(f"[interface]\ntabs = {value}")
        self.layout(
            "shell",
            '<col><widget id="nav.menu_button"/><widget id="nav.tabs"/><widget id="search.box"/>'
            '<widget id="ext.header_actions"/><widget id="library.body"/></col>',
        )

    def test_grid_options(self):
        for columns, gap, drawer in [(2, "tight", "bar"), (8, "normal", "overlay"), (16, "loose", "reflow")]:
            self.manifest(f'[grid]\ncolumns = {columns}\ngap = "{gap}"\ndrawer = "{drawer}"')
        for invalid in ("columns = 1", "columns = 17", "columns = 2.5", "columns = true", 'gap = "wide"',
                        'drawer = "float"', 'drawer = ["bar"]', 'rows = 2'):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(SystemExit, "grid"):
                self.manifest(f"[grid]\n{invalid}")

    def test_grid_expanded_width(self):
        for width in (480, 1200, 1600):
            self.manifest(f"[grid]\nexpanded_width = {width}")
        for width in (479, 1601, 804.5, "true"):
            with self.subTest(width=width), self.assertRaisesRegex(SystemExit, "grid.expanded_width"):
                self.manifest(f"[grid]\nexpanded_width = {width}")
        with self.assertRaisesRegex(SystemExit, "requires api = 2"):
            self.manifest("[grid]\nexpanded_width = 1200", api=1)

    def test_widgets_and_conditions_follow_the_api_and_target(self):
        self.layout("card", '<stack><widget id="card.cover"/><widget id="card.ext_badges"/></stack>', api=1)
        self.layout("focus", '<col><widget id="game.media"/><widget id="game.links"/></col>', api=1)
        for kind in ("focus", "drawer"):
            self.layout(
                kind,
                f'<col><widget id="ext.region.{kind}_panels"/><tabs><tab id="dlc" label="@dlc">'
                '<widget id="game.dlc"/></tab></tabs></col>',
            )
            for node in (
                '<when expr="panel.width >= 620 &amp;&amp; game.has_hero"/>',
                '<when expr="!game.has_cover"/>',
                '<widget id="game.play_stats"/>',
                '<widget id="game.install_health"/>',
            ):
                self.layout(kind, f"<col>{node}</col>")
                with self.subTest(kind=kind, node=node), self.assertRaisesRegex(SystemExit, "requires api = 2"):
                    self.layout(kind, f"<col>{node}</col>", api=1)
        for widget in ("game.media", "game.links"):
            xml = f'<col><widget id="{widget}"/></col>'
            self.layout("drawer", xml)
            with self.subTest(widget=widget), self.assertRaisesRegex(SystemExit, "requires api = 2"):
                self.layout("drawer", xml, api=1)
        for node in (
            '<widget id="game.play_stats"/>',
            '<widget id="ext.region.drawer_panels"/>',
            '<when expr="panel.height == 40"/>',
            '<when expr="game.has_covers"/>',
        ):
            with self.subTest(node=node), self.assertRaises(SystemExit):
                self.layout("card", f"<col>{node}</col>")

    def test_window_height_requires_api_two_in_every_layout(self):
        for kind in ("shell", "focus", "drawer", "card"):
            body = '<widget id="header.bar"/><widget id="library.body"/>' if kind == "shell" else ""
            xml = f'<col>{body}<when expr="window.width >= 1200 &amp;&amp; window.height &lt; 800"/></col>'
            with self.subTest(kind=kind):
                self.layout(kind, xml)
                with self.assertRaisesRegex(SystemExit, "window.height requires api = 2"):
                    self.layout(kind, xml, api=1)
                self.layout(kind, xml.replace("window.height", "window.width"), api=1)
                with self.assertRaisesRegex(SystemExit, "unknown variable"):
                    self.layout(kind, xml.replace("window.height", "window.heights"))

    def test_paints_and_limits(self):
        self.layout("focus", '<panel width="full" bg="gradient(90deg, $play/10, $border)" radius="$full"/>')
        for xml in (
            '<panel bg="$play/101"/>',
            '<panel radius="$border"/>',
            '<col>' * 25 + '</col>' * 25,
            '<col>' + '<spacer/>' * 256 + '</col>',
        ):
            with self.subTest(xml=xml[:40]), self.assertRaises(SystemExit):
                self.layout("focus", xml)

    def test_font_limits(self):
        fonts = self.folder / "fonts"
        fonts.mkdir()
        extra = '[fonts]\ndisplay = { family = "Example", file = "fonts/title.ttf" }'
        with self.assertRaisesRegex(SystemExit, "fonts.display"):
            self.manifest(extra)
        (fonts / "title.ttf").write_bytes(b"x" * themes.MAX_FONT)
        self.manifest(extra)
        with (fonts / "title.ttf").open("ab") as f:
            f.write(b"x")
        with self.assertRaisesRegex(SystemExit, "bytes"):
            self.manifest(extra)
        for n in range(4):
            (fonts / f"{n}.otf").write_bytes(b"x")
        with self.assertRaisesRegex(SystemExit, "4 font files"):
            self.manifest(extra)
