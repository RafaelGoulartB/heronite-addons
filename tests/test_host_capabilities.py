"""Compare the catalog's vocabulary with a chosen Heronite build, offline."""

import json
import os
import subprocess
import unittest

from scripts.kinds import extensions
from scripts.kinds import themes_desktop as themes


@unittest.skipUnless(os.environ.get("HERONITE_CLI"), "set HERONITE_CLI to a Heronite build with capability discovery")
class HostCapabilities(unittest.TestCase):
    @staticmethod
    def capabilities(kind):
        return json.loads(subprocess.check_output([os.environ["HERONITE_CLI"], kind, "capabilities"], timeout=20))

    def test_desktop_layout_vocabulary_matches_the_host(self):
        host = self.capabilities("theme")
        self.assertCountEqual(host["targets"], themes.LAYOUTS)
        self.assertCountEqual(host["elements"], themes.LEAVES | themes.CONTAINERS)
        for tag, attrs in host["elements"].items():
            self.assertCountEqual(attrs, themes.OWN_ATTRS.get(tag, ()), tag)
        self.assertCountEqual(host["styles"], themes.STYLE)
        self.assertCountEqual(host["tokens"], themes.TOKENS)
        self.assertCountEqual(host["hide"], extensions.UI_PARTS)
        self.assertCountEqual(host["formats"], themes.FORMATS)
        self.assertCountEqual(host["choices"]["tabLabels"], themes.TAB_LABELS)
        self.assertCountEqual(host["conditions"], themes.EXPR_FLAGS | themes.EXPR_VALUES | themes.API2_VARIABLES)
        for target, info in host["targets"].items():
            with self.subTest(target=target):
                fields = themes.VIEW_FIELDS | themes.GAME_FIELDS
                if target == "card":
                    fields = themes.CARD_FIELDS
                elif target == "page":
                    fields = themes.VIEW_FIELDS
                actions = {
                    f"{group}.{action}" for group, names in themes.ACTIONS.items() for action in names
                    if target != "card" and (target != "page" or group != "game")
                }
                self.assertCountEqual(info["fields"], fields)
                self.assertCountEqual(info["meterFields"], fields & themes.METER_FIELDS)
                self.assertCountEqual(info["actions"], actions)
                self.assertCountEqual(info["widgets"], themes.WIDGETS[target] | themes.API2_WIDGETS.get(target, set()))

    def test_extension_replacements_match_the_host(self):
        host = self.capabilities("ext")
        self.assertCountEqual(host["widgetReplacements"], extensions.PANELS)
        self.assertCountEqual(host["actionReplacements"], extensions.WORKFLOWS)
        self.assertCountEqual(host["pageReplacements"], set(extensions.ROUTES) - {"collection", "settings"})
        self.assertCountEqual(host["hide"], extensions.UI_PARTS)
        self.assertCountEqual(host["desktopActions"], {
            f"{group}.{action}" for group, names in themes.ACTIONS.items() if group != "game" for action in names
        })
