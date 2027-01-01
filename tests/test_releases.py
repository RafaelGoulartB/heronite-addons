"""One catalog URL serves the released 2.5 client and newer readers."""

import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

from scripts import addons


class Releases(unittest.TestCase):
    def setUp(self):
        self.files = {}
        self.entry = {"id": "demo", "owner": "owner", "repository": "https://github.com/owner/repo"}
        self.enterContext(patch.object(addons, "entries", return_value=[("demo", self.entry)]))
        self.enterContext(patch.object(addons, "fetch", side_effect=lambda url, limit: self.files[url]))

    def pin(self, path, data):
        digest = hashlib.sha256(data).hexdigest()
        url = f"https://raw.githubusercontent.com/owner/repo/{digest[:40]}/{path}"
        self.files[url] = data
        return {"url": url, "sha256": digest}

    def source(self, version):
        manifest = f'''id = "demo"
name = "Demo"
api = 1
version = "{version}"
author = "Owner"
kind = "details"
description = "Example"
[provides]
fields = ["description"]
'''
        return {"files": {"source.toml": self.pin("source.toml", manifest.encode()),
                          "source.js": self.pin("source.js", f"// {version}".encode())}}

    def extension(self, version, permissions=""):
        with io.BytesIO() as buf:
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("extension.toml", f'''id = "demo"
name = "Demo"
version = "{version}"
api = 1
author = "Owner"
{permissions}
''')
                z.writestr("main.js", "export function start() {}")
            return {"package": self.pin(f"demo-{version}.heronite-ext", buf.getvalue())}

    def test_sources_keep_old_paths_and_can_have_multiple_newer_versions(self):
        old = self.source("1.9.0")
        self.entry.update(old)
        original, files = addons.build("metadata")
        self.assertNotIn("releases", original)
        self.entry.update(self.source("2.0.0"), minHeronite="2.7.0",
                          previous=[dict(self.source("1.10.0"), minHeronite="2.6.0"), old])
        result, mirror = addons.build("metadata")
        self.assertEqual(result["extensions"], original["extensions"])
        self.assertEqual([row["version"] for row in addons.by_id("metadata", result)["demo"]],
                         ["2.0.0", "1.10.0", "1.9.0"])
        self.assertEqual(mirror["demo/source.js"], files["demo/source.js"])
        self.assertEqual(mirror["releases/demo/1.10.0/source.js"], b"// 1.10.0")
        self.assertEqual(mirror["releases/demo/2.0.0/source.js"], b"// 2.0.0")
        old["files"]["source.js"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(addons.Fail, "SHA-256"):
            addons.build("metadata")

    def test_new_controls_need_a_minimum_even_with_unchanged_extension_api(self):
        self.entry.update(self.extension("2.0.0", "[permissions.ui]\ndesktop = true"))
        with self.assertRaisesRegex(addons.Fail, "minHeronite"):
            addons.build("extensions")
        self.entry["minHeronite"] = "2.6.0"
        future, _ = addons.build("extensions")
        self.assertEqual(future["extensions"], [])
        self.assertEqual(future["releases"][0]["api"], 1)
        self.entry["previous"] = [self.extension("1.0.0")]
        result, files = addons.build("extensions")
        old, new = result["extensions"][0], result["releases"][0]
        self.assertNotEqual(old["permissionsDigest"], new["permissionsDigest"])
        self.assertEqual(files["demo.heronite-ext"], self.files[old["package"]["url"]])
        self.assertEqual(files["packages/demo-2.0.0.heronite-ext"], self.files[new["package"]["url"]])

    def test_pc_install_requires_a_compatible_host_and_lists_the_risk(self):
        store = '[permissions.library]\nstore = true\n[library]\nstore = "demo"\nname = "Demo Store"'
        old = self.extension("1.0.0", store)
        self.entry.update(self.extension("1.1.0", store + '\ninstall = ["pc-download"]'), previous=[old])
        with self.assertRaisesRegex(addons.Fail, "minHeronite"):
            addons.build("extensions")
        self.entry["minHeronite"] = "2.6.0"
        with self.assertRaisesRegex(addons.Fail, "minHeronite"):
            addons.build("extensions")
        self.entry["minHeronite"] = "2.7.0"
        result, _ = addons.build("extensions")
        risk = {"level": "high", "title": "Offers PC games and installers from Demo Store"}
        self.assertIn(risk, result["releases"][0]["riskSummary"]["items"])
        self.assertNotIn(risk, result["extensions"][0]["riskSummary"]["items"])

    def test_previous_cannot_change_owners_repositories_or_id(self):
        self.entry.update(self.source("1.1.0"))
        for key in ("id", "owner", "repository", "previous"):
            with self.subTest(key=key), self.assertRaises(addons.Fail):
                self.entry["previous"] = [{**self.source("1.0.0"), key: "another"}]
                addons.build("metadata")

    def test_pin_keeps_independent_files_and_the_earlier_minimum(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "metadata" / "entries" / "demo.json"
        path.parent.mkdir(parents=True)
        old = dict(self.source("1.0.0"), minHeronite="2.6.0")
        path.write_text(json.dumps({**self.entry, **old}))
        args = SimpleNamespace(kind="metadata", id="demo", repo=root, keep_current=True, min_heronite="2.7.0")
        with patch.object(addons, "ROOT", root), patch.object(addons, "git", return_value="a" * 40), \
                patch.object(addons.subprocess, "run", return_value=SimpleNamespace(stdout=b"new version")):
            addons.cmd_pin(args)
        updated = json.loads(path.read_text())
        self.assertEqual(updated["previous"], [old])
        self.assertNotEqual(updated["files"], old["files"])
        self.assertEqual(updated["minHeronite"], "2.7.0")

    def test_bad_or_ambiguous_releases_do_not_publish(self):
        self.entry.update(self.source("1.0.0"))
        for invalid in ("2.6", "2.06.0", "1.0.0-a..b", "1.0.0-01", "1.0.0+.", 2, None):
            self.entry["minHeronite"] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(addons.Fail, "minHeronite"):
                addons.build("metadata")
        del self.entry["minHeronite"]
        for version in ("1.0.0", "1.0.0+changed", "2.0.0"):
            self.entry["previous"] = [self.source(version)]
            with self.subTest(version=version), self.assertRaisesRegex(addons.Fail, "newest first"):
                addons.build("metadata")
        self.assertLess(addons.version_key("1.0.0-rc.9"), addons.version_key("1.0.0-rc.10"))
        self.assertLess(addons.version_key("1.0.0-rc.10"), addons.version_key("1.0.0"))

    def test_existing_clients_get_the_compatible_theme_without_duplicate_ids(self):
        for kind, key in (("themes", "api"), ("console", "format")):
            old = {"id": "demo", "version": "1.0.0", key: 1}
            new = {"id": "demo", "version": "1.1.0", key: 2}
            self.assertEqual(addons.legacy_release(kind, [(new, {}), (old, {})], []), old)
            self.assertIsNone(addons.legacy_release(kind, [(new, {})], []))
            self.assertTrue(addons.update_problems("demo", [old], [new]))
            self.assertFalse(addons.update_problems("demo", [old], [new, old]))
            self.assertTrue(addons.update_problems("demo", [new, old], [old]))
            different = dict(old, package={"sha256": "a" * 64, "size": 100})
            self.assertTrue(addons.update_problems("demo", [old], [new, different]))

    def test_retained_files_can_move_but_must_keep_the_same_contents(self):
        self.entry.update(self.source("1.3.0"))
        old, _ = addons.build("metadata")
        old = old["extensions"]
        previous = self.entry["files"]
        self.entry.update(self.source("2.0.1"), minHeronite="2.6.0", previous=[{"files": previous}])
        self.entry["repository"] = "https://github.com/owner/new-home"
        for pins in (self.entry["files"], previous):
            for pin in pins.values():
                moved = pin["url"].replace("/owner/repo/", "/owner/new-home/")
                self.files[moved] = self.files[pin["url"]]
                pin["url"] = moved
        index, _ = addons.build("metadata")
        now = addons.by_id("metadata", index)["demo"]
        self.assertFalse(addons.update_problems("demo", old, now))
        self.assertNotEqual(old[0]["files"]["source.js"]["url"], now[1]["files"]["source.js"]["url"])
        now[1]["files"]["source.js"]["sha256"] = "b" * 64
        self.assertTrue(addons.update_problems("demo", old, now))

    def test_do_not_lose_a_supported_system_or_offer_a_revoked_package(self):
        all_os = {"id": "demo", "version": "1.0.0", "api": 1, "os": []}
        linux = dict(all_os, version="2.0.0", os=["linux"])
        versions = [(linux, {}), (all_os, {})]
        self.assertTrue(addons.update_problems("demo", [all_os], [linux]))
        self.assertEqual(addons.legacy_release("extensions", versions, []), all_os)
        self.assertEqual(addons.legacy_release("extensions", versions, [{"id": "demo", "versions": ["1.0.0"]}]), linux)
        self.assertIsNone(addons.legacy_release("extensions", versions, [{"id": "demo"}]))
