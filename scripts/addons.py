#!/usr/bin/env python3
"""Heronite's list of add-ons.

Each add-on lives in its author's repository. This repository holds one
entry per add-on (<kind>/entries/<id>.json): who owns it, and its files by
an address pinned to a commit (or a release) with their SHA-256. The lists
the app reads (<kind>/index.json) are built from the entries: every file is
downloaded, checked against its SHA-256, and checked the way the app checks
it. A file that changes after it was approved no longer installs. The
kinds: metadata sources (metadata), desktop themes (themes/desktop),
console themes (themes/console) and extensions (extensions).

    python3 scripts/addons.py build                 write every <kind>/index.json
    python3 scripts/addons.py check                 fail when one is out of date
    python3 scripts/addons.py pr-check --base origin/main --author LOGIN
    python3 scripts/addons.py health                download every pinned file again
    python3 scripts/addons.py mirror DIR            the lists with their files beside them,
                                                    for a Heronite on this computer
    python3 scripts/addons.py pack FOLDER OUT_DIR   a theme's package, desktop or console
                                                    (always the same bytes; an extension's
                                                    is heronite-rs ext pack)
    python3 scripts/addons.py pin --repo PATH KIND ID
                                                    point an entry at that clone's current commit

--local OWNER/REPO=PATH reads that repository's files from a clone on this
computer (git show <commit>:<path>) instead of the network. GH_TOKEN (or
GITHUB_TOKEN), when set, reads private GitHub repositories; it is never
sent to another host. No third-party packages.
"""

import argparse
import copy
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
KB = 1024
MB = 1024 * KB


def load(name):
    spec = importlib.util.spec_from_file_location(f"kinds_{name}", ROOT / "scripts" / "kinds" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


THEMES = load("themes_desktop")
CONSOLE = load("themes_console")
METADATA = load("metadata")
EXTENSIONS = load("extensions")

# The kinds of add-on with a list.
KINDS = {
    "metadata": {"dir": "metadata", "type": "metadata", "key": "extensions"},
    "themes": {"dir": "themes/desktop", "type": "themes", "key": "themes"},
    "console": {"dir": "themes/console", "type": "console-themes", "key": "themes"},
    "extensions": {"dir": "extensions", "type": "extensions", "key": "extensions"},
}
# What an entry names besides its id, owner and repository.
ENTRY_FILES = {
    "metadata": {"files"},
    "themes": {"package", "preview", "previewLight"},
    "console": {"package", "preview"},
    "extensions": {"package"},
}
# The extensions' kill switch, kept by the maintainers: a version it names
# is neither installed nor started by Heronite.
REVOKED = ROOT / "extensions" / "revoked.json"

# Where an add-on's files may be: the big forges, by an address that names
# a commit (or a release), so what was reviewed is what is served.
HOSTS = ("raw.githubusercontent.com", "github.com", "gitlab.com", "codeberg.org")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")

LIMIT = {"source.toml": 64 * KB, "source.js": 512 * KB, "package": 16 * MB, "preview": 512 * KB, "extension": 48 * MB}
# What a theme's package may hold (as the app reads it), and how much.
PACKAGE_FILE = re.compile(
    rf"^(theme\.toml|README\.md|LICENSE(\.md|\.txt)?|preview(-light)?\.webp|layouts/({'|'.join(THEMES.LAYOUTS)})\.xml"
    r"|icons/[A-Za-z0-9_.-]+\.svg|images/[A-Za-z0-9_.-]+\.(webp|png|jpg|jpeg)|fonts/[A-Za-z0-9_.-]+\.(ttf|otf))$"
)
PACKAGE_FILES = 128
PACKAGE_TOTAL = 24 * MB

LOCAL = {}


class Fail(Exception):
    pass


def fail(msg):
    raise Fail(msg)


def kind_checks(fn, *args):
    """Runs a check of kinds/: it stops the script on a problem; here the
    problem is the add-on's."""
    try:
        return fn(*args)
    except SystemExit as e:
        fail(str(e.code))


# ---- addresses ------------------------------------------------------------


def repository_of(url):
    """`(forge, owner/repo)` of a repository's page."""
    u = urllib.parse.urlsplit(url)
    parts = [p for p in u.path.split("/") if p]
    if u.scheme != "https" or u.hostname not in ("github.com", "gitlab.com", "codeberg.org") or len(parts) < 2:
        fail(f"{url!r} is not the https page of a repository on GitHub, GitLab or Codeberg")
    if u.hostname != "gitlab.com" and len(parts) != 2:
        fail(f"{url!r}: give the repository's page, not a page in it")
    return u.hostname, "/".join(parts).removesuffix(".git").lower()


def pinned(url):
    """`(forge, owner/repo, commit or tag:<tag>, path)` of a file's address,
    which must name a commit (or a release)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.username or u.password or u.port or u.query or u.fragment:
        fail(f"{url}: an add-on's file is a plain https address")
    host = u.hostname
    parts = [urllib.parse.unquote(p) for p in u.path.split("/") if p]
    if any(p in (".", "..") or "\\" in p for p in parts):
        fail(f"{url}: not a plain path")
    if host == "raw.githubusercontent.com" and len(parts) >= 4:
        owner, repo, ref, path = parts[0], parts[1], parts[2], parts[3:]
        if not COMMIT.match(ref):
            fail(f"{url}: name a commit (40 hex digits), not a branch: what was reviewed must be what is served")
        return "github.com", f"{owner}/{repo}".lower(), ref, "/".join(path)
    if host == "github.com" and len(parts) == 6 and parts[2:4] == ["releases", "download"]:
        return "github.com", f"{parts[0]}/{parts[1]}".lower(), f"tag:{parts[4]}", parts[5]
    if host == "gitlab.com" and "-" in parts:
        i = parts.index("-")
        if parts[i + 1 : i + 2] == ["raw"] and len(parts) > i + 3 and COMMIT.match(parts[i + 2]):
            return "gitlab.com", "/".join(parts[:i]).lower(), parts[i + 2], "/".join(parts[i + 3 :])
    if host == "codeberg.org" and len(parts) >= 6 and parts[2:4] == ["raw", "commit"] and COMMIT.match(parts[4]):
        return "codeberg.org", f"{parts[0]}/{parts[1]}".lower(), parts[4], "/".join(parts[5:])
    fail(f"{url}: not a pinned address on {', '.join(HOSTS)} (a raw file at a commit, or a release's file)")


class KeepTokenHome(urllib.request.HTTPRedirectHandler):
    """Redirects stay on https, and the token never leaves the host it was
    meant for."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            fail(f"{req.full_url}: redirected to {newurl}, not https")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            new.remove_header("Authorization")
        return new


def download(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": "heronite-addons"})
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and urllib.parse.urlsplit(url).hostname in ("raw.githubusercontent.com", "github.com"):
        req.add_header("Authorization", f"token {token}")
    try:
        with urllib.request.build_opener(KeepTokenHome).open(req, timeout=30) as resp:
            data = resp.read(limit + 1)
    except urllib.error.HTTPError as e:
        fail(f"{url}: the server answered {e.code}")
    except urllib.error.URLError as e:
        fail(f"{url}: {e.reason}")
    if len(data) > limit:
        fail(f"{url}: larger than {limit} bytes")
    return data


def fetch(url, limit):
    """The file at a pinned address: from a local clone given with --local,
    else from the network."""
    forge, repo, ref, path = pinned(url)
    clone = LOCAL.get(repo)
    if clone is not None and not ref.startswith("tag:"):
        r = subprocess.run(["git", "-C", str(clone), "show", f"{ref}:{path}"], capture_output=True)
        if r.returncode != 0:
            fail(f"{url}: not in {clone} at {ref[:12]}: {r.stderr.decode(errors='replace').strip()}")
        data = r.stdout
        if len(data) > limit:
            fail(f"{url}: larger than {limit} bytes")
        return data
    return download(url, limit)


def ref(url, data):
    return {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def source_page(e, url):
    """The page of the add-on's code as it was approved: the folder of
    `url` in its repository at the pinned commit (or the release's page)."""
    forge, _, pin, path = pinned(url)
    base = e["repository"].rstrip("/").removesuffix(".git")
    if pin.startswith("tag:"):
        return f"{base}/releases/tag/{urllib.parse.quote(pin[4:])}"
    folder = str(PurePosixPath(path).parent)
    tail = "" if folder == "." else f"/{folder}"
    return {
        "github.com": f"{base}/tree/{pin}{tail}",
        "gitlab.com": f"{base}/-/tree/{pin}{tail}",
        "codeberg.org": f"{base}/src/commit/{pin}{tail}",
    }[forge]


def checked(url, sha256, limit):
    data = fetch(url, limit)
    if hashlib.sha256(data).hexdigest() != sha256:
        fail(f"{url}: its SHA-256 is not the one the entry pins (the file changed after it was approved?)")
    return data


# ---- entries --------------------------------------------------------------


def entries(kind):
    folder = ROOT / KINDS[kind]["dir"] / "entries"
    for path in sorted(folder.glob("*.json")):
        try:
            yield path.stem, json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            fail(f"{path.relative_to(ROOT)}: not JSON ({e})")


def releases(kind, eid, entry):
    """A single owner and repository for all releases. Never inherit the
    current package, picture or minimum version into an older release."""
    if not isinstance(entry, dict):
        fail(f"{eid}: an entry must be an object")
    current = entry.copy()
    previous = current.pop("previous", [])
    if not isinstance(previous, list):
        fail(f"{eid}: previous must be a list of file pins")
    check_entry(kind, eid, current)
    yield current
    identity = {key: current[key] for key in ("id", "owner", "repository")}
    for pins in previous:
        if not isinstance(pins, dict) or pins.keys() & identity.keys():
            fail(f"{eid}: previous releases use the same id, owner and repository")
        item = {**identity, **pins}
        check_entry(kind, eid, item)
        yield item


def check_entry(kind, eid, e):
    """The entry's own shape: who owns it, and its files' pinned addresses
    in its repository."""
    where = f"{KINDS[kind]['dir']}/entries/{eid}.json"
    allowed = {"id", "owner", "repository", "minHeronite"} | ENTRY_FILES[kind]
    if "minHeronite" in e and (version_key(e["minHeronite"]) is None or len(e["minHeronite"]) > 64):
        fail(f"{where}: minHeronite must be a semantic version")
    if set(e) - allowed:
        fail(f"{where}: unknown keys {sorted(set(e) - allowed)}; an entry has {sorted(allowed)}")
    if e.get("id") != eid or not ID.match(eid) or not 2 <= len(eid) <= 40:
        fail(f"{where}: its id must be the file's name, lowercase letters, digits and dashes")
    if not isinstance(e.get("owner"), str) or not LOGIN.match(e["owner"]):
        fail(f"{where}: owner must be the GitHub (or GitLab, Codeberg) account of its author")
    forge, repo = repository_of(e.get("repository", ""))

    def file_ref(name, f, with_sha=True):
        if not isinstance(f, dict) or set(f) != ({"url", "sha256"} if with_sha else {"url"}):
            fail(f"{where}: {name} is {{\"url\", \"sha256\"}}")
        if not SHA256.match(f["sha256"]):
            fail(f"{where}: {name}.sha256 is 64 lowercase hex digits")
        return f["url"]

    urls = []
    if kind == "metadata":
        files = e.get("files")
        if not isinstance(files, dict) or set(files) != {"source.toml", "source.js"}:
            fail(f"{where}: files names source.toml and source.js")
        urls = [file_ref(n, files[n]) for n in ("source.toml", "source.js")]
    elif kind == "extensions":
        urls.append(file_ref("package", e.get("package")))
    else:
        urls.append(file_ref("package", e.get("package")))
        for key in ("preview", "previewLight"):
            if key in e:
                if not isinstance(e[key], str):
                    fail(f"{where}: {key} is the address of the picture")
                urls.append(e[key])
        if "preview" not in e:
            fail(f"{where}: preview is required")
    for url in urls:
        f_forge, f_repo, _, _ = pinned(url)
        if (f_forge, f_repo) != (forge, repo):
            fail(f"{where}: {url} is not in its repository {e['repository']}")


def unpack(package, folder):
    """A theme's package into `folder`, refused as the app refuses it: only
    the files a theme may have, nothing outside the folder, within size."""
    try:
        z = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile as e:
        fail(f"the package is not a zip ({e})")
    infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
    names = [i.filename for i in infos]
    tops = {n.split("/", 1)[0] for n in names}
    strip = len(tops) == 1 and all("/" in n for n in names)
    if len(infos) > PACKAGE_FILES:
        fail(f"the package has more than {PACKAGE_FILES} files")
    total = 0
    for info in infos:
        name = info.filename.split("/", 1)[1] if strip else info.filename
        if name.startswith("/") or "\\" in name or any(p in ("", ".", "..") for p in name.split("/")):
            fail(f"the package holds an unsafe path: {info.filename!r}")
        if not PACKAGE_FILE.match(name):
            fail(f"the package holds a file a theme may not have: {name}")
        if (info.external_attr >> 16) & 0o170000 == 0o120000 or info.flag_bits & 0x1:
            fail(f"the package holds a link or an encrypted file: {name}")
        with z.open(info) as f:
            data = f.read(PACKAGE_TOTAL + 1)
        total += len(data)
        if total > PACKAGE_TOTAL:
            fail(f"the package unpacks to more than {PACKAGE_TOTAL} bytes")
        out = folder / name
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            fail(f"the package holds {name} twice")
        out.write_bytes(data)


def build_metadata(eid, e, tmp):
    folder = tmp / eid
    folder.mkdir()
    blobs = {}
    for name in ("source.toml", "source.js"):
        f = e["files"][name]
        blobs[name] = checked(f["url"], f["sha256"], LIMIT[name])
        (folder / name).write_bytes(blobs[name])
    out = kind_checks(METADATA.entry, folder, "https://example.org/")
    for name in ("source.toml", "source.js"):
        out["files"][name] = ref(e["files"][name]["url"], blobs[name])
    out["repo"] = source_page(e, e["files"]["source.toml"]["url"])
    return out, {f"{eid}/{name}": data for name, data in blobs.items()}


def build_theme(eid, e, tmp):
    package = checked(e["package"]["url"], e["package"]["sha256"], LIMIT["package"])
    folder = tmp / eid
    folder.mkdir()
    unpack(package, folder)
    # Its messages name the files from the folder of the themes.
    THEMES.FOLDER = tmp
    out = kind_checks(THEMES.entry, folder, "https://example.org/", "https://example.org/", None)
    file_name = PurePosixPath(urllib.parse.urlsplit(e["package"]["url"]).path).name
    if file_name != f"{eid}-{out['version']}{THEMES.SUFFIX}":
        fail(f"{eid}: name its package {eid}-{out['version']}{THEMES.SUFFIX}, not {file_name}")
    blobs = {f"packages/{file_name}": package}
    for key, name in (("preview", "preview.webp"), ("previewLight", "preview-light.webp")):
        inside = folder / name
        if not inside.exists():
            if key in e:
                fail(f"{eid}: {key} is given, but the package has no {name}")
            continue
        if key not in e:
            fail(f"{eid}: the package has {name}; give its address as {key}")
        picture = fetch(e[key], LIMIT["preview"])
        if picture != inside.read_bytes():
            fail(f"{eid}: {e[key]} is not the {name} of its package")
        out[key] = ref(e[key], picture)
        blobs[f"{eid}/{name}"] = picture
    out["package"] = ref(e["package"]["url"], package)
    # Its folder, where its preview is (the package may sit elsewhere).
    out["repo"] = source_page(e, e["preview"])
    return out, blobs


def build_console(eid, e, tmp):
    package = checked(e["package"]["url"], e["package"]["sha256"], LIMIT["package"])
    folder = tmp / eid
    folder.mkdir()
    for name, data in kind_checks(CONSOLE.unzip, package):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    out = kind_checks(CONSOLE.entry, folder, "https://example.org/", "https://example.org/", None)
    file_name = PurePosixPath(urllib.parse.urlsplit(e["package"]["url"]).path).name
    if file_name != f"{eid}-{out['version']}{CONSOLE.SUFFIX}":
        fail(f"{eid}: name its package {eid}-{out['version']}{CONSOLE.SUFFIX}, not {file_name}")
    picture = fetch(e["preview"], LIMIT["preview"])
    if picture != (folder / CONSOLE.PREVIEW).read_bytes():
        fail(f"{eid}: {e['preview']} is not the {CONSOLE.PREVIEW} of its package")
    out["preview"] = ref(e["preview"], picture)
    out["package"] = ref(e["package"]["url"], package)
    # Its folder, where its preview is (the package may sit elsewhere).
    out["repo"] = source_page(e, e["preview"])
    # Where a list on this computer keeps them (ConsoleLists::prepare, load_preview).
    return out, {f"packages/{file_name}": package, f"{eid}/{CONSOLE.PREVIEW}": picture}


def build_extension(eid, e, tmp):
    package = checked(e["package"]["url"], e["package"]["sha256"], LIMIT["extension"])
    out, files = kind_checks(EXTENSIONS.entry, package)
    manifest = kind_checks(EXTENSIONS.manifest_of, files)
    if "pc-download" in manifest.get("library", {}).get("install", []):
        if "minHeronite" not in e or version_key(e["minHeronite"]) < version_key("2.7.0"):
            fail(f"{eid}: set minHeronite to 2.7.0 or later for PC downloads")
    if EXTENSIONS.needs_desktop_controls(manifest) and "minHeronite" not in e:
        fail(f"{eid}: set minHeronite for desktop extension controls introduced after 2.5.0")
    file_name = PurePosixPath(urllib.parse.urlsplit(e["package"]["url"]).path).name
    if file_name != f"{eid}-{out['version']}{EXTENSIONS.SUFFIX}":
        fail(f"{eid}: name its package {eid}-{out['version']}{EXTENSIONS.SUFFIX}, not {file_name}")
    out["package"] = ref(e["package"]["url"], package)
    # The folder of its package at the approved commit (or the release).
    out["repo"] = source_page(e, e["package"]["url"])
    # Where a list on this computer keeps it (ListLocation::File).
    return out, {f"{eid}{EXTENSIONS.SUFFIX}": package}


BUILDERS = {"metadata": build_metadata, "themes": build_theme, "console": build_console, "extensions": build_extension}


def mirror_path(kind, item, path):
    """Keep a legacy mirror installable alongside the other releases."""
    if path.startswith("packages/"):
        return path  # Theme archive names already include the version.
    eid, version = item["id"], item["version"]
    if kind == "extensions":
        return f"packages/{eid}-{version}{EXTENSIONS.SUFFIX}"
    return f"releases/{eid}/{version}/{PurePosixPath(path).name}"


def build_releases(kind, eid, entry):
    last_key = None
    for pins in releases(kind, eid, entry):
        with tempfile.TemporaryDirectory() as tmp:
            item, files = BUILDERS[kind](eid, pins, Path(tmp))
        if item["id"] != eid:
            fail(f"the add-on's own id is {item['id']!r}")
        key = version_key(item["version"])
        if key is None or (last_key is not None and key >= last_key):
            fail("releases must have distinct semantic versions, newest first")
        last_key = key
        if "minHeronite" in pins:
            item["minHeronite"] = pins["minHeronite"]
        yield item, files


def is_revoked(item, withdrawals):
    return any(r["id"] == item["id"] and (not r.get("versions") or item["version"] in r["versions"])
               for r in withdrawals)


def legacy_release(kind, versions, withdrawals):
    """The newest release readable without a minimum-version check.
    When a newer extension narrows its OS support, prefer the last release
    that works across the old systems. Old clients only see one row."""
    contract = "format" if kind == "console" else "api"
    candidates = [item for item, _ in versions
                  if item[contract] == 1 and "minHeronite" not in item and not is_revoked(item, withdrawals)]
    if not candidates:
        return None
    if kind == "extensions":
        systems = set().union(*(item.get("os") or EXTENSIONS.OS for item in candidates))
        for item in candidates:
            if systems.issubset(item.get("os") or EXTENSIONS.OS):
                return item
    return candidates[0]


def build(kind):
    """An index with one legacy row per id and optional complete release
    rows. Heronite 2.5 and older only read the original array."""
    primary, extra, blobs = [], [], {}
    withdrawals = revoked() if kind == "extensions" else []
    for eid, entry in entries(kind):
        try:
            versions = list(build_releases(kind, eid, entry))
            baseline = legacy_release(kind, versions, withdrawals)
            for item, files in versions:
                if item is baseline:
                    primary.append(item)
                    blobs.update(files)
                else:
                    extra.append(item)
                    blobs.update({mirror_path(kind, item, path): data for path, data in files.items()})
        except Fail as err:
            fail(f"{KINDS[kind]['dir']}/entries/{eid}.json: {err}")
    index = {"index": 1, "type": KINDS[kind]["type"], "name": "Heronite", KINDS[kind]["key"]: primary}
    if kind == "extensions":
        index = {"type": "extensions", "version": 1, "name": "Heronite", "revoked": withdrawals, "extensions": primary}
    if extra:
        index["releases"] = extra
    if kind == "console":
        kind_checks(CONSOLE.check_index, index)
        for item in extra:
            kind_checks(CONSOLE.check_index, {**index, "themes": [item], "releases": []})
    count, size = (2000, 4 * MB) if kind == "extensions" else (500, MB)
    if len(primary) + len(extra) > count or len(text(index).encode()) > size:
        fail(f"{kind}: the list exceeds {count} releases or {size} bytes")
    return index, blobs


def by_id(kind, index):
    """All releases, highest first, including ids invisible to old clients."""
    grouped = {}
    for item in index[KINDS[kind]["key"]] + index.get("releases", []):
        grouped.setdefault(item["id"], []).append(item)
    for items in grouped.values():
        items.sort(key=lambda i: version_key(i["version"]), reverse=True)
    return grouped


def revoked():
    if not REVOKED.exists():
        return []
    try:
        data = json.loads(REVOKED.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        fail(f"extensions/revoked.json: not JSON ({e})")
    return kind_checks(EXTENSIONS.check_revoked, data)


def text(index):
    return json.dumps(index, indent=2, ensure_ascii=False) + "\n"


def index_path(kind):
    return ROOT / KINDS[kind]["dir"] / "index.json"


# ---- versions -------------------------------------------------------------


def version_key(v):
    """SemVer precedence, including numeric prerelease parts. Ignore build metadata."""
    m = VERSION.fullmatch(v) if isinstance(v, str) and v.isascii() else None
    if not m:
        return None
    major, minor, patch, pre = m.groups()
    numbers = (major, minor, patch)
    if any(len(n) > 20 or str(int(n)) != n or int(n) >= 2**64 for n in numbers):
        return None
    parts = pre.split(".") if pre else []
    if any(not n or (n.isdigit() and n.startswith("0") and n != "0") for n in parts):
        return None
    if "+" in v and not all(v.split("+")[1].split(".")):
        return None
    order = tuple((0, len(n), n) if n.isdigit() else (1, 0, n) for n in parts)
    return (int(major), int(minor), int(patch), not pre, order)


# ---- git ------------------------------------------------------------------


def git(*args, cwd=ROOT):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def at(base, path):
    """The file `path` at `base`, or None."""
    r = subprocess.run(["git", "show", f"{base}:{path}"], cwd=ROOT, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def maintainers():
    path = ROOT / ".github" / "maintainers"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {ln.strip().lower() for ln in lines if ln.strip() and not ln.startswith("#")}


# ---- commands -------------------------------------------------------------


def cmd_build(args):
    for kind in KINDS:
        index, _ = build(kind)
        index_path(kind).write_text(text(index), encoding="utf-8")
        print(f"wrote {index_path(kind).relative_to(ROOT)} ({len(by_id(kind, index))} add-ons)")


def cmd_check(args):
    stale = []
    for kind in KINDS:
        index, _ = build(kind)
        path = index_path(kind)
        if not path.exists() or path.read_text(encoding="utf-8") != text(index):
            stale.append(str(path.relative_to(ROOT)))
    if stale:
        fail(f"out of date: {', '.join(stale)}; run python3 scripts/addons.py build")
    print("every list is up to date")


def cmd_mirror(args):
    out = Path(args.dir).resolve()
    for kind in KINDS:
        index, blobs = build(kind)
        folder = out / KINDS[kind]["dir"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.json").write_text(text(index), encoding="utf-8")
        for rel, data in blobs.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_bytes(data)
        print(f"{folder / 'index.json'}: {len(by_id(kind, index))} add-ons, their files beside it")


def cmd_health(args):
    broken = []
    for kind in KINDS:
        for eid, e in entries(kind):
            try:
                for pins in releases(kind, eid, e):
                    if kind == "metadata":
                        for f in pins["files"].values():
                            checked(f["url"], f["sha256"], max(LIMIT["source.toml"], LIMIT["source.js"]))
                    elif kind == "extensions":
                        checked(pins["package"]["url"], pins["package"]["sha256"], LIMIT["extension"])
                    else:
                        checked(pins["package"]["url"], pins["package"]["sha256"], LIMIT["package"])
                        for key in ("preview", "previewLight"):
                            if key in pins:
                                fetch(pins[key], LIMIT["preview"])
            except Fail as err:
                broken.append(f"- `{KINDS[kind]['dir']}/entries/{eid}.json`: {err}")
    report = "\n".join(broken) if broken else "Every pinned file is there, as approved."
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(f"## Add-ons' files\n\n{report}\n", encoding="utf-8")
    if broken:
        sys.exit(1)


def release_contents(item):
    """The verified bytes may move to another pinned address."""
    files = dict(item.get("files", {}))
    for name in ("package", "preview", "previewLight"):
        if name in item:
            files[name] = item[name]
    return {name: (ref["sha256"], ref["size"]) for name, ref in files.items()}


def update_problems(eid, prior, now, withdrawals=()):
    """Retain a compatible upgrade path without republishing different files
    under an already reviewed version."""
    problems = []
    for old in prior:
        version = version_key(old["version"])
        previous = next((i for i in now if version_key(i["version"]) == version), None)
        if previous:
            if (previous["version"] != old["version"] or previous.get("minHeronite") != old.get("minHeronite")
                    or release_contents(previous) != release_contents(old)):
                problems.append(f"{eid}: changing files or requirements for {old['version']} needs a higher version")
            continue
        # If the new version raises requirements, carry the old pins
        # forward in previous. Deleting the entire entry remains possible.
        if not is_revoked(old, withdrawals) and not any(covers(item, old) and not is_revoked(item, withdrawals) for item in now):
            problems.append(f"{eid}: keep {old['version']} in previous or provide a newer compatible release")
    return problems


def covers(new, old):
    if version_key(new["version"]) <= version_key(old["version"]):
        return False
    if new.get("api", new.get("format")) > old.get("api", old.get("format")):
        return False
    if "minHeronite" in new and ("minHeronite" not in old or version_key(new["minHeronite"]) > version_key(old["minHeronite"])):
        return False
    return set(old.get("os") or EXTENSIONS.OS).issubset(new.get("os") or EXTENSIONS.OS)


def cmd_pr_check(args):
    author = args.author.lower()
    is_maintainer = author in maintainers()
    problems, notes = [], []
    changed = [ln.split("\t") for ln in git("diff", "--name-status", "--no-renames", f"{args.base}...HEAD").splitlines() if ln]
    touched = {}
    for status, path in changed:
        m = re.fullmatch(r"(metadata|themes/desktop|themes/console|extensions)/entries/([^/]+)\.json", path)
        if not m:
            if not is_maintainer:
                problems.append(f"`{path}`: only a maintainer changes anything but an entry")
            continue
        kind = next(k for k, v in KINDS.items() if v["dir"] == m.group(1))
        eid = m.group(2)
        old_text = at(args.base, path) if status in ("M", "D") else None
        old = json.loads(old_text) if old_text else None
        new = json.loads((ROOT / path).read_text(encoding="utf-8")) if status in ("A", "M") else None
        if not is_maintainer:
            if old is not None and str(old.get("owner", "")).lower() != author:
                problems.append(f"`{path}`: {eid} belongs to {old.get('owner')}; only they or a maintainer change it")
            if new is not None and str(new.get("owner", "")).lower() != author:
                problems.append(f"`{path}`: owner must be your account ({args.author})")
        touched.setdefault(kind, []).append((status, eid, old, new))
    for kind, changes in touched.items():
        try:
            index, _ = build(kind)
        except Fail as err:
            problems.append(str(err))
            continue
        built = by_id(kind, index)
        legacy = {item["id"]: item["version"] for item in index[KINDS[kind]["key"]]}
        base_text = at(args.base, f"{KINDS[kind]['dir']}/index.json")
        published = by_id(kind, json.loads(base_text)) if base_text else {}
        for status, eid, old, new in changes:
            if status == "D":
                notes.append(f"- **{eid}** ({kind}): removed from the list")
                continue
            now, prior = built[eid], published.get(eid, [])
            problems.extend(update_problems(eid, prior, now, index.get("revoked", [])))
            item = now[0]
            line = f"- **{eid}** ({kind}): " + (f"{prior[0]['version']} → {item['version']}" if prior else f"new, {item['version']}")
            if len(now) > 1:
                line += ", also " + ", ".join(i["version"] for i in now[1:])
            line += f". Heronite 2.5.0: **{legacy.get(eid, 'not listed')}**"
            line += f". By {new['owner']}, from {new['repository']}"
            if old is not None and kind in ("themes", "console", "extensions"):
                a, b = pinned(old["package"]["url"]), pinned(new["package"]["url"])
                if a[0] == b[0] == "github.com" and a[1] == b[1] and a[2] != b[2] and not a[2].startswith("tag:") and not b[2].startswith("tag:"):
                    line += f" ([what changed](https://github.com/{b[1]}/compare/{a[2]}...{b[2]}))"
            if old is not None and kind == "metadata":
                a, b = pinned(old["files"]["source.js"]["url"]), pinned(new["files"]["source.js"]["url"])
                if a[0] == b[0] == "github.com" and a[1] == b[1] and a[2] != b[2]:
                    line += f" ([what changed](https://github.com/{b[1]}/compare/{a[2]}...{b[2]}))"
            notes.append(line)
    report = "\n".join(notes) or ("" if problems else "No entry changed.")
    if problems:
        report = (report + "\n\n" if report else "") + "**Problems**\n\n" + "\n".join(f"- {p}" for p in problems)
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(f"## Add-ons in this pull request\n\n{report}\n", encoding="utf-8")
    if problems:
        sys.exit(1)


def cmd_pack(args):
    folder = Path(args.folder).resolve()
    if (folder / EXTENSIONS.MANIFEST).is_file():
        fail("an extension's package is written by Heronite: heronite-rs ext pack FOLDER OUT_DIR")
    if (folder / CONSOLE.MANIFEST).is_file():
        # Checked first, as the app's pack does: a package it would refuse is not written.
        info = kind_checks(CONSOLE.check, kind_checks(CONSOLE.read_folder, folder))
        data = kind_checks(CONSOLE.pack, folder)
        out = Path(args.out_dir) / f"{info['id']}-{info['version']}{CONSOLE.SUFFIX}"
    else:
        manifest = tomllib.loads((folder / "theme.toml").read_text(encoding="utf-8"))
        data = THEMES.pack(folder)
        out = Path(args.out_dir) / f"{manifest['id']}-{manifest['version']}{THEMES.SUFFIX}"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"wrote {out} (sha256 {hashlib.sha256(data).hexdigest()})")


def cmd_pin(args):
    kind, eid, clone = args.kind, args.id, Path(args.repo).resolve()
    path = ROOT / KINDS[kind]["dir"] / "entries" / f"{eid}.json"
    e = json.loads(path.read_text(encoding="utf-8"))
    if args.keep_current:
        keys = ENTRY_FILES[kind] | {"minHeronite"}
        e.setdefault("previous", []).insert(0, {key: copy.deepcopy(value) for key, value in e.items() if key in keys})
    if args.min_heronite is not None:
        if version_key(args.min_heronite) is None:
            fail("--min-heronite needs a semantic version")
        e["minHeronite"] = args.min_heronite
    commit = git("rev-parse", "HEAD", cwd=clone).strip()

    def moved(url, new_path=None):
        forge, repo, old, file_path = pinned(url)
        if forge != "github.com" or old.startswith("tag:"):
            fail(f"{url}: pin moves raw.githubusercontent.com addresses only")
        file_path = new_path or file_path
        return f"https://raw.githubusercontent.com/{repo}/{commit}/{file_path}", file_path

    def blob(file_path):
        return subprocess.run(["git", "-C", str(clone), "show", f"{commit}:{file_path}"], capture_output=True, check=True).stdout

    if kind == "metadata":
        for f in e["files"].values():
            f["url"], file_path = moved(f["url"])
            f["sha256"] = hashlib.sha256(blob(file_path)).hexdigest()
    elif kind == "extensions":
        # The highest version of its package in the folder its entry names.
        packages = str(PurePosixPath(pinned(e["package"]["url"])[3]).parent)
        names = git("ls-tree", "--name-only", commit, f"{packages}/", cwd=clone).split()
        found = []
        for name in names:
            stem = PurePosixPath(name).name
            if stem.startswith(f"{eid}-") and stem.endswith(EXTENSIONS.SUFFIX):
                key = version_key(stem[len(eid) + 1 : -len(EXTENSIONS.SUFFIX)])
                if key is not None:
                    found.append((key, name))
        if not found:
            fail(f"{packages}/ at {commit[:12]} holds no {eid}-<version>{EXTENSIONS.SUFFIX}")
        e["package"]["url"], file_path = moved(e["package"]["url"], max(found)[1])
        e["package"]["sha256"] = hashlib.sha256(blob(file_path)).hexdigest()
    else:
        theme_dir = str(PurePosixPath(pinned(e["preview"])[3]).parent)
        if kind == "console":
            version, suffix = json.loads(blob(f"{theme_dir}/{CONSOLE.MANIFEST}").decode())["version"].strip(), CONSOLE.SUFFIX
        else:
            version, suffix = tomllib.loads(blob(f"{theme_dir}/theme.toml").decode())["version"], THEMES.SUFFIX
        packages = str(PurePosixPath(pinned(e["package"]["url"])[3]).parent)
        e["package"]["url"], file_path = moved(e["package"]["url"], f"{packages}/{eid}-{version}{suffix}")
        archive = blob(file_path)
        e["package"]["sha256"] = hashlib.sha256(archive).hexdigest()
        e["preview"], _ = moved(e["preview"])
        if kind == "themes":
            with zipfile.ZipFile(io.BytesIO(archive)) as package:
                if "preview-light.webp" in package.namelist():
                    if "previewLight" in e:
                        e["previewLight"], _ = moved(e["previewLight"])
                    else:
                        e["previewLight"], _ = moved(e["preview"], f"{theme_dir}/preview-light.webp")
                else:
                    e.pop("previewLight", None)
    path.write_text(json.dumps(e, indent=2) + "\n", encoding="utf-8")
    print(f"{path.relative_to(ROOT)} now points at {commit[:12]} (push that commit before the pull request)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--local", action="append", default=[], metavar="OWNER/REPO=PATH", help="read that repository from a clone")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build").set_defaults(run=cmd_build)
    sub.add_parser("check").set_defaults(run=cmd_check)
    sub.add_parser("health").set_defaults(run=cmd_health)
    p = sub.add_parser("mirror")
    p.add_argument("dir")
    p.set_defaults(run=cmd_mirror)
    p = sub.add_parser("pr-check")
    p.add_argument("--base", required=True)
    p.add_argument("--author", required=True)
    p.set_defaults(run=cmd_pr_check)
    p = sub.add_parser("pack")
    p.add_argument("folder")
    p.add_argument("out_dir")
    p.set_defaults(run=cmd_pack)
    p = sub.add_parser("pin")
    p.add_argument("--repo", required=True)
    p.add_argument("--keep-current", action="store_true", help="retain the current file pins in previous")
    p.add_argument("--min-heronite", help="require this Heronite version for the new release")
    p.add_argument("kind", choices=sorted(KINDS))
    p.add_argument("id")
    p.set_defaults(run=cmd_pin)
    args = parser.parse_args()
    for item in args.local:
        repo, _, path = item.partition("=")
        LOCAL[repo.lower()] = Path(path).resolve()
    try:
        args.run(args)
    except Fail as err:
        sys.exit(f"addons: {err}")


if __name__ == "__main__":
    main()
