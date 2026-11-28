#!/usr/bin/env python3
"""The checks of a console theme, and its entry in a list ("type":
"console-themes"), as Heronite's crates/themes/src/console.rs makes them.

A package is a folder, or a zip of it (.heronite-console-theme):

    console-theme.json   the theme: format, id, name, author, version
                         (semver), description, license, homepage, tags,
                         tabs and their layouts, background.image
    preview.webp         a picture of it, 960 x 540, static WebP
    README.md, LICENSE   text (LICENSE.md and LICENSE.txt too)
    images/<file>        pictures (WebP, PNG, JPEG) its background.image names

addons.py takes each theme out of its pinned package with unzip() (the
app's rules for a zip: only those files, nothing outside the folder,
within size), runs entry() on the folder and keeps the pinned addresses.
check_index() reads a built list as the app does: one wrong entry refuses
the whole list. pack() is the deterministic zip of a folder: the same
folder always gives the same bytes.

Run alone, it builds a list from the theme folders next to it. No
third-party packages.
"""

import argparse
import hashlib
import io
import json
import re
import struct
import sys
import unicodedata
import urllib.parse
import zipfile
from pathlib import Path

INDEX = 1
TYPE = "console-themes"
# The theme format this list's Heronite reads (console_theme::FORMAT).
FORMAT = 1
ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT
BASE = "https://example.org/themes/console/"
SUFFIX = ".heronite-console-theme"

KB = 1024
MB = 1024 * KB
MANIFEST = "console-theme.json"
PREVIEW = "preview.webp"
README = "README.md"
LICENSES = ("LICENSE", "LICENSE.md", "LICENSE.txt")
RECORD = "install.json"  # the app's own, beside an installed theme
FOLDERS = ("images",)
IMAGE_EXTENSIONS = ("webp", "png", "jpg", "jpeg")

MAX_MANIFEST = 256 * KB
MAX_TEXT = 64 * KB  # README.md, LICENSE
MAX_PREVIEW = 512 * KB
MAX_IMAGE = 4 * MB
MAX_IMAGE_SIDE = 4096
MAX_IMAGE_PIXELS = 16_000_000
MAX_ARCHIVE = 16 * MB  # the zip
MAX_FILES = 32
MAX_TOTAL = 24 * MB  # its files together
MAX_RATIO = 200  # how many times its compressed size a file may unpack to
RATIO_FLOOR = 64 * KB  # ... when it is larger than this
PREVIEW_SIZE = (960, 540)

MAX_NAME = 40
MAX_AUTHOR = 64
MAX_DESCRIPTION = 300
MAX_LICENSE = 64
MAX_LINK = 512
MAX_VERSION = 64
MAX_TAGS = 6
MAX_TAG = 24
MAX_TABS = 6
# What a list may be (crates/themes/src/index.rs).
MAX_INDEX_BYTES = 1 * MB
MAX_ENTRIES = 500

# console_theme::Layout.
LAYOUTS = ("shelves", "spotlight", "cinema", "dashboard", "grid", "wheel", "carousel", "xbox")
# Console mode's own themes (presets::all() and classic): a package may not
# take their ids, as console mode upgrades those by id.
BUILT_IN = ("classic", "minimal", "pulse", "cinema", "arcade", "hub", "living-room")

ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_NUM = r"(?:0|[1-9][0-9]*)"
_PRE = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD = r"[0-9A-Za-z-]+"
SEMVER = re.compile(rf"^({_NUM})\.({_NUM})\.({_NUM})(?:-{_PRE}(?:\.{_PRE})*)?(?:\+{_BUILD}(?:\.{_BUILD})*)?$", re.ASCII)
SHA256 = re.compile(r"^[0-9a-f]{64}$")

# Invisible formatting characters (heronite_package::id::is_format_char).
FORMAT_CHARS = (
    (0xAD, 0xAD), (0x600, 0x605), (0x61C, 0x61C), (0x6DD, 0x6DD), (0x70F, 0x70F), (0x890, 0x891),
    (0x8E2, 0x8E2), (0x180E, 0x180E), (0x200B, 0x200F), (0x2028, 0x202E), (0x2060, 0x2064),
    (0x2066, 0x206F), (0xFEFF, 0xFEFF), (0xFFF9, 0xFFFB), (0x110BD, 0x110BD), (0x110CD, 0x110CD),
    (0x13430, 0x1343F), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0001, 0xE0001), (0xE0020, 0xE007F),
)


def fail(msg):
    sys.exit(f"console-themes-index: {msg}")


# ---- text and names -------------------------------------------------------


def valid_id(value):
    return isinstance(value, str) and 2 <= len(value) <= 40 and bool(ID.match(value))


def is_format_char(c):
    n = ord(c)
    return any(lo <= n <= hi for lo, hi in FORMAT_CHARS)


def text_problem(field, value, limit, lines=False):
    """Why `value` is not 1 to `limit` characters of text an author may
    write (heronite_package::id::check_text), or None."""
    if value == "":
        return f"{field} is empty"
    if len(value) > limit:
        return f"{field} is longer than {limit} characters"
    if any(unicodedata.category(c) == "Cc" and not (lines and c == "\n") for c in value):
        return f"{field} has control characters or line breaks"
    if any(is_format_char(c) for c in value):
        return f"{field} has invisible formatting characters"
    return None


def https_url(url):
    if not isinstance(url, str) or any(c.isspace() or unicodedata.category(c) == "Cc" for c in url):
        return False
    try:
        u = urllib.parse.urlsplit(url)
        return u.scheme == "https" and bool(u.hostname) and u.username is None and u.password is None
    except ValueError:
        return False


def is_windows_reserved(name):
    """A name Windows cannot hold (heronite_package::id::is_windows_reserved)."""
    if not name or name.endswith((".", " ")):
        return True
    if any(unicodedata.category(c) == "Cc" or c in '<>:"/\\|?*' for c in name):
        return True
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    if stem in ("CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"):
        return True
    for device in ("COM", "LPT"):
        if stem.startswith(device) and stem[3:] in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "\u00b9", "\u00b2", "\u00b3"):
            return True
    return False


def asset_path(rel, folder="images/"):
    """One plain picture right under `folder` (crates/themes manifest::asset_path)."""
    if not rel.startswith(folder):
        return False
    name = rel[len(folder) :]
    stem, dot, ext = name.rpartition(".")
    return (
        bool(dot)
        and bool(stem)
        and len(name) <= 96
        and not name.startswith(".")
        and all(c.isascii() and (c.isalnum() or c in "_.-") for c in name)
        and ext.lower() in IMAGE_EXTENSIONS
        and not is_windows_reserved(name)
    )


def cap(rel):
    """The largest a file at `rel` may be; None for a file a console theme
    may not have."""
    if rel == MANIFEST:
        return MAX_MANIFEST
    if rel == README or rel in LICENSES:
        return MAX_TEXT
    if rel == PREVIEW:
        return MAX_PREVIEW
    if asset_path(rel):
        return MAX_IMAGE
    return None


# ---- reading a package ----------------------------------------------------


def read_folder(folder):
    """The files of a package folder, as (path, bytes) sorted by path. Hidden
    files are left out; anything a console theme may not have refuses it."""
    files, total = [], 0

    def walk(directory, prefix):
        nonlocal total
        for path in sorted(directory.iterdir()):
            name = path.name
            if name.startswith(".") or (not prefix and name == RECORD):
                continue
            rel = f"{prefix}{name}"
            if is_windows_reserved(name):
                fail(f"{folder.name}: {rel} is a name Windows cannot hold")
            if path.is_symlink():
                fail(f"{folder.name}: {rel} is a link")
            if path.is_dir():
                if prefix or name not in FOLDERS:
                    fail(f"{folder.name}: {rel}/ is not a folder a console theme has ({', '.join(FOLDERS)})")
                walk(path, f"{rel}/")
                continue
            if not path.is_file():
                fail(f"{folder.name}: {rel} is not a file")
            limit = cap(rel)
            if limit is None:
                fail(f"{folder.name}: {rel} is a file a console theme may not have")
            if len(files) >= MAX_FILES:
                fail(f"{folder.name}: more than {MAX_FILES} files")
            with path.open("rb") as f:
                data = f.read(limit + 1)
            if len(data) > limit:
                fail(f"{folder.name}: {rel} is larger than {limit} bytes")
            total += len(data)
            if total > MAX_TOTAL:
                fail(f"{folder.name}: its files are more than {MAX_TOTAL} bytes")
            files.append((rel, data))

    walk(folder, "")
    return sorted(files)


def zip_parts(raw):
    if raw.startswith("/") or any(c in raw for c in "\\:\0"):
        return None
    parts = [p for p in raw.split("/") if p]
    if any(p in (".", "..") for p in parts):
        return None
    return parts


def unzip(data):
    """The files of a package's zip, as (path, bytes) in the zip's order,
    refused as the app refuses them (heronite_package::archive)."""
    if len(data) > MAX_ARCHIVE:
        fail(f"the package is larger than {MAX_ARCHIVE} bytes")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError) as e:
        fail(f"the package is not a zip ({e})")
    if len(infos) > MAX_FILES:
        fail(f"the package has {len(infos)} entries; at most {MAX_FILES}")
    if len({i.filename for i in infos}) != len(infos):
        fail("the package names a file twice")
    entries = []
    for info in infos:
        raw = info.filename
        parts = zip_parts(raw)
        if parts is None:
            fail(f"the package holds an unsafe path: {raw!r}")
        # What archivers on macOS add.
        if parts[:1] == ["__MACOSX"] or parts[-1:] == [".DS_Store"]:
            continue
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            fail(f"the package holds a link: {raw}")
        if info.flag_bits & 0x1:
            fail(f"the package holds an encrypted file: {raw}")
        bad = next((p for p in parts if is_windows_reserved(p)), None)
        if bad is not None:
            fail(f"the package holds {raw} ({bad!r} is a name Windows cannot hold)")
        if info.is_dir() or not parts:
            continue
        entries.append((parts, info))
    # The files at the top, or all in one folder at the top.
    first = entries[0][0] if entries else []
    strip = 1 if len(first) >= 2 and all(len(p) >= 2 and p[0] == first[0] for p, _ in entries) else 0
    files, exact, files_lc, dirs_lc, total = [], set(), set(), set(), 0
    for parts, info in entries:
        rest = parts[strip:]
        path = "/".join(rest)
        limit = cap(path)
        if limit is None:
            fail(f"the package holds a file a console theme may not have: {path}")
        lower = path.lower()
        if path in exact:
            fail(f"the package holds {path} twice")
        if lower in files_lc:
            fail(f"the package holds {path} twice, in another case")
        folders = ["/".join(rest[:n]).lower() for n in range(1, len(rest))]
        if lower in dirs_lc or any(d in files_lc for d in folders):
            fail(f"the package holds {path} both as a file and a folder")
        ratio = max(info.compress_size * MAX_RATIO, RATIO_FLOOR)
        most = min(limit, MAX_TOTAL - total, ratio)
        if info.file_size > most:
            fail(f"{path}: larger than {most} bytes (its kind's limit, the package's {MAX_TOTAL}, or {MAX_RATIO} times its compressed size)")
        try:
            with z.open(info) as f:
                body = f.read(most + 1)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError) as e:
            fail(f"{path}: cannot be read ({e})")
        if len(body) > most:
            fail(f"{path}: unpacks to more than {most} bytes")
        total += len(body)
        exact.add(path)
        files_lc.add(lower)
        dirs_lc.update(folders)
        files.append((path, body))
    return files


# ---- pictures -------------------------------------------------------------


def picture(name, b):
    """(format, width, height, animated) of a WebP, PNG or JPEG, from its
    header (crates/themes validate::sniff_picture)."""
    if b.startswith(b"GIF8"):
        fail(f"{name}: a GIF; use a static PNG, JPEG or WebP")
    if len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        if struct.unpack("<I", b[4:8])[0] + 8 != len(b):
            fail(f"{name}: the WebP's RIFF size does not match the file")
        size, animated, at = None, False, 12
        while at + 8 <= len(b):
            tag = b[at : at + 4]
            length = struct.unpack("<I", b[at + 4 : at + 8])[0]
            data = at + 8
            end = data + length
            if end > len(b):
                fail(f"{name}: a WebP chunk runs past the file")
            chunk = b[data:end]
            if tag == b"VP8X":
                if len(chunk) < 10:
                    fail(f"{name}: a broken VP8X chunk")
                animated |= bool(chunk[0] & 0x02)
                size = size or (int.from_bytes(chunk[4:7], "little") + 1, int.from_bytes(chunk[7:10], "little") + 1)
            elif tag == b"VP8 ":
                if chunk[3:6] != b"\x9d\x01\x2a" or len(chunk) < 10:
                    fail(f"{name}: not a valid lossy WebP")
                w, h = struct.unpack("<HH", chunk[6:10])
                size = size or (w & 0x3FFF, h & 0x3FFF)
            elif tag == b"VP8L":
                if chunk[:1] != b"\x2f" or len(chunk) < 5:
                    fail(f"{name}: not a valid lossless WebP")
                bits = int.from_bytes(chunk[1:5], "little")
                size = size or ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
            elif tag in (b"ANIM", b"ANMF"):
                animated = True
            at = end + (length & 1)
        if size is None:
            fail(f"{name}: a WebP without a picture")
        return "webp", size[0], size[1], animated
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        if b[12:16] != b"IHDR" or len(b) < 24:
            fail(f"{name}: a PNG without its header")
        w, h = struct.unpack(">II", b[16:24])
        animated, at = False, 8
        while at + 8 <= len(b):
            length = struct.unpack(">I", b[at : at + 4])[0]
            tag = b[at + 4 : at + 8]
            if tag == b"acTL":
                animated = True
            if tag in (b"IDAT", b"IEND"):
                break
            at += 12 + length
        return "png", w, h, animated
    if b.startswith(b"\xff\xd8\xff"):
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            marker = b[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", b[i + 5 : i + 9])
                return "jpeg", w, h, False
            if marker in (0xFF, 0x01) or 0xD0 <= marker <= 0xD9:
                i += 1 if marker == 0xFF else 2
                continue
            i += 2 + struct.unpack(">H", b[i + 2 : i + 4])[0]
        fail(f"{name}: no size in the JPEG")
    fail(f"{name}: not a PNG, JPEG or WebP picture")


def check_image(name, data):
    """A static PNG, JPEG or WebP within the limits (validate::validate_image;
    the app also decodes it, which this does not)."""
    if len(data) > MAX_IMAGE:
        fail(f"{name} is larger than {MAX_IMAGE} bytes")
    fmt, w, h, animated = picture(name, data)
    if animated:
        fail(f"{name}: animated pictures are not allowed")
    if not (0 < w <= MAX_IMAGE_SIDE and 0 < h <= MAX_IMAGE_SIDE):
        fail(f"{name}: is {w}x{h}; a side may be 1 to {MAX_IMAGE_SIDE} px")
    if w * h > MAX_IMAGE_PIXELS:
        fail(f"{name}: is {w}x{h}; at most {MAX_IMAGE_PIXELS} pixels")
    return fmt, w, h


def check_preview(data):
    """A list's preview: a static WebP of 960 x 540, at most 512 KB."""
    if len(data) > MAX_PREVIEW:
        fail(f"{PREVIEW} is larger than {MAX_PREVIEW} bytes")
    fmt, w, h = check_image(PREVIEW, data)
    if fmt != "webp":
        fail(f"{PREVIEW}: a preview is a WebP picture")
    if (w, h) != PREVIEW_SIZE:
        fail(f"{PREVIEW}: is {w}x{h}; it must be {PREVIEW_SIZE[0]}x{PREVIEW_SIZE[1]}")


# ---- console-theme.json ---------------------------------------------------


def refuse_constant(name):
    raise ValueError(f"{name} is not JSON")


def check(files):
    """Checks a package's files as the app reads them (console::assemble),
    with what a list adds: a licence, a 960 x 540 preview, tabs whose
    layouts this Heronite knows. Returns the fields of its entry."""
    by_name = dict(files)

    def problem(msg):
        fail(f"{MANIFEST}: {msg}")

    if MANIFEST not in by_name:
        fail(f"{MANIFEST} is missing")
    try:
        raw = json.loads(by_name[MANIFEST].decode("utf-8"), parse_constant=refuse_constant)
    except UnicodeDecodeError:
        fail(f"{MANIFEST} is not UTF-8 text")
    except ValueError as e:
        problem(f"not JSON: {e}")
    if not isinstance(raw, dict):
        problem("not a JSON object")

    fmt = raw.get("format")
    if isinstance(fmt, bool) or not isinstance(fmt, int) or fmt < 1:
        problem("format must be a whole number from 1 (the app's export writes it)")
    if fmt > FORMAT:
        problem(f"this theme needs a newer Heronite (theme format {fmt}, this list reads {FORMAT})")
    tid = raw.get("id")
    if not valid_id(tid):
        problem(f"id {tid!r}: 2 to 40 lowercase letters, digits and dashes")
    if tid in BUILT_IN:
        problem(f"id {tid!r} is a built-in theme's")

    def text(key, limit, lines=False, required=True):
        value = raw.get(key)
        if value is None and not required:
            return None
        if not isinstance(value, str):
            problem(f"{key} is missing or not text")
        if not value.strip():
            if required:
                problem(f"{key} is empty")
            return None
        why = text_problem(key, value, limit, lines)
        if why:
            problem(why)
        return value.strip()

    name = text("name", MAX_NAME)
    author = text("author", MAX_AUTHOR)
    description = text("description", MAX_DESCRIPTION, lines=True)
    version = text("version", MAX_VERSION)
    m = SEMVER.match(version)
    if not m or any(int(n) >= 2**64 for n in m.groups()):
        problem(f"version {version!r} is not semver (write 1.0.0, 1.2.3)")
    license_ = text("license", MAX_LICENSE)
    homepage = text("homepage", MAX_LINK, required=False)
    if homepage is not None and not https_url(homepage):
        problem("homepage is not an https address")

    tags = raw.get("tags", [])
    if tags is None:
        tags = []
    if not isinstance(tags, list) or len(tags) > MAX_TAGS or not all(valid_id(t) and len(t) <= MAX_TAG for t in tags):
        problem(f"tags: at most {MAX_TAGS}, lowercase words of up to {MAX_TAG} characters")

    tabs = raw.get("tabs")
    if not isinstance(tabs, list) or not 1 <= len(tabs) <= MAX_TABS:
        problem(f"tabs must list 1 to {MAX_TABS} tabs")
    layouts = []
    for i, tab in enumerate(tabs, 1):
        if not isinstance(tab, dict):
            problem(f"tab {i} is not an object")
        layout = tab.get("layout")
        if layout not in LAYOUTS:
            problem(f"tab {i}: layout {layout!r}; one of {', '.join(LAYOUTS)}")
        if layout not in layouts:
            layouts.append(layout)

    # Its picture: one of its own files.
    background = raw.get("background", {})
    if not isinstance(background, dict):
        problem("background is not an object")
    image = background.get("image", "")
    if not isinstance(image, str):
        problem("background.image is not text")
    image = image.strip()
    if background.get("source") == "image" and not image:
        problem("background.source is \"image\" but background.image names none")
    if image:
        if not asset_path(image):
            problem(f"background.image {image!r}: a picture of the package, images/<file>")
        if image not in by_name:
            fail(f"{image} is missing (background.image names it)")

    if PREVIEW not in by_name:
        fail(f"{PREVIEW} is missing")
    check_preview(by_name[PREVIEW])
    for rel, data in files:
        if rel.startswith("images/"):
            check_image(rel, data)
        elif rel == README or rel in LICENSES:
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                fail(f"{rel} is not UTF-8 text")

    out = {"id": tid, "name": name, "version": version, "format": fmt, "author": author, "license": license_}
    if homepage is not None:
        out["homepage"] = homepage
    out.update({"description": description, "tags": tags, "layouts": layouts})
    return out


# ---- the entry and the package --------------------------------------------


def ref(url, data):
    return {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def entry(folder, base, package_base, pack_dir):
    """The theme in `folder` (named after its id) checked, and its entry in
    a list: its preview at <base><id>/preview.webp, its package at
    <package_base><id>-<version>.heronite-console-theme."""
    files = read_folder(folder)
    out = check(files)
    tid = out["id"]
    if tid != folder.name:
        fail(f"{folder.name}: its id is {tid!r}; name the folder after it")
    package = pack(folder)
    if len(package) > MAX_ARCHIVE:
        fail(f"{tid}: its package is larger than {MAX_ARCHIVE} bytes")
    name = f"{tid}-{out['version']}{SUFFIX}"
    if pack_dir is not None:
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / name).write_bytes(package)
    out["preview"] = ref(f"{base}{tid}/{PREVIEW}", dict(files)[PREVIEW])
    out["package"] = ref(f"{package_base}{name}", package)
    return out


def pack(folder):
    """The package folder as a zip that is byte-for-byte the same every
    time, the shape of the app's console::pack_folder: its files by the
    package's rules, sorted by path, deflated, dated 1980-01-01, mode 644,
    the same headers. Python's zlib compresses differently from the app's
    (zlib-rs), so the bytes, and the SHA-256, are not the app's; each reads
    the other's, and an entry pins whichever was committed."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel, data in read_folder(folder):
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=6)
    return buf.getvalue()


# ---- the list -------------------------------------------------------------


def check_index(index):
    """Reads a list of console themes as the app does (console::parse_index):
    one wrong entry refuses it."""
    body = text_of(index).encode("utf-8")
    if len(body) > MAX_INDEX_BYTES:
        fail(f"the list is larger than {MAX_INDEX_BYTES} bytes")
    if index.get("index") != INDEX or index.get("type") != TYPE:
        fail(f"the list must be index {INDEX}, type {TYPE!r}")
    items = index.get("themes")
    if not isinstance(items, list):
        fail("themes is missing")
    if len(items) > MAX_ENTRIES:
        fail(f"more than {MAX_ENTRIES} themes")
    seen = set()
    for e in items:
        if not isinstance(e, dict):
            fail("a theme is not an object")
        tid = e.get("id")
        if not valid_id(tid):
            fail(f"console theme id {tid!r} is not valid")

        def bad(msg):
            fail(f"console theme {tid}: {msg}")

        for key, limit, lines, required in (
            ("name", MAX_NAME, False, True), ("author", MAX_AUTHOR, False, True), ("description", MAX_DESCRIPTION, True, True),
            ("version", MAX_VERSION, False, True), ("license", MAX_LICENSE, False, False), ("homepage", MAX_LINK, False, False),
            ("repo", MAX_LINK, False, False),
        ):
            value = e.get(key)
            if value is None and not required:
                continue
            if not isinstance(value, str):
                bad(f"{key} is missing or not text")
            why = text_problem(key, value, limit, lines)
            if why:
                bad(why)
            if key in ("name", "author") and not value.strip():
                bad(f"{key} is empty")
            if key in ("homepage", "repo") and value.strip() and not https_url(value.strip()):
                bad(f"{key} is not an https address")
        m = SEMVER.match(e["version"].strip())
        if not m or any(int(n) >= 2**64 for n in m.groups()):
            bad(f"version {e['version']!r} is not semver")
        fmt = e.get("format")
        if isinstance(fmt, bool) or not isinstance(fmt, int) or not 1 <= fmt < 2**32:
            bad("format must be a whole number from 1")
        for key, most in (("tags", MAX_TAGS), ("layouts", MAX_TABS)):
            words = e.get(key)
            if words is None:
                continue
            if not isinstance(words, list) or len(words) > most or not all(valid_id(w) for w in words):
                bad(f"{key}: at most {most} lowercase words")
        for key, most in (("preview", MAX_PREVIEW), ("package", MAX_ARCHIVE)):
            f = e.get(key)
            if not isinstance(f, dict) or not isinstance(f.get("url"), str) or not isinstance(f.get("sha256"), str):
                bad(f"{key} is {{\"url\", \"sha256\", \"size\"}}")
            if not https_url(f["url"]):
                bad(f"{key}.url is not an https address")
            if not SHA256.match(f["sha256"]):
                bad(f"{key}.sha256 is not a SHA-256")
            size = f.get("size")
            if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= most:
                bad(f"{key}.size must be 1 to {most}")
        if tid in seen:
            fail(f"console theme {tid} is listed twice")
        seen.add(tid)


def build(base, package_base, pack_dir):
    for b in (base, package_base):
        if not b.startswith("https://"):
            fail("the addresses must be https")
    base = base if base.endswith("/") else base + "/"
    package_base = package_base if package_base.endswith("/") else package_base + "/"
    folders = sorted(p for p in FOLDER.iterdir() if p.is_dir() and (p / MANIFEST).is_file())
    if not folders:
        fail(f"no console themes under {FOLDER}")
    index = {"index": INDEX, "type": TYPE, "name": "Heronite", "themes": [entry(f, base, package_base, pack_dir) for f in folders]}
    check_index(index)
    return index


def text_of(index):
    return json.dumps(index, indent=2, ensure_ascii=False) + "\n"


def main():
    global FOLDER
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path, default=FOLDER, help="the folder of the theme folders")
    parser.add_argument("--base", default=BASE, help="where the folders are served")
    parser.add_argument("--package-base", help="where the packages are served (default: <base>packages/)")
    parser.add_argument("--pack-dir", type=Path, help=f"also write each theme's {SUFFIX} package here")
    parser.add_argument("--out", type=Path, help="the list (default: <folder>/index.json)")
    parser.add_argument("--check", action="store_true", help="only say whether the file is up to date")
    args = parser.parse_args()
    FOLDER = args.folder.resolve()
    out = args.out or FOLDER / "index.json"
    base = args.base if args.base.endswith("/") else args.base + "/"
    new = text_of(build(base, args.package_base or base + "packages/", args.pack_dir))
    if args.check:
        old = out.read_text(encoding="utf-8") if out.exists() else ""
        if old != new:
            fail(f"{out} is out of date")
        print(f"{out} is up to date")
        return
    out.write_text(new, encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
