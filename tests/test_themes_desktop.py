"""Run from the repository root with python3 -m unittest discover -s tests."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import addons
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

    def test_page_is_optional_in_archives_and_separate_in_the_index(self):
        self.manifest()
        (self.folder / "LICENSE").write_text("MIT")
        layouts = self.folder / "layouts"
        layouts.mkdir()
        for target in ("focus", "drawer", "card"):
            (layouts / f"{target}.xml").write_text("<col/>")
        (layouts / "shell.xml").write_text('<col><widget id="header.bar"/><widget id="library.body"/></col>')
        with patch.object(themes, "check_preview", side_effect=[b"preview", None] * 2):
            legacy = themes.entry(self.folder, "", "", None)
            self.assertNotIn("extraLayouts", legacy)
            (layouts / "page.xml").write_text(
                '<col><defs><component id="body"><widget id="page.content"/></component></defs>'
                '<text template="{page.title}"/><use component="body"/></col>'
            )
            clone = self.folder.parent / "copy" / "sample"
            addons.unpack(themes.pack(self.folder), clone)
            new = themes.entry(clone, "", "", None)
        self.assertEqual(new["layouts"], ["card", "drawer", "focus", "shell"])
        self.assertEqual(new["layouts"], legacy["layouts"])
        self.assertEqual(new["extraLayouts"], ["page"])
        (layouts / "other.xml").write_text("<col/>")
        with self.assertRaisesRegex(addons.Fail, "other.xml"):
            addons.unpack(themes.pack(self.folder), self.folder.parent / "other")

    def test_page_needs_its_content_and_has_no_focused_game(self):
        page = '<col><widget id="page.content"/>{}</col>'
        self.layout("page", page.format('<button action="settings.extensions"/><when expr="view.filtered"/>'))
        with self.assertRaisesRegex(SystemExit, "page.content"):
            self.layout("page", "<col/>")
        with self.assertRaisesRegex(SystemExit, "api = 2"):
            self.layout("page", page.format(""), api=1)
        for node in ('<when expr="game.status"/>', '<text template="{game.title}"/>',
                     '<button action="game.settings"/>', '<meter field="game.year"/>'):
            with self.subTest(node=node), self.assertRaises(SystemExit):
                self.layout("page", page.format(node))
        with self.assertRaisesRegex(SystemExit, "not a focus widget"):
            self.layout("focus", page.format(""))

    def test_new_controls_require_api_two_even_inside_inactive_branches(self):
        for node in ('<text template="{game.title}"/>', '<text value="X" font="display"/>',
                     '<text value="X" lines="1"/>', '<button action="view.grid"/>',
                     '<meter field="game.score"/>', '<when expr="view.sort == \'title\'"/>',
                     '<when expr="state.show-more"/>', '<panel width="50%"/>', '<text value="X" font="ui"/>',
                     '<when expr="true" height="50%"/>', '<spacer width="10%"/>'):
            xml = f'<col><when expr="false">{node}</when></col>'
            with self.subTest(node=node):
                self.layout("focus", xml)
                with self.assertRaisesRegex(SystemExit, "api = 2"):
                    self.layout("focus", xml, api=1)
        self.layout("card", '<col><text value="{literal}"/></col>', api=1)

    def test_text_formats_fonts_and_target_scopes(self):
        self.layout("card", '<col><text template="{game.title} · {game.caption} · {game.copies|number}" lines="12"/></col>')
        self.layout("drawer", '<col><text template="{game.year} {game.score|percent} {state.more} {ext.my-id.game.hours|hours}"'
                    ' font="mono" color="$ext.my-id.tint/40" weight="bold" size="6"/></col>')
        for attr in ('template="{game.title}" value="X"', 'template="{game.typo}"', 'template="{}"',
                     'template="{game.title|eval}"', 'template="{game.title}}"', 'template="{game.{title}}"',
                     'template="{game.title"', 'template="}"', 'template="{ext.id.}"', 'template="{game.copies}"',
                     'value="X" lines="13"', 'value="X" lines="0"', 'value="X" size="97"', 'value="X" font="url"',
                     'value="X&#x202e;"', 'value=""', 'value="' + 'a' * 121 + '"'):
            with self.subTest(attr=attr), self.assertRaises(SystemExit):
                self.layout("drawer", f'<col><text {attr}/></col>')
        for key in ("game.score", "library.visible", "state.more"):
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.layout("card", f'<col><text template="{{{key}}}"/></col>')

    def test_desktop_actions_are_static_and_commands_keep_their_identity(self):
        for action in ("nav.collection", "nav.recomps", "settings.quick-launcher", "addons.themes", "view.toggleDetails",
                       "sort.lastPlayed", "filter.installed", "group.gameMode", "library.scanFolder", "game.covers", "app.palette"):
            with self.subTest(action=action):
                self.layout("focus", f'<col><button action="{action}" size="36" icon="grid" color="$ink" hover="$accent"/></col>')
        self.layout("drawer", '<col><button action="toggle.more" label="More"/><button action="ext:desk-tools.refresh"/></col>')
        for attrs in ("", 'action="toggle.more"', 'action="toggle.*" label="X"', 'action="toggle.more" label=" "',
                      'action="game.play"', 'action="nav.ext:demo"', 'action="ext:demo.cmd" label="Other"',
                      'action="ext:demo.cmd" icon="grid"', 'action="{ext.demo.cmd}"', 'action="settings.hud"',
                      'action="app.palette" size="9.5"', 'action="view.focus" icon="../foo"',
                      'action="view.grid" hover="gradient(0deg, $ink, $accent)"', 'action="view.grid" label="A&#10;B"'):
            with self.subTest(attrs=attrs), self.assertRaises(SystemExit):
                self.layout("focus", f"<col><button {attrs}/></col>")
        with self.assertRaisesRegex(SystemExit, "card"):
            self.layout("card", '<col><button action="view.grid"/></col>')

    def test_conditions_validate_operators_flags_fields_and_nesting(self):
        self.layout("focus", """<col><when expr="(game.year >= 2000 &amp;&amp; view.sort == 'title') || !state.show-more"/></col>""")
        self.layout("card", '<col><when expr="game.selected &amp;&amp; ext.my-id.exists"/></col>', api=1)
        self.layout("drawer", '<col><when expr="' + '!' * 16 + 'true"/></col>')
        for expr in ("true false", "view.list ==", "state.bad.name", "ext.demo.-bad", "option.no", "game.copies",
                     "game.title == !false", "true == false == true", "1.2.3", "(true", "!" * 16 + "(true)", "1" * 50):
            with self.subTest(expr=expr), self.assertRaises(SystemExit):
                self.layout("focus", f'<col><when expr="{expr}"/></col>')
        with self.assertRaisesRegex(SystemExit, "card conditions"):
            self.layout("card", '<col><when expr="game.title"/></col>')

    def test_meter_bindings_and_limits(self):
        self.layout("card", '<col><meter field="game.copies" max="1000000000" color="$accent" height="5"/></col>')
        self.layout("page", '<col><widget id="page.content"/><meter field="library.selected" max="0.001"/></col>')
        self.layout("focus", '<col><meter field="ext.demo.progress.level" color="$ext.demo.progress.tint" bg="$panel"/></col>')
        for attrs in ("", 'field="game.title"', 'field="state.progress"', 'field="game.copies"', 'field="ext.demo"',
                      'field="game.score" max="0.0001"', 'field="library.count" max="1000000100"',
                      'field="game.year" max="NaN"', 'field="library.visible" max="1e3"'):
            with self.subTest(attrs=attrs), self.assertRaises(SystemExit):
                self.layout("drawer", f"<col><meter {attrs}/></col>")

    def test_fractional_dimensions_follow_the_normal_style_limits(self):
        for attr in ("width", "height", "min-w", "max-w", "min-h", "max-h"):
            for value in ("full", "100%", "0", "10000"):
                self.layout("focus", f'<col {attr}="{value}"/>', api=1)
            for value in ("0.5%", "25%", "100.0%"):
                self.layout("drawer", f'<col {attr}="{value}"/>')
                with self.assertRaisesRegex(SystemExit, "api = 2"):
                    self.layout("drawer", f'<col {attr}="{value}"/>', api=1)
        for bad in ("0%", "-1%", "100.1%", ".5%", "1e1%", "inf%", "NaN%", "1%%", "10001"):
            with self.subTest(value=bad), self.assertRaises(SystemExit):
                self.layout("card", f'<col width="{bad}"/>')
        for attrs in ('gap="-1"', 'opacity="1.1"', 'padding="5%"', 'border="65"', 'radius="1001"',
                      'bg="gradient(405deg, $text, $panel)"', 'bg="$ext.id..bad"', 'flex="101"'):
            with self.subTest(attrs=attrs), self.assertRaises(SystemExit):
                self.layout("drawer", f'<panel {attrs}/>')

    def test_extension_regions_and_manifest_controls(self):
        self.manifest('[extensions]\nsupports = ["desk-tools"]\nauto_place = false\n[interface]\nhide = ["game.dlc", "nav.recomps"]')
        for extra in ('[extensions]\nsupports = ["bad.thing"]', '[extensions]\nauto_place = "false"',
                      '[interface]\nhide = ["nav.settings"]', '[interface]\nhide = ["window.controls"]'):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.manifest(extra)
        for region in ("toolbar", "footer"):
            node = f'<widget id="ext.region.{region}"/>'
            xml = f'<col><widget id="header.bar"/>{node}<widget id="library.body"/></col>'
            self.layout("shell", xml)
            with self.assertRaisesRegex(SystemExit, "api = 2"):
                self.layout("shell", xml, api=1)
            with self.assertRaisesRegex(SystemExit, "not a drawer widget"):
                self.layout("drawer", f"<col>{node}</col>")
        self.layout("drawer", '<col><widget id="ext.region.drawer_tabs"/><widget id="ext:my-id.tile"/></col>', api=1)
        with self.assertRaises(SystemExit):
            self.layout("card", '<col><widget id="ext:foo.not.a.name"/></col>')

    def test_translation_tables_are_bounded_distinct_and_literal(self):
        self.manifest('[translations.pt]\nMore = "Mais"\n[translations.PT_br]\n"More" = "Ver mais"')
        with self.assertRaisesRegex(SystemExit, "api = 2"):
            self.manifest("[translations.pt]", api=1)
        for extra in (
            "[translations]\npt = 1", "[translations.pt_US_BR]", "[translations.pt-]", "[translations.123]",
            "[translations.pt-BR]\n[translations.PT_br]", "[translations.pt]\na = 'One'\n' a ' = 'Two'",
            "[translations.pt]\n' ' = 'X'", "[translations.pt]\na = ' '", "[translations.pt]\na = 1",
            "[translations.pt]\na = 'a\u202eb'", "[translations.pt]\na = \"line\\nbreak\"",
            "[translations.pt]\na = '{ext.demo.x}'", "[translations.pt]\n'{game.title}' = 'Name'",
            "[translations.pt]\n'@overview' = 'X'", "[translations.pt]\na = '@details'",
            "[translations.pt]\na = '" + "a" * 121 + "'",
            "\n".join(f"[translations.a{letter}]" for letter in "abcdefghijklmnopq"),
            "[translations.pt]\n" + "\n".join(f"key{i} = 'a'" for i in range(401)),
        ):
            with self.subTest(extra=extra[:45]), self.assertRaisesRegex(SystemExit, "translations"):
                self.manifest(extra)

    def test_translation_keys_and_lengths_follow_expanded_layouts(self):
        (self.folder / "LICENSE").write_text("MIT")
        layouts = self.folder / "layouts"
        layouts.mkdir()
        (layouts / "focus.xml").write_text(
            '<col><defs><component id="switch" params="title"><button action="toggle.details" label="{param.title}"/>'
            '</component></defs><use component="switch" title="More"/><text value="Saved"/><text value="Details"/>'
            '<text template="Template"/><button action="ext:demo.run"/><button action="view.focus"/></col>'
        )
        (layouts / "drawer.xml").write_text(
            '<col><when expr="false"><tabs><tab id="a" label="Details"/><tab id="b" label="@overview"/></tabs></when></col>'
        )

        def check(key, value):
            self.manifest(f"[translations.pt]\n'{key}' = '{value}'")
            with patch.object(themes, "check_preview", side_effect=[b"preview", None]):
                return themes.entry(self.folder, "", "", None)

        for name, limit in (("Saved", 120), ("More", 80), ("Details", 40)):
            with self.subTest(key=name):
                self.assertNotIn("translations", check(name, "á" * limit))
                with self.assertRaisesRegex(SystemExit, str(limit)):
                    check(name, "á" * (limit + 1))
        for unused in ("more", "unused", "Template", "view.focus", "ext:demo.run", "Overview"):
            with self.subTest(unused=unused), self.assertRaisesRegex(SystemExit, "no layout uses"):
                check(unused, "Text")
