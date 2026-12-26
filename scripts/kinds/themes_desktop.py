#!/usr/bin/env python3
"""The checks of a desktop theme, and its entry in a list ("type": "themes").

addons.py takes each theme out of its pinned package, runs entry() on the
folder (its theme.toml: fields, ranges, colours, and a contrast of at
least 4.5:1 for text, muted and accent against page and panel in every
scheme and variant; its layouts: well-formed XML using only the known
tags, attributes and widgets; its icons: single-colour SVG, no pictures,
text or outside links; its pictures: static WebP, PNG or JPEG within the
size limits) and keeps the pinned addresses. pack() is the deterministic
zip of a folder: the same folder always gives the same bytes.

Run alone, it builds a list from the theme folders next to it, as it did
in Heronite's repository. No third-party packages.
"""

import argparse
import hashlib
import io
import json
import re
import struct
import sys
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

INDEX = 1
TYPE = "themes"
APIS = (1, 2)
ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT
BASE = "https://example.org/themes/"
SUFFIX = ".heronite-theme"

KB = 1024
MB = 1024 * KB
MAX_TEXT = 64 * KB  # theme.toml, README.md, LICENSE, layouts/*.xml
MAX_ICON = 64 * KB
MAX_FONT = 2 * MB
MAX_FONT_FILES = 4
MAX_LAYOUT_NODES = 256
MAX_LAYOUT_DEPTH = 24
MAX_PREVIEW = 512 * KB
MAX_IMAGE = 4 * MB
MAX_IMAGE_SIDE = (3840, 2160)
PREVIEW_SIZE = (960, 600)
MIN_CONTRAST = 4.5

ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
OPTION_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$")
HEX6 = re.compile(r"^#[0-9a-fA-F]{6}$")
HEX68 = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")

TOP_KEYS = {
    "id", "name", "version", "api", "kind", "author", "license", "homepage", "description", "tags",
    "base", "schemes", "palette", "glass", "geometry", "tokens", "fonts", "background", "icons", "look",
    "start", "grid", "interface", "variants", "options",
}
SCHEMES = ("dark", "light")
PALETTE_REQUIRED = ("page", "panel", "lift", "text", "muted", "accent")
PALETTE_OPTIONAL = ("on_accent", "play", "play_text", "border", "selection_ring", "success", "warning", "danger")
GLASS = {
    "tint_dark": "color",
    "tint_light": "color",
    "border_alpha": (0.0, 0.5),
    "highlight_alpha": (0.0, 0.5),
    "shadow_alpha": (0.0, 0.9),
    "art_dim_bias": (-0.2, 0.3),
    "layout_opacity": (0.25, 1.0),
}
TOKENS = {
    "play.fill", "play.fill_hover", "play.text", "play.note", "focus.card", "focus.card_dense", "focus.chip",
    "card.fill", "card.border", "row.separator", "button.fill", "button.fill_hover", "button.border",
    "button.text", "seg.track", "seg.active", "seg.text", "input.fill", "input.border", "input.border_focus",
    "nav.text", "accent.tint", "accent.tint_border", "accent.wash", "accent.wash_border", "menu.item_hover",
    "header.tool_icon", "header.search_fill", "header.search_fill_hover", "chip.fill", "solid.pill",
    "on_solid_pill", "toast.fill", "page.title", "drawer.fade", "art.button_fill", "round.fill",
    "round.fill_hover", "round.icon", "opaque.card", "toggle.off",
}
LOOK = {
    "cover_corners": {"square", "soft", "round"},
    "density": {"comfortable", "compact"},
    "cover_hover": {"none", "lift", "glow"},
    "cover_label": {"auto", "playtime", "lastPlayed", "status", "title", "none"},
    "cover_stores": bool,
    "cover_badges": bool,
}
START = {
    "view": {"focus", "grid"},
    "list": {"covers", "rows"},
}
# GridGap and DrawerMode in heronite_data::ui_state.
GRID = {
    "gap": {"tight", "normal", "loose"},
    "drawer": {"reflow", "overlay", "bar"},
}
# Heronite adds the Collection tab itself (heronite_package::ui_parts::check_tab).
TAB_ROUTES = {
    "downloads", "stats", "wine", "emulators", "recomps", "software", "epic", "gog", "amazon", "itch",
    "steam", "xbox", "battlenet", "ea", "ubisoft", "rockstar", "settings",
}

# ---- layouts --------------------------------------------------------------

LAYOUTS = ("shell", "focus", "card", "drawer")
CONTAINERS = {"row", "col", "stack", "scroll", "split", "tabs", "tab", "glass", "panel", "when"}
LEAVES = {"spacer", "divider", "widget", "image", "text"}
STYLE = {
    "flex", "gap", "padding", "px", "py", "pt", "pb", "pl", "pr", "width", "height", "min-w", "max-w",
    "min-h", "max-h", "align", "justify", "wrap", "top", "right", "bottom", "left", "inset", "bg", "border",
    "border-color", "border-top", "border-bottom", "border-left", "border-right", "radius", "opacity", "clip",
    "shadow",
}
OWN_ATTRS = {
    "tabs": {"default"},
    "tab": {"id", "label"},
    "widget": {"id", "size"},
    "image": {"source", "fit"},
    "text": {"value", "size", "weight", "color"},
    "when": {"expr"},
}
TAB_LABELS = {"@overview", "@screenshots", "@achievements", "@timeline", "@related", "@details", "@media", "@links", "@hltb", "@dlc"}
WIDGETS = {
    "shell": {
        "header.bar", "nav.menu_button", "search.box", "view.filter_button", "view.quick_toolbar",
        "view.filter_chips", "view.mode_switch", "status.pills", "window.controls", "library.panel",
        "focus.panel", "library.body", "nav.tabs", "ext.header_actions", "ext.region.header_actions",
    },
    "focus": {
        "game.hero_banner", "game.logo", "game.title", "game.meta_line", "game.cover", "game.play_button",
        "game.action_buttons", "game.status_picker", "game.rating", "game.quick_facts", "game.left_column",
        "game.left_off", "game.copies", "game.screenshots", "game.overview", "game.details", "game.hltb",
        "game.achievements", "game.timeline", "game.related", "game.media", "game.links", "game.dlc",
        "ext.region.focus_panels",
    },
    "card": {
        "card.cover", "card.title", "card.caption", "card.play_overlay", "card.store_badges",
        "card.category_badges", "card.favourite_star", "card.status_dot", "card.install_progress",
        "card.copies_badge", "card.ext_badges",
    },
    "drawer": {
        "drawer.head", "game.play_button", "game.action_buttons", "game.status_picker", "game.left_off",
        "game.copies", "game.quick_facts", "game.rating", "game.details", "game.hltb",
        "game.open_page_button", "game.overview", "game.screenshots", "game.achievements",
        "game.timeline", "game.related", "game.dlc", "ext.region.drawer_panels",
    },
}
API2_WIDGETS = {
    "focus": {"game.play_stats", "game.install_health"},
    "drawer": {"game.play_stats", "game.install_health", "game.media", "game.links"},
}
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
SEMANTIC = r"\$(page|panel|lift|accent|ink|text|muted|bright|border|play)(/(100|0?[0-9]{1,2}))?"
PAINT = re.compile(rf"^({SEMANTIC}|transparent|#[0-9a-fA-F]{{6}}([0-9a-fA-F]{{2}})?)$")
GRADIENT = re.compile(r"^gradient\(\s*-?\d+(\.\d+)?deg\s*((,\s*[^,()]+\s*){2,4})\)$")
RADIUS = re.compile(r"^(\d+(\.\d+)?|\$(card|item|tile|drawer|full)|full)$")
IMAGE_SOURCE = re.compile(r"^(game\.(hero|cover|logo)|theme:images/[A-Za-z0-9_.-]+)$")
EXPR_TOKEN = re.compile(r"\s*(&&|\|\||==|!=|>=|<=|>|<|!|\(|\)|'[^']*'|\d+(\.\d+)?|[A-Za-z_][A-Za-z0-9_.]*)")
EXPR_FLAGS = {"game.selected", "game.installed", "game.has_logo", "game.has_hero", "game.playing", "game.favourite"}
EXPR_VALUES = {"variant", "scheme", "view.mode", "window.width"}
API2_VARIABLES = {"window.height", "panel.width", "game.has_cover"}


def fail(msg):
    sys.exit(f"themes-index: {msg}")


# ---- colours --------------------------------------------------------------


def luminance(hex_color):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def check_color(where, value, alpha=False):
    pattern = HEX68 if alpha else HEX6
    if not isinstance(value, str) or not pattern.match(value):
        fail(f"{where}: {value!r} is not a {'#rrggbb or #rrggbbaa' if alpha else '#rrggbb'} colour")


def check_palette(where, palette, sparse):
    if not isinstance(palette, dict):
        fail(f"{where}: must be a table")
    for key, value in palette.items():
        if key not in PALETTE_REQUIRED and key not in PALETTE_OPTIONAL:
            fail(f"{where}: unknown colour {key!r}")
        check_color(f"{where}.{key}", value)
    if not sparse:
        missing = [k for k in PALETTE_REQUIRED if k not in palette]
        if missing:
            fail(f"{where}: missing {', '.join(missing)}")


def check_contrast(where, palette):
    """Text, muted and accent against page and panel; the on-colours against what they sit on."""
    pairs = [(fg, bg) for fg in ("text", "muted", "accent") for bg in ("page", "panel")]
    pairs += [("on_accent", "accent"), ("play_text", "play")]
    for fg, bg in pairs:
        if fg in palette and bg in palette:
            ratio = contrast(palette[fg], palette[bg])
            if ratio < MIN_CONTRAST:
                fail(f"{where}: {fg} {palette[fg]} on {bg} {palette[bg]} is {ratio:.2f}:1; it must be at least {MIN_CONTRAST}:1")


def check_tokens(where, tokens):
    if not isinstance(tokens, dict):
        fail(f"{where}: must be a table")
    for key, value in tokens.items():
        if key not in TOKENS:
            fail(f"{where}: unknown token {key!r} (quote dotted names: \"play.fill\" = ...)")
        check_color(f"{where}.{key}", value, alpha=True)


def in_range(where, value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        fail(f"{where}: {value!r} must be a number from {low} to {high}")


# ---- files ----------------------------------------------------------------


def read_limited(path, limit, what):
    data = path.read_bytes()
    if not 0 < len(data) <= limit:
        fail(f"{path.relative_to(FOLDER)}: {what} is {len(data)} bytes; it may be 1 to {limit}")
    return data


def picture_size(path, data):
    """(format, width, height, animated) of a WebP, PNG or JPEG, from its header."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if struct.unpack("<I", data[4:8])[0] + 8 != len(data):
            fail(f"{path}: the WebP's RIFF size does not match the file")
        chunk = data[12:16]
        if chunk == b"VP8 ":
            if data[23:26] != b"\x9d\x01\x2a":
                fail(f"{path}: not a valid lossy WebP")
            w, h = struct.unpack("<HH", data[26:30])
            return "webp", w & 0x3FFF, h & 0x3FFF, False
        if chunk == b"VP8L":
            if data[20] != 0x2F:
                fail(f"{path}: not a valid lossless WebP")
            bits = int.from_bytes(data[21:25], "little")
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1, False
        if chunk == b"VP8X":
            flags = data[20]
            w = int.from_bytes(data[24:27], "little") + 1
            h = int.from_bytes(data[27:30], "little") + 1
            return "webp", w, h, bool(flags & 0x02) or b"ANIM" in data or b"ANMF" in data
        fail(f"{path}: unknown WebP chunk {chunk!r}")
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return "png", w, h, b"acTL" in data[: data.find(b"IDAT")]
    if data[:3] == b"\xff\xd8\xff":
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return "jpeg", w, h, False
            i += 2 + struct.unpack(">H", data[i + 2 : i + 4])[0]
        fail(f"{path}: no size in the JPEG")
    fail(f"{path}: not a WebP, PNG or JPEG picture")


def check_preview(folder, name, required):
    path = folder / name
    if not path.is_file():
        if required:
            fail(f"{folder.name}: {name} is missing")
        return None
    data = read_limited(path, MAX_PREVIEW, name)
    fmt, w, h, animated = picture_size(path.relative_to(FOLDER), data)
    if fmt != "webp" or animated:
        fail(f"{folder.name}/{name}: must be a static WebP")
    if (w, h) != PREVIEW_SIZE:
        fail(f"{folder.name}/{name}: is {w}x{h}; it must be {PREVIEW_SIZE[0]}x{PREVIEW_SIZE[1]}")
    return data


def check_image(folder, rel):
    path = folder / rel
    if not rel.startswith("images/") or ".." in rel or not path.is_file():
        fail(f"{folder.name}: {rel!r} is not a file under images/")
    data = read_limited(path, MAX_IMAGE, rel)
    fmt, w, h, animated = picture_size(path.relative_to(FOLDER), data)
    if animated:
        fail(f"{folder.name}/{rel}: animated pictures are not allowed")
    if w > MAX_IMAGE_SIDE[0] or h > MAX_IMAGE_SIDE[1] or w == 0 or h == 0:
        fail(f"{folder.name}/{rel}: is {w}x{h}; it may be at most {MAX_IMAGE_SIDE[0]}x{MAX_IMAGE_SIDE[1]}")


def check_icon(folder, rel):
    path = folder / rel
    if not rel.startswith("icons/") or not rel.endswith(".svg") or ".." in rel or not path.is_file():
        fail(f"{folder.name}: {rel!r} is not an .svg file under icons/")
    data = read_limited(path, MAX_ICON, rel)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        fail(f"{folder.name}/{rel}: {e}")
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        fail(f"{folder.name}/{rel}: the root element must be <svg>")
    if root.get("viewBox", "").split() != ["0", "0", "24", "24"]:
        fail(f"{folder.name}/{rel}: needs viewBox=\"0 0 24 24\"")
    fills = set()
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("image", "text", "foreignObject", "script", "style", "use", "a"):
            fail(f"{folder.name}/{rel}: <{tag}> is not allowed in an icon")
        for attr, value in el.attrib.items():
            name = attr.rsplit("}", 1)[-1]
            if name == "href" or name.startswith("on"):
                fail(f"{folder.name}/{rel}: the {name} attribute is not allowed in an icon")
            if name in ("fill", "stroke") and value != "none":
                fills.add(value.lower())
    if not fills or not fills <= {"currentcolor", "#ffffff", "#fff"}:
        fail(f"{folder.name}/{rel}: paint with fill=\"currentColor\" (or #ffffff) only, not {sorted(fills)}")


def check_fonts(folder, fonts):
    """Check the declared files and their limits. Heronite reads the faces and family names."""
    if not isinstance(fonts, dict) or set(fonts) - {"ui", "display", "mono"}:
        fail(f"{folder.name}: [fonts] accepts ui, display and mono")
    files = {p.relative_to(folder).as_posix() for p in (folder / "fonts").glob("*") if not p.name.startswith(".")}
    if len(files) > MAX_FONT_FILES:
        fail(f"{folder.name}: {MAX_FONT_FILES} font files at most")
    for rel in sorted(files):
        path = folder / rel
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(ttf|otf)", path.name) or len(path.name) > 96 or not path.is_file():
            fail(f"{folder.name}: {rel!r} must be a .ttf or .otf file under fonts/")
        read_limited(path, MAX_FONT, rel)
    for role, spec in fonts.items():
        where = f"{folder.name}: fonts.{role}"
        if not isinstance(spec, dict) or set(spec) - {"family", "file", "files"}:
            fail(f"{where}: needs a family and file or files")
        family = spec.get("family")
        if not isinstance(family, str) or not 1 <= len(family.strip()) <= 64:
            fail(f"{where}.family: needs a name of up to 64 characters")
        paths = spec.get("files", [])
        if not isinstance(paths, list):
            fail(f"{where}.files: must be a list")
        if "file" in spec:
            paths = [spec["file"], *paths]
        if not paths or any(not isinstance(p, str) or p not in files for p in paths):
            fail(f"{where}: name one or more font files in the package")


# ---- layouts --------------------------------------------------------------


def check_expr(where, expr, options, api):
    if not expr.strip() or len(expr.encode()) > 512:
        fail(f"{where}: an expression must be 1 to 512 bytes")
    pos, tokens = 0, []
    while pos < len(expr):
        m = EXPR_TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            if expr[pos:].strip() == "":
                break
            fail(f"{where}: can't read the expression {expr!r} at {expr[pos:]!r}")
        tokens.append(m.group(1))
        pos = m.end()
    for tok in tokens:
        if tok[0].isalpha() or tok[0] == "_":
            if tok.startswith("option."):
                if tok[len("option.") :] not in options:
                    fail(f"{where}: {tok} names no option of the theme")
            elif tok in API2_VARIABLES:
                if api < 2:
                    fail(f"{where}: {tok} requires api = 2")
            elif tok not in EXPR_FLAGS and tok not in EXPR_VALUES and tok not in ("true", "false", "null"):
                fail(f"{where}: unknown variable {tok!r} in {expr!r}")


def check_style(where, attr, value):
    if attr in ("bg",):
        if not (PAINT.match(value) or (GRADIENT.match(value) and all(PAINT.match(s.strip()) for s in value[value.index(",") + 1 : -1].split(",")))):
            fail(f"{where}: bg={value!r} is not a colour or gradient")
    elif attr == "border-color":
        if not PAINT.match(value):
            fail(f"{where}: border-color={value!r} is not a colour")
    elif attr == "radius":
        if not RADIUS.match(value):
            fail(f"{where}: radius={value!r}")
    elif attr == "align":
        if value not in ("start", "center", "end", "stretch"):
            fail(f"{where}: align={value!r}")
    elif attr == "justify":
        if value not in ("start", "center", "end", "between"):
            fail(f"{where}: justify={value!r}")
    elif attr in ("wrap", "clip"):
        if value not in ("true", "false"):
            fail(f"{where}: {attr}={value!r} must be true or false")
    elif attr == "shadow":
        if value not in ("none", "sm", "md", "lg"):
            fail(f"{where}: shadow={value!r}")
    elif attr == "opacity":
        if not NUMBER.match(value) or not 0 <= float(value) <= 1:
            fail(f"{where}: opacity={value!r} must be from 0 to 1")
    elif attr in ("width", "height", "min-w", "max-w", "min-h", "max-h") and value in ("full", "100%"):
        return
    elif not NUMBER.match(value):
        fail(f"{where}: {attr}={value!r} must be a number")


def check_layout(folder, path, kind, options, api):
    rel = f"{folder.name}/{path.relative_to(folder)}"
    data = read_limited(path, MAX_TEXT, path.name)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        fail(f"{rel}: {e}")
    if root.tag not in {"row", "col", "stack", "scroll", "split", "glass", "panel"}:
        fail(f"{rel}: a layout starts with a row, col, stack, scroll, split, glass or panel")
    if sum(1 for _ in root.iter()) > MAX_LAYOUT_NODES:
        fail(f"{rel}: {MAX_LAYOUT_NODES} elements at most")
    used = []

    def walk(el, parent, depth):
        tag = el.tag
        where = f"{rel}: <{tag}>"
        if depth > MAX_LAYOUT_DEPTH:
            fail(f"{where}: layouts may nest at most {MAX_LAYOUT_DEPTH} deep")
        if tag not in CONTAINERS and tag not in LEAVES:
            fail(f"{where} is not a layout tag")
        if tag in LEAVES and len(el):
            fail(f"{where} can't have children")
        if (el.text or "").strip() or any((child.tail or "").strip() for child in el):
            fail(f"{where} can't hold text (use <text value=...>)")
        if tag == "split" and (len(el) != 2 or any(child.tag in ("when", "tab") for child in el)):
            fail(f"{where} needs exactly two panes")
        if tag == "tab" and parent != "tabs":
            fail(f"{where} must be inside <tabs>")
        for attr, value in el.attrib.items():
            if attr in OWN_ATTRS.get(tag, ()):
                continue
            if attr not in STYLE:
                fail(f"{where}: unknown attribute {attr!r}")
            check_style(where, attr, value)
        if tag == "widget":
            wid = el.get("id")
            if "size" in el.attrib:
                if wid != "game.title" or api < 2:
                    fail(f"{where}: widget size requires game.title and api = 2")
                value = el.get("size")
                if not NUMBER.fullmatch(value) or not 16 <= float(value) <= 72:
                    fail(f"{where}: title size must be between 16 and 72")
            if wid in API2_WIDGETS.get(kind, ()):
                if api < 2:
                    fail(f"{where}: {wid} requires api = 2")
            elif wid not in WIDGETS[kind]:
                fail(f"{where}: {wid!r} is not a {kind} widget")
            used.append(wid)
        elif tag == "image":
            if not IMAGE_SOURCE.match(el.get("source", "")):
                fail(f"{where}: source={el.get('source')!r}")
            src = el.get("source")
            if src.startswith("theme:"):
                check_image(folder, src[len("theme:") :])
            if el.get("fit", "cover") not in ("cover", "contain"):
                fail(f"{where}: fit={el.get('fit')!r}")
        elif tag == "text":
            if "value" not in el.attrib:
                fail(f"{where}: needs a value")
            if "size" in el.attrib and not NUMBER.match(el.get("size")):
                fail(f"{where}: size={el.get('size')!r}")
            if el.get("weight", "normal") not in ("bold", "normal"):
                fail(f"{where}: weight={el.get('weight')!r}")
            if "color" in el.attrib and not PAINT.match(el.get("color")):
                fail(f"{where}: color={el.get('color')!r}")
        elif tag == "when":
            if not el.get("expr"):
                fail(f"{where}: needs an expr")
            check_expr(where, el.get("expr"), options, api)
        elif tag == "tabs":
            ids = [t.get("id") for t in el if t.tag == "tab"]
            if not 1 <= len(ids) <= 12 or any(t.tag != "tab" for t in el):
                fail(f"{where}: holds 1 to 12 <tab> elements only")
            if len(set(ids)) != len(ids):
                fail(f"{where}: two tabs share an id")
            if el.get("default", ids[0]) not in ids:
                fail(f"{where}: default={el.get('default')!r} names no tab")
        elif tag == "tab":
            if not el.get("id") or not ID.match(el.get("id").replace("_", "-")):
                fail(f"{where}: needs an id")
            label = el.get("label", "")
            if not label or (label.startswith("@") and label not in TAB_LABELS) or len(label) > 40:
                fail(f"{where}: label={label!r}")
        for child in el:
            walk(child, tag, depth + 1)

    walk(root, None, 1)
    if kind == "shell":
        has = set(used)
        if not ("header.bar" in has or {"nav.menu_button", "search.box"} <= has):
            fail(f"{rel}: needs header.bar, or both nav.menu_button and search.box")
        if not ("library.body" in has or {"library.panel", "focus.panel"} <= has):
            fail(f"{rel}: needs library.body, or both library.panel and focus.panel")
    return sorted(set(used))


# ---- theme.toml -----------------------------------------------------------


def check_manifest(folder):
    raw = read_limited(folder / "theme.toml", MAX_TEXT, "theme.toml")
    try:
        m = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        fail(f"{folder.name}/theme.toml: {e}")
    unknown = set(m) - TOP_KEYS
    if unknown:
        fail(f"{folder.name}: unknown keys {sorted(unknown)}")
    tid = m.get("id", "")
    if not isinstance(tid, str) or not ID.match(tid) or not 2 <= len(tid) <= 40:
        fail(f"{folder.name}: id {tid!r} is not valid")
    if tid != folder.name:
        fail(f"{folder.name}: its id is {tid!r}; name the folder after it")
    for key, limit in (("name", 40), ("author", 80), ("description", 300)):
        value = m.get(key)
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
            fail(f"{tid}: {key} must be 1 to {limit} characters")
    if not SEMVER.match(str(m.get("version", ""))):
        fail(f"{tid}: version {m.get('version')!r} is not semver")
    api = m.get("api")
    if type(api) is not int or api not in APIS:
        fail(f"{tid}: api must be one of {APIS}")
    if m.get("kind") != "desktop":
        fail(f"{tid}: kind must be \"desktop\"")
    if not isinstance(m.get("license"), str) or not m["license"]:
        fail(f"{tid}: license is required")
    homepage = m.get("homepage")
    if homepage is not None and (not isinstance(homepage, str) or not homepage.startswith("https://")):
        fail(f"{tid}: a list names https addresses only (homepage {homepage!r})")
    tags = m.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 6 or not all(isinstance(t, str) and ID.match(t) and len(t) <= 24 for t in tags):
        fail(f"{tid}: tags must be up to 6 short [a-z0-9-] words")

    schemes = m.get("schemes", [m.get("base", "dark")])
    if not isinstance(schemes, list) or not schemes or len(set(schemes)) != len(schemes) or not set(schemes) <= set(SCHEMES):
        fail(f"{tid}: schemes must list \"dark\" and/or \"light\"")
    base = m.get("base", "dark")
    if base not in schemes:
        fail(f"{tid}: base {base!r} must be one of its schemes")
    palette = m.get("palette", {})
    if set(palette) - set(schemes):
        fail(f"{tid}: palette has schemes it doesn't list: {sorted(set(palette) - set(schemes))}")
    for scheme in schemes:
        if scheme not in palette:
            fail(f"{tid}: [palette.{scheme}] is missing")
        check_palette(f"{tid}: palette.{scheme}", palette[scheme], sparse=False)
        check_contrast(f"{tid}: palette.{scheme}", palette[scheme])

    glass = m.get("glass", {})
    if not isinstance(glass, dict):
        fail(f"{tid}: glass must be a table")
    if "layout_opacity" in glass and api < 2:
        fail(f"{tid}: glass.layout_opacity requires api = 2")
    for key, value in glass.items():
        rule = GLASS.get(key)
        if rule is None:
            fail(f"{tid}: unknown glass.{key}")
        if rule == "color":
            check_color(f"{tid}: glass.{key}", value)
        else:
            in_range(f"{tid}: glass.{key}", value, *rule)
    geometry = m.get("geometry", {})
    if not isinstance(geometry, dict):
        fail(f"{tid}: geometry must be a table")
    unknown = set(geometry) - {"radius_scale", "control_radius"}
    if unknown:
        fail(f"{tid}: unknown geometry keys {sorted(unknown)}")
    if "radius_scale" in geometry:
        in_range(f"{tid}: geometry.radius_scale", geometry["radius_scale"], 0.0, 1.5)
    if "control_radius" in geometry:
        if api < 2:
            fail(f"{tid}: geometry.control_radius requires api = 2")
        in_range(f"{tid}: geometry.control_radius", geometry["control_radius"], 0, 24)
    check_tokens(f"{tid}: tokens", m.get("tokens", {}))
    check_fonts(folder, m.get("fonts", {}))

    interface = m.get("interface", {})
    if not isinstance(interface, dict) or set(interface) - {"tabs"}:
        fail(f"{tid}: [interface] accepts tabs only")
    tabs = interface.get("tabs", [])
    if not isinstance(tabs, list):
        fail(f"{tid}: interface.tabs must be a list of pages")
    for route in tabs:
        if not isinstance(route, str) or route not in TAB_ROUTES:
            fail(f"{tid}: interface.tabs: {route!r} must be one of {sorted(TAB_ROUTES)}")

    background = m.get("background", {})
    for key, value in background.items():
        if key in ("image", "home"):
            check_image(folder, value)
        elif key == "vignette":
            in_range(f"{tid}: background.vignette", value, 0.0, 1.0)
        elif key == "gradient_angle":
            in_range(f"{tid}: background.gradient_angle", value, 0.0, 360.0)
        elif key == "gradient_stops":
            if not isinstance(value, list) or not 2 <= len(value) <= 4:
                fail(f"{tid}: background.gradient_stops must list 2 to 4 colours")
            for c in value:
                check_color(f"{tid}: background.gradient_stops", c, alpha=True)
        else:
            fail(f"{tid}: unknown background.{key}")

    icons = m.get("icons", {})
    for name, rel in icons.items():
        if not re.match(r"^[a-z][a-z0-9_]*$", name):
            fail(f"{tid}: icon name {name!r} must be snake_case")
        check_icon(folder, rel)

    look = m.get("look", {})
    for key, value in look.items():
        rule = LOOK.get(key)
        if rule is None:
            fail(f"{tid}: unknown look.{key}")
        if rule is bool:
            if not isinstance(value, bool):
                fail(f"{tid}: look.{key} must be true or false")
        elif value not in rule:
            fail(f"{tid}: look.{key} = {value!r}; one of {sorted(rule)}")

    for key, value in m.get("start", {}).items():
        rule = START.get(key)
        if rule is None:
            fail(f"{tid}: unknown start.{key}")
        if value not in rule:
            fail(f"{tid}: start.{key} = {value!r}; one of {sorted(rule)}")

    grid = m.get("grid", {})
    if not isinstance(grid, dict):
        fail(f"{tid}: grid must be a table")
    for key, value in grid.items():
        if key == "columns":
            if type(value) is not int or not 2 <= value <= 16:
                fail(f"{tid}: grid.columns must be a whole number from 2 to 16")
        elif key == "expanded_width":
            if api < 2:
                fail(f"{tid}: grid.expanded_width requires api = 2")
            if type(value) is not int or not 480 <= value <= 1600:
                fail(f"{tid}: grid.expanded_width must be a whole number from 480 to 1600")
        elif key not in GRID:
            fail(f"{tid}: unknown grid.{key}")
        elif not isinstance(value, str) or value not in GRID[key]:
            fail(f"{tid}: grid.{key} = {value!r}; one of {sorted(GRID[key])}")

    variants = m.get("variants", [])
    if len(variants) > 16:
        fail(f"{tid}: 16 variants at most")
    seen = set()
    for v in variants:
        vid = v.get("id", "")
        if not ID.match(vid) or vid in seen or not isinstance(v.get("name"), str) or not 0 < len(v["name"]) <= 40:
            fail(f"{tid}: variant {vid!r} needs a unique id and a name of up to 40 characters")
        seen.add(vid)
        if set(v) - {"id", "name", "palette", "tokens"}:
            fail(f"{tid}: variant {vid}: unknown keys {sorted(set(v) - {'id', 'name', 'palette', 'tokens'})}")
        for scheme, sparse in v.get("palette", {}).items():
            if scheme not in schemes:
                fail(f"{tid}: variant {vid}: the theme has no {scheme} scheme")
            check_palette(f"{tid}: variant {vid}.palette.{scheme}", sparse, sparse=True)
        for scheme in schemes:
            merged = {**palette[scheme], **v.get("palette", {}).get(scheme, {})}
            check_contrast(f"{tid}: variant {vid} ({scheme})", merged)
        check_tokens(f"{tid}: variant {vid}.tokens", v.get("tokens", {}))

    def check_patch(where, patch, extra=()):
        """What a switch's state or a choice changes: colours (checked for
        contrast over the theme's own) and tokens, as a variant does."""
        if set(patch) - {"palette", "tokens", *extra}:
            fail(f"{where}: only palette and tokens may change")
        for scheme, sparse in patch.get("palette", {}).items():
            if scheme not in schemes:
                fail(f"{where}: the theme has no {scheme} scheme")
            check_palette(f"{where}.palette.{scheme}", sparse, sparse=True)
        for scheme in schemes:
            merged = {**palette[scheme], **patch.get("palette", {}).get(scheme, {})}
            check_contrast(f"{where} ({scheme})", merged)
        check_tokens(f"{where}.tokens", patch.get("tokens", {}))

    if len(m.get("options", [])) > 16:
        fail(f"{tid}: 16 options at most")
    options = {}
    for o in m.get("options", []):
        oid = o.get("id", "")
        if not OPTION_ID.match(oid) or oid in options:
            fail(f"{tid}: option {oid!r} needs a unique snake_case id")
        if not isinstance(o.get("label"), str) or not 0 < len(o["label"]) <= 60:
            fail(f"{tid}: option {oid}: needs a label of up to 60 characters")
        kind = o.get("type")
        if kind == "switch":
            if not isinstance(o.get("default"), bool):
                fail(f"{tid}: option {oid}: a switch needs a true/false default")
            if set(o) - {"id", "label", "type", "default", "on", "off"}:
                fail(f"{tid}: option {oid}: unknown keys")
            for state in ("on", "off"):
                if state in o:
                    check_patch(f"{tid}: option {oid}.{state}", o[state])
        elif kind == "select":
            if set(o) - {"id", "label", "type", "default", "choices"}:
                fail(f"{tid}: option {oid}: unknown keys")
            choices = o.get("choices")
            if not isinstance(choices, list) or not 2 <= len(choices) <= 12:
                fail(f"{tid}: option {oid}: choices must list 2 to 12 choices")
            ids = []
            for c in choices:
                cid = c.get("id", "")
                if not OPTION_ID.match(cid) or cid in ids:
                    fail(f"{tid}: option {oid}: choice {cid!r} needs a unique snake_case id")
                if not isinstance(c.get("label"), str) or not 0 < len(c["label"]) <= 60:
                    fail(f"{tid}: option {oid}: choice {cid} needs a label of up to 60 characters")
                ids.append(cid)
                check_patch(f"{tid}: option {oid} choice {cid}", c, extra=("id", "label"))
            if o.get("default") not in ids:
                fail(f"{tid}: option {oid}: default must be one of its choices")
        else:
            fail(f"{tid}: option {oid}: type must be \"switch\" or \"select\"")
        options[oid] = o
    return m, schemes, variants, options


def option_entry(o):
    """An option as the list names it (a select with its choices)."""
    out = {"id": o["id"], "label": o["label"], "type": o["type"], "default": o["default"]}
    if o["type"] == "select":
        out["choices"] = [{"id": c["id"], "label": c["label"]} for c in o["choices"]]
    return out


def entry(folder, base, package_base, pack_dir):
    m, schemes, variants, options = check_manifest(folder)
    tid = m["id"]
    if not (folder / "LICENSE").is_file():
        fail(f"{tid}: LICENSE is missing")
    read_limited(folder / "LICENSE", MAX_TEXT, "LICENSE")
    if (folder / "README.md").exists():
        read_limited(folder / "README.md", MAX_TEXT, "README.md")

    layouts = {}
    layout_dir = folder / "layouts"
    if layout_dir.exists():
        for path in sorted(layout_dir.iterdir()):
            if path.suffix != ".xml" or path.stem not in LAYOUTS:
                fail(f"{tid}: layouts/{path.name} is not one of {', '.join(f'{k}.xml' for k in LAYOUTS)}")
            layouts[path.stem] = check_layout(folder, path, path.stem, options, m["api"])
    for path in sorted((folder / "images").glob("*")) if (folder / "images").exists() else []:
        check_image(folder, f"images/{path.name}")
    for path in sorted((folder / "icons").glob("*")) if (folder / "icons").exists() else []:
        check_icon(folder, f"icons/{path.name}")

    preview = check_preview(folder, "preview.webp", required=True)
    preview_light = check_preview(folder, "preview-light.webp", required=False)
    if preview_light is not None and "light" not in schemes:
        fail(f"{tid}: preview-light.webp for a theme without a light scheme")

    package = pack(folder)
    name = f"{tid}-{m['version']}{SUFFIX}"
    if pack_dir is not None:
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / name).write_bytes(package)

    def ref(url, data):
        return {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}

    out = {
        "id": tid,
        "name": m["name"],
        "version": m["version"],
        "api": m["api"],
        "kind": m["kind"],
        "author": m["author"],
        "license": m["license"],
    }
    if "homepage" in m:
        out["homepage"] = m["homepage"]
    out.update(
        {
            "description": m["description"].strip(),
            "tags": m.get("tags", []),
            "base": m.get("base", "dark"),
            "schemes": schemes,
            "variants": [{"id": v["id"], "name": v["name"]} for v in variants],
            "options": [option_entry(o) for o in options.values()],
            "layouts": sorted(layouts),
            "preview": ref(f"{base}{folder.name}/preview.webp", preview),
        }
    )
    if preview_light is not None:
        out["previewLight"] = ref(f"{base}{folder.name}/preview-light.webp", preview_light)
    out["package"] = ref(f"{package_base}{name}", package)
    return out


def pack(folder):
    """The theme folder as a zip that is byte-for-byte the same every time:
    sorted paths, a fixed date and mode, no hidden files."""
    buf = io.BytesIO()
    files = sorted(
        p for p in folder.rglob("*")
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(folder).parts)
    )
    with zipfile.ZipFile(buf, "w") as z:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            data = path.read_bytes()
            # Pictures are compressed already; deflate only the text.
            info.compress_type = zipfile.ZIP_STORED if path.suffix in (".webp", ".png", ".jpg", ".jpeg") else zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=9)
    return buf.getvalue()


def build(base, package_base, pack_dir):
    for b in (base, package_base):
        if not b.startswith("https://"):
            fail("the addresses must be https")
    base = base if base.endswith("/") else base + "/"
    package_base = package_base if package_base.endswith("/") else package_base + "/"
    folders = sorted(p for p in FOLDER.iterdir() if p.is_dir() and (p / "theme.toml").is_file())
    if not folders:
        fail(f"no themes under {FOLDER}")
    return {"index": INDEX, "type": TYPE, "name": "Heronite", "themes": [entry(f, base, package_base, pack_dir) for f in folders]}


def text(index):
    return json.dumps(index, indent=2, ensure_ascii=False) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default=BASE, help="where the folders are served (default: the repository's main branch)")
    parser.add_argument("--package-base", help="where the .heronite-theme packages are served (default: <base>packages/)")
    parser.add_argument("--pack-dir", type=Path, help="also write each theme's .heronite-theme package here")
    parser.add_argument("--out", type=Path, default=FOLDER / "index.json")
    parser.add_argument("--check", action="store_true", help="only say whether the file is up to date")
    args = parser.parse_args()
    base = args.base if args.base.endswith("/") else args.base + "/"
    new = text(build(base, args.package_base or base + "packages/", args.pack_dir))
    if args.check:
        old = args.out.read_text(encoding="utf-8") if args.out.exists() else ""
        if old != new:
            fail(f"{args.out} is out of date: run python3 scripts/themes-index.py")
        print(f"{args.out} is up to date")
        return
    args.out.write_text(new, encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
