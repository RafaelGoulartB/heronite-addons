"""Desktop UI replacement permissions as listed by heronite-rs ext list."""

import unittest

from scripts.kinds import extensions


class DesktopPermissions(unittest.TestCase):
    def test_desktop_control_is_a_separate_grant_from_the_grid_policy(self):
        manifest = {"permissions": {"ui": {"desktop": True}}}
        self.assertEqual(extensions.summary(manifest), [
            (extensions.LOW, "Reads the library view and can change filters, set search or open desktop pages and dialogs on a click"),
        ])

    def test_extension_regions_keep_the_ui_permission_summary(self):
        manifest = {
            "permissions": {"ui": {"layout": True}},
            "contributes": {"widgets": [{"targets": ["toolbar", "footer"], "surface": "toolbox"}],
                            "hide": [{"target": "nav.software"}, {"target": "game.dlc"}],
                            "nav_pages": [{"replaces": "recomps"}]},
        }
        self.assertEqual(extensions.summary(manifest), [
            (extensions.LOW, "Changes how the library is laid out"),
            (extensions.LOW, "Hides parts of Heronite: the Software page, a game's DLC"),
            (extensions.LOW, "Replaces pages of Heronite: Recomps"),
        ])

    def test_replacements_name_the_native_workflow_and_each_panel_target(self):
        requested = {
            "commands": [{"replaces": action, "label": "Custom"} for action in (
                "library.add", "library.scanFolder", "library.categories", "library.statuses", "library.fields",
            )],
            "widgets": [
                {"replaces": "game.overview", "targets": ["drawer", "focus"], "surface": "details"},
                {"replaces": "game.details", "targets": ["focus"], "surface": "stats"},
                {"replaces": "game.related", "targets": ["focus"], "surface": "friends"},
                {"replaces": "game.hltb", "targets": ["drawer"], "surface": "hours"},
            ],
        }
        items = extensions.summary({"contributes": requested})
        self.assertEqual(items, [(extensions.LOW, title) for title in [
            "Replaces the Add game action", "Replaces the Add from folder action", "Replaces the Categories action",
            "Replaces the Status action", "Replaces the Library fields action",
            "Replaces a game's overview in the game drawer", "Replaces a game's overview in Focus",
            "Replaces a game's details in Focus", "Replaces related games in Focus", "Replaces How Long To Beat in the game drawer",
        ]])

    def test_invalid_replacements_are_refused_instead_of_silently_omitted(self):
        widget = {"replaces": "game.details", "targets": ["focus"], "surface": "info"}
        command = {"replaces": "library.add"}
        for contrib in (
            {"commands": [command, command]}, {"commands": [{"replaces": "game.play"}]},
            {"commands": [{"replaces": "library.search"}]}, {"commands": [{"replaces": True}]},
            {"widgets": [widget, widget]}, {"widgets": [widget], "hide": [{"target": "game.details"}]},
            *({"widgets": [widget | change]} for change in (
                {"targets": []}, {"targets": ["shell"]}, {"targets": ["focus", "focus"]}, {"targets": "focus"},
                {"replaces": "game.play_button"}, {"surface": ""}, {"default_anchor": "after:overview"},
            )),
        ):
            with self.subTest(contrib=contrib), self.assertRaisesRegex(SystemExit, "replaces"):
                extensions.summary({"contributes": contrib})
