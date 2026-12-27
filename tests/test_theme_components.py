"""The desktop catalog must check the same expanded layout as Heronite."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.kinds import theme_components, themes_desktop as themes


class ComponentChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.enterContext(patch.object(themes, "FOLDER", self.folder.parent))

    def check(self, xml, target="focus", api=2):
        path = self.folder / f"{target}.xml"
        path.write_bytes(xml.encode() if isinstance(xml, str) else xml)
        return themes.check_layout(self.folder, path, target, {}, api)

    def test_scoped_parameters_defaults_and_nested_slots(self):
        xml = """
        <col>
          <defs>
            <component id="section" params="heading" tone="$panel">
              <panel bg="{param.tone}"><text value="• {param.heading}"/><slot/></panel>
            </component>
            <component id="fact" params="heading field">
              <use component="section" heading="{param.heading}" tone="$lift">
                <widget id="game.{param.field}"/><slot/>
              </use>
            </component>
          </defs>
          <use component="fact" heading="Time &amp; dates" field="play_stats">
            <use component="section" heading="Details"><widget id="game.rating"/></use>
          </use>
        </col>"""
        self.assertEqual(self.check(xml), ["game.play_stats", "game.rating"])
        with self.assertRaisesRegex(SystemExit, "api = 2"):
            self.check(xml, api=1)
        with self.assertRaisesRegex(SystemExit, "not a colour"):
            self.check(xml.replace("$panel", "$unknown"))
        with self.assertRaisesRegex(SystemExit, "not a colour"):
            self.check(xml.replace("$lift", "$unknown"))

    def test_arguments_stay_attribute_values(self):
        xml = """
        <col>
          <defs><component id="caption" params="s"><text value="{param.s}"/></component></defs>
          <use component="caption" s="&quot;/&gt;&lt;widget id=&quot;game.play_button&quot;/&gt; {param.x}"/>
        </col>"""
        self.assertEqual(self.check(xml), [])
        root = theme_components.read_layout(xml.encode(), 2, themes.MAX_TEXT, themes.MAX_LAYOUT_NODES, themes.MAX_LAYOUT_DEPTH)
        self.assertEqual(root[0].get("value"), '"/><widget id="game.play_button"/> {param.x}')

    def test_expansion_respects_shell_target_tab_and_style_checks(self):
        xml = """
        <col>
          <defs><component id="item" params="key"><widget id="{param.key}"/></component></defs>
          <use component="item" key="header.bar"/><use component="item" key="library.body"/>
        </col>"""
        self.assertEqual(self.check(xml, "shell"), ["header.bar", "library.body"])
        with self.assertRaisesRegex(SystemExit, "needs library.body"):
            self.check(xml.replace("library.body", "search.box"), "shell")
        with self.assertRaisesRegex(SystemExit, "not a focus widget"):
            self.check(xml)
        tabs = """
        <col>
          <defs><component id="leaf" params="name"><tab id="{param.name}" label="@overview"><slot/></tab></component></defs>
          <tabs>
            <use component="leaf" name="a"><widget id="game.overview"/></use>
            <use component="leaf" name="b"/>
          </tabs>
        </col>"""
        self.assertEqual(self.check(tabs), ["game.overview"])
        with self.assertRaisesRegex(SystemExit, "two tabs"):
            self.check(tabs.replace('name="b"', 'name="a"'))
        with self.assertRaisesRegex(SystemExit, "opacity"):
            self.check('<col><defs><component id="a" params="alpha"><panel opacity="{param.alpha}"/></component></defs>'
                       '<use component="a" alpha="1.2"/></col>')

    def test_invalid_definitions_calls_and_recursion(self):
        for body, call in (
            ('<component id="a"><slot/></component>', '<use component="missing"/>'),
            ('<component id="a"><use component="b"/></component><component id="b"><use component="a"/></component>',
             '<use component="a"/>'),
            ('<component id="a"><divider/></component>', ''),
            ('<component id="a"><slot/><slot/></component>', '<use component="a"/>'),
            ('<component id="a"><slot/></component><component id="a"><divider/></component>', '<use component="a"/>'),
            ('<component id="a" params="s" s="1"><divider/></component>', '<use component="a"/>'),
            ('<component id="a"><row gap="{param.p}"/></component>', '<use component="a"/>'),
            ('<component id="a" params="p"><row gap="{param.p}"/></component>', '<use component="a"/>'),
            ('<component id="a"><row/></component>', '<use component="a" typo="1"/>'),
            ('<component id="a"><divider/></component>', '<use component="a"><text value="lost"/></use>'),
            ('<component id="a" params="src"><image source="{param.src}"/></component>',
             '<use component="a" src="theme:../x.webp"/>'),
            ('<component id="a"><slot/></component>', '<use component="a"><script/></use>'),
            ('<component id="a"><slot/></component>', '<x:use xmlns:x="urn:x" component="a"/>'),
            ('<component id="a"><slot/></component>', '<use component="a"><slot/></use>'),
            ('<component id="a"><slot/></component>', '<use component="a">lost</use>'),
        ):
            with self.subTest(body=body, call=call), self.assertRaises(SystemExit):
                self.check(f"<col><defs>{body}</defs>{call}</col>")

    def test_expansion_counts_elements_calls_and_depth(self):
        def wrap(body, calls):
            return f'<col><defs><component id="a">{body}</component></defs>{calls}</col>'

        call = '<use component="a"/>'
        self.check(wrap("<divider/>", call * 255))
        with self.assertRaisesRegex(SystemExit, "elements"):
            self.check(wrap("<divider/><divider/>", call * 128))
        self.check(wrap("<slot/>", call * 256))
        with self.assertRaisesRegex(SystemExit, "times"):
            self.check(wrap("<slot/>", call * 257))
        self.check(wrap("<slot/>", '<use component="a">' * 11 + "<divider/>" + "</use>" * 11))
        with self.assertRaisesRegex(SystemExit, "deep"):
            self.check(wrap("<slot/>", '<use component="a">' * 12 + "</use>" * 12))

    def test_bytes_include_intermediate_arguments_before_joining(self):
        # The two tags and two parameter entries cost 18 bytes. Each input byte
        # is charged once on the first call and five more times on the second.
        def page(s):
            return (
                '<col><defs><component id="a" params="s"><use component="b" v="' + "{param.s}" * 5 + '"/></component>'
                '<component id="b" params="v"><divider/></component></defs>'
                f'<use component="a" s="{s}"/></col>'
            )

        text = "é" * 5459 + "a"
        self.check(page(text))  # 65,532 bytes
        with self.assertRaisesRegex(SystemExit, "byte limit"):
            self.check(page(text + "b"))  # 65,538 bytes
        with self.assertRaisesRegex(SystemExit, "bytes"):
            self.check("<col>" + " " * themes.MAX_TEXT + "</col>")

    def test_dtd_and_encoding_checks_precede_expansion(self):
        self.check("<!-- <!DOCTYPE col> --><col/>", api=1)
        for xml in (
            '<!DOCTYPE col [<!ENTITY x "abc">]><col/>',
            '<!DOCTYPE col SYSTEM "file:///a"><col/>',
            "<col/>".encode("utf-16"),
            "<col/>".encode("utf-16le"),
            "<col/>".encode("utf-16be"),
        ):
            with self.subTest(xml=xml), self.assertRaises(SystemExit):
                self.check(xml)
