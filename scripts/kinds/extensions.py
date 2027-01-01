#!/usr/bin/env python3
"""The checks of an extension, and its entry in a list ("type":
"extensions"): its package (one .heronite-ext zip) is read as Heronite reads
it (heronite_ext::package), and its extension.toml gives the fields the
gallery shows before anything is downloaded: name, version, description,
hosts, the digest of its [permissions] and a summary of what it can access
with its risk (heronite_ext::devtools::index_entry). The format is
described in Heronite's crates/ext/src/index.rs.

Heronite checks the whole manifest again when it installs the package (and
`heronite-rs ext check <folder>` shows an author what it will say); this
file checks what the list itself says, so a list never promises less than
the package asks for. Keep summary() and risk_level() as
heronite_ext::permissions has them. No third-party packages.
"""

import hashlib
import io
import json
import re
import sys
import tomllib
import zipfile

SUFFIX = ".heronite-ext"
MANIFEST = "extension.toml"
API = 1
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")

KB = 1024
MB = 1024 * KB
MAX_ARCHIVE = 48 * MB
MAX_MANIFEST = 64 * KB
MAX_TEXT = 64 * KB
MAX_ICON = 256 * KB
MAX_SCRIPTS = 4 * MB
MAX_ASSET = 24 * MB
MAX_ASSETS = 40 * MB
MAX_FILES = 256
MAX_PATH = 255
DEFAULT_MEMORY = 32 * MB
LICENSES = ("LICENSE", "LICENSE.md", "LICENSE.txt")
ICONS = ("icon.png", "icon.svg")
ASSET = re.compile(r"\.(png|jpe?g|webp|gif|svg|avif|ogg|opus|mp3|wav|flac|m4a|mp4|webm|mkv|ttf|otf|woff2|json|txt|csv|xml|md)$", re.I)
OS = ("linux", "windows")

LOW, MEDIUM, HIGH = 0, 1, 2
LEVEL = {LOW: "low", MEDIUM: "medium", HIGH: "high"}


def fail(msg):
    sys.exit(f"extensions: {msg}")


# ---- the package ----------------------------------------------------------


def check_path(path):
    return (
        0 < len(path) <= MAX_PATH
        and not any(c in "\\:" or ord(c) < 32 or ord(c) == 127 for c in path)
        and all(p not in ("", ".", "..") for p in path.split("/"))
    )


def cap(path):
    """The largest a package's file at `path` may be; None: not allowed."""
    if not check_path(path):
        return None
    if path.startswith("assets/"):
        return MAX_ASSET if len(path) > len("assets/") and ASSET.search(path) else None
    if path == MANIFEST:
        return MAX_MANIFEST
    if path == "README.md" or path in LICENSES:
        return MAX_TEXT
    if path in ICONS:
        return MAX_ICON
    if path.endswith((".js", ".mjs")):
        return MAX_SCRIPTS
    return None


def unzip(package):
    """The files of a package (path → bytes), refused as Heronite refuses
    them: only what an extension may hold, nothing outside it, within size."""
    if len(package) > MAX_ARCHIVE:
        fail(f"the package is larger than {MAX_ARCHIVE} bytes")
    try:
        z = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile as e:
        fail(f"the package is not a zip ({e})")
    infos = [i for i in z.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES:
        fail(f"the package has more than {MAX_FILES} files")
    files, scripts, assets = {}, 0, 0
    for info in infos:
        name = info.filename
        if (info.external_attr >> 16) & 0o170000 == 0o120000 or info.flag_bits & 0x1:
            fail(f"the package holds a link or an encrypted file: {name}")
        limit = cap(name)
        if limit is None:
            fail(f"the package holds a file an extension may not have: {name!r} (no programs, no native code)")
        if name in files:
            fail(f"the package holds {name} twice")
        with z.open(info) as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            fail(f"{name} is larger than {limit} bytes")
        if name.endswith((".js", ".mjs")) and not name.startswith("assets/"):
            scripts += len(data)
        if name.startswith("assets/"):
            assets += len(data)
        files[name] = data
    if scripts > MAX_SCRIPTS:
        fail(f"its modules are {scripts} bytes together; at most {MAX_SCRIPTS}")
    if assets > MAX_ASSETS:
        fail(f"its assets are {assets} bytes together; at most {MAX_ASSETS}")
    if MANIFEST not in files:
        fail(f"the package has no {MANIFEST} at its top")
    if all(i in files for i in ICONS):
        fail("the package has both icon.png and icon.svg")
    if "icon.png" in files and not files["icon.png"].startswith(b"\x89PNG\r\n\x1a\n"):
        fail("icon.png is not a PNG picture")
    return files


# ---- the manifest ---------------------------------------------------------


def manifest_of(files):
    try:
        m = tomllib.loads(files[MANIFEST].decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        fail(f"{MANIFEST} is not TOML ({e})")
    for key in ("id", "name", "version", "author"):
        if not isinstance(m.get(key), str) or not m[key].strip():
            fail(f"{MANIFEST}: {key} is missing")
    if not ID.match(m["id"]) or not 2 <= len(m["id"]) <= 40:
        fail(f"{MANIFEST}: id {m['id']!r} is not 2 to 40 lowercase letters, digits and single dashes")
    if not VERSION.match(m["version"]):
        fail(f"{MANIFEST}: version {m['version']!r} is not a version such as 1.2.0")
    if m.get("api") != API:
        fail(f"{MANIFEST}: api must be {API}")
    main = m.get("main", "main.js")
    if main not in files:
        fail(f"{MANIFEST}: main names {main!r}, which the package does not hold")
    for key in ("homepage",):
        if key in m and not str(m[key]).startswith("https://"):
            fail(f"{MANIFEST}: a list names https addresses only ({key} {m[key]!r})")
    platforms = m.get("platforms", {})
    if not isinstance(platforms, dict) or set(platforms) - {"os"}:
        fail(f"{MANIFEST}: [platforms] has os = [...] only")
    for os_name in platforms.get("os", []):
        if os_name not in OS:
            fail(f"{MANIFEST}: [platforms] os names {os_name!r}; it may name {', '.join(OS)}")
    return m


def systems(m):
    """`[platforms] os`, in Heronite's order, once each (empty: every system)."""
    return sorted(set(m.get("platforms", {}).get("os", [])), key=OS.index)


def host_rule(text):
    """`(host, subdomains, http)` of a [permissions.network] host, as
    heronite_package::net::HostRule reads it."""
    raw = text.strip()
    http, rest = False, raw
    if "://" in raw:
        scheme, rest = raw.split("://", 1)
        if scheme not in ("http", "https"):
            fail(f"host {raw!r}: only http and https hosts")
        http = scheme == "http"
    subdomains = rest.startswith("*.")
    host = (rest[2:] if subdomains else rest).lower()
    labels_ok = "." in host and all(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", label) for label in host.split("."))
    if not labels_ok or re.fullmatch(r"[\d.]+", host):
        fail(f"host {raw!r} is not a host name such as api.example.org")
    return host, subdomains, http


def host_text(rule):
    host, subdomains, http = rule
    return f"{'http://' if http else ''}{'*.' if subdomains else ''}{host}"


def duration_text(text):
    seconds = 0
    for n, unit in re.findall(r"(\d+)([a-z]+)", text.strip()):
        seconds += int(n) * {"s": 1, "m": 60, "min": 60, "h": 3600, "d": 86400}.get(unit, 0)
    plural = lambda n, one, many: f"1 {one}" if n == 1 else f"{n} {many}"  # noqa: E731
    if seconds and seconds % 86400 == 0:
        return plural(seconds // 86400, "day", "days")
    if seconds and seconds % 3600 == 0:
        return plural(seconds // 3600, "hour", "hours")
    return plural(seconds // 60, "minute", "minutes")


def short_duration_text(text):
    """Seconds when not whole minutes (`30 seconds`), else as duration_text."""
    seconds = 0
    for n, unit in re.findall(r"(\d+)([a-z]+)", text.strip()):
        seconds += int(n) * {"s": 1, "m": 60, "min": 60, "h": 3600, "d": 86400}.get(unit, 0)
    if seconds % 60:
        return "1 second" if seconds == 1 else f"{seconds} seconds"
    return duration_text(text)


# Heronite's parts an extension can hide and pages it can replace, in their
# order and words (heronite_package::ui_parts).
UI_PARTS = {
    "action.play": "Play", "action.install": "Install", "action.uninstall": "Uninstall",
    "nav.downloads": "the Downloads page", "nav.stats": "the Statistics page", "nav.wine": "the Wine Manager page",
    "nav.emulators": "the Emulators page", "nav.recomps": "the Recomps page", "nav.stores": "the store pages",
    "nav.software": "the Software page",
    "view.filter_button": "the filter button", "view.quick_toolbar": "the quick toolbar",
    "view.filter_chips": "the filter chips", "view.mode_switch": "the view switch", "status.pills": "the status pills",
    "game.status_picker": "a game's status picker", "game.action_buttons": "a game's favourite and settings buttons",
    "game.rating": "a game's rating", "game.quick_facts": "a game's quick facts", "game.left_off": "where you left off",
    "game.copies": "a game's copies", "game.overview": "a game's overview", "game.screenshots": "a game's screenshots",
    "game.media": "a game's store media", "game.details": "a game's details",
    "game.dlc": "a game's DLC", "game.hltb": "How Long To Beat",
    "game.achievements": "a game's achievements", "game.timeline": "a game's timeline", "game.related": "related games",
    "game.links": "a game's links", "card.title": "titles under covers", "card.caption": "captions under covers",
    "card.store_badges": "store badges on covers", "card.category_badges": "category badges on covers",
    "card.favourite_star": "the favourite star on covers", "card.status_dot": "the status dot on covers",
    "card.copies_badge": "the copies badge on covers",
}
ROUTES = {
    "collection": "Collection", "downloads": "Downloads", "stats": "Statistics", "wine": "Wine Manager",
    "emulators": "Emulators", "recomps": "Recomps", "software": "Software",
    "epic": "Epic Games", "gog": "GOG", "amazon": "Amazon Games", "itch": "itch.io",
    "steam": "Steam", "xbox": "Xbox", "battlenet": "Battle.net", "ea": "EA app", "ubisoft": "Ubisoft Connect",
    "rockstar": "Rockstar Games", "settings": "Settings",
}


# Replacing a library workflow or a game's information panel is an
# explicit permission, even though the declaration lives in contributes.
WORKFLOWS = {
    "library.add": "Add game",
    "library.scanFolder": "Add from folder",
    "library.categories": "Categories",
    "library.statuses": "Status",
    "library.fields": "Library fields",
}
PANELS = {"game.overview", "game.details", "game.related", "game.hltb"}
PANEL_TARGETS = {"focus": "Focus", "drawer": "the game drawer"}


def replacements(contributes, hidden):
    """The permission lines in manifest order, one per workflow or panel and view."""
    actions, placements = set(), set()
    for kind in ("commands", "widgets"):
        rows = contributes.get(kind, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            fail(f"contributes.{kind} must be a list of tables")
    for command in contributes.get("commands", []):
        if "replaces" not in command:
            continue
        action = command["replaces"]
        if not isinstance(action, str) or action not in WORKFLOWS or action in actions:
            fail(f"contributes.commands.replaces: unknown or repeated workflow {action!r}")
        actions.add(action)
        yield LOW, f"Replaces the {WORKFLOWS[action]} action"
    for widget in contributes.get("widgets", []):
        if "replaces" not in widget:
            continue
        panel = widget["replaces"]
        if not isinstance(panel, str) or panel not in PANELS or panel in hidden:
            fail(f"contributes.widgets.replaces: unknown or hidden panel {panel!r}")
        surface = widget.get("surface")
        if not isinstance(surface, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", surface) or "default_anchor" in widget:
            fail("contributes.widgets.replaces needs a live surface without default_anchor")
        targets = widget.get("targets")
        if not isinstance(targets, list) or not targets:
            fail("contributes.widgets.replaces needs focus or drawer targets")
        for target in targets:
            if not isinstance(target, str) or target not in PANEL_TARGETS or (panel, target) in placements:
                fail(f"contributes.widgets.replaces: unknown or repeated placement {panel!r} in {target!r}")
            placements.add((panel, target))
            yield LOW, f"Replaces {UI_PARTS[panel]} in {PANEL_TARGETS[target]}"


def memory_bytes(value):
    if value is None:
        return DEFAULT_MEMORY
    if isinstance(value, int):
        return value * MB
    m = re.fullmatch(r"\s*(\d+)\s*(MB|MiB|M|mb)\s*", str(value))
    return int(m.group(1)) * MB if m else DEFAULT_MEMORY


def setting_fields(fields):
    for f in fields or []:
        yield f
        yield from setting_fields(f.get("item"))
        yield from setting_fields(f.get("column"))


def summary(m):
    """What the extension can access, `(level, title)` the riskiest first,
    as heronite_ext::permissions::summary says it (its permissions; what it
    adds to the interface is not listed)."""
    p = m.get("permissions", {})
    net, files, lib = p.get("network", {}), p.get("files", {}), p.get("library", {})
    launch, auth, images, ui = p.get("launch", {}), p.get("auth", {}), p.get("images", {}), p.get("ui", {})
    system = p.get("system", {})
    out = []
    for h in net.get("hosts", []):
        host, subdomains, _ = host_rule(h)
        out.append((MEDIUM, f"Connects to {'any address under ' + host if subdomains else host}"))
    if net.get("cookies"):
        out.append((LOW, "Keeps cookies for the hosts it connects to"))
    if "local" in net:
        out.append((MEDIUM, "Connects to addresses on this computer or your local network"))
    for pick in files.get("pick", []):
        what = "a folder" if pick.get("kind") == "folder" else "a file"
        access = pick.get("access", "read")
        title = {
            "read": f"Reads {what} you choose",
            "read-write": f"Reads, changes and moves things in {what} you choose",
            "read+trash": f"Reads {what} you choose and sends items in it to the trash",
        }.get(access)
        if title is None:
            fail(f"files.pick {pick.get('id')!r}: access {access!r} is not read, read-write or read+trash")
        out.append((LOW if access == "read" else HIGH, title))
    if files.get("export"):
        out.append((LOW, "Saves files where you choose"))
    # In Heronite's order of the scopes (LibraryReadScope), once each.
    reads = {
        "games": (LOW, "your library's games (titles, platforms, statuses)"),
        "playtime": (LOW, "how long you played each game"),
        "activity": (MEDIUM, "when you played (your activity history)"),
        "art": (LOW, "your games' pictures"),
        "notes": (MEDIUM, "your notes on games"),
        "paths": (MEDIUM, "where your games are installed"),
        "hidden": (MEDIUM, "the games you hid"),
        "emulators": (LOW, "which emulators you have and the systems they play"),
    }
    for scope in lib.get("read", []):
        if scope not in reads:
            fail(f"permissions.library.read: {scope!r} is not one of {', '.join(reads)}")
    for scope in sorted(set(lib.get("read", [])), key=list(reads).index):
        level, what = reads[scope]
        out.append((level, f"Reads {what}"))
    # In Heronite's order of the scopes (LibraryWriteScope), once each.
    writes = {
        "status": (MEDIUM, "Changes games' statuses"),
        "categories": (MEDIUM, "Changes games' categories"),
        "metadata": (MEDIUM, "Changes games' details (titles, descriptions, genres)"),
        "favourite": (MEDIUM, "Changes which games are favourites"),
        "rating": (MEDIUM, "Changes games' ratings"),
        "notes": (MEDIUM, "Changes your notes on games"),
        "achievements": (MEDIUM, "Adds achievements to games that have none of their own"),
        "unlocks": (LOW, "Unlocks achievements while you play, with Heronite's notice"),
        "playtime": (MEDIUM, "Adds past play sessions and time played to games"),
        "art": (MEDIUM, "Gives games covers, backgrounds and logos"),
        "hidden": (HIGH, "Hides games and shows hidden ones again"),
        "structure": (MEDIUM, "Adds, renames and deletes categories, smart categories and statuses"),
    }
    for scope in lib.get("write", []):
        if scope not in writes:
            fail(f"permissions.library.write: {scope!r} is not one of {', '.join(writes)}")
    for scope in sorted(set(lib.get("write", [])), key=list(writes).index):
        out.append(writes[scope])
    for _ in set(lib.get("create", [])):
        out.append((HIGH, "Adds games to your library"))
    if lib.get("remove"):
        out.append((MEDIUM, "Opens Remove from Collection for a game"))
    if lib.get("store"):
        name = m.get("library", {}).get("name", "a store")
        out.append((HIGH, f"Adds the games of {name} to your library"))
        if "pc-download" in m.get("library", {}).get("install", []):
            out.append((HIGH, f"Offers PC games and installers from {name}"))
    for key, level, title in (
        ("observe", LOW, "Knows when you start and stop games"),
        ("hook", MEDIUM, "Adjusts how a game starts"),
        ("veto", MEDIUM, "May stop a game from starting"),
        ("control", MEDIUM, "Starts and stops games, and opens Install and Uninstall for them"),
    ):
        if launch.get(key):
            out.append((level, title))
    downloads = p.get("downloads", {})
    if downloads.get("observe"):
        out.append((LOW, "Sees what Heronite is downloading and installing, and how far it is"))
    if downloads.get("control"):
        out.append((LOW, "Pauses and resumes downloads"))
    others = p.get("extensions", {})
    for key, what in (("read", "Reads what these extensions publish for other extensions"), ("run", "Runs commands of these extensions")):
        if others.get(key):
            out.append((LOW, f"{what}: {', '.join(others[key])}"))
    for w in auth.get("web_login", []):
        out.append((HIGH, f"Signs you in to {w.get('session_for', '')}"))
    if auth.get("secrets"):
        out.append((LOW, "Keeps passwords or keys in your system's keyring"))
    if auth.get("oauth"):
        out.append((MEDIUM, "Connects to an account you sign in to"))
    if images.get("render"):
        out.append((LOW, "Makes pictures from your games' art"))
    if images.get("palette"):
        out.append((LOW, "Reads colours from your games' art"))
    if system.get("hardware"):
        out.append((MEDIUM, "Reads what this computer is"))
    if "background" in p:
        b = p["background"]
        if b.get("every"):
            out.append((LOW, f"Runs in the background every {duration_text(b['every'])}"))
        if b.get("while_playing"):
            out.append((MEDIUM, "Also runs while you play"))
        if b.get("playing"):
            out.append((MEDIUM, f"Runs every {short_duration_text(b['playing'])} while you play"))
    if ui.get("layout"):
        out.append((LOW, "Changes how the library is laid out"))
    if ui.get("desktop"):
        out.append((LOW, "Reads the library view and can change filters, set search or open desktop pages and dialogs on a click"))
    if ui.get("notifications"):
        out.append((LOW, "Shows system notifications"))
    contributes = m.get("contributes", {})
    hidden = sorted({h.get("target") for h in contributes.get("hide", []) if h.get("target") in UI_PARTS}, key=list(UI_PARTS).index)
    if hidden:
        out.append((LOW, f"Hides parts of Heronite: {', '.join(UI_PARTS[t] for t in hidden)}"))
    replaced = sorted({pg.get("replaces") for pg in contributes.get("nav_pages", []) if pg.get("replaces") in ROUTES}, key=list(ROUTES).index)
    if replaced:
        out.append((LOW, f"Replaces pages of Heronite: {', '.join(ROUTES[r] for r in replaced)}"))
    out.extend(replacements(contributes, hidden))
    memory = memory_bytes(m.get("memory"))
    if memory > DEFAULT_MEMORY:
        out.append((LOW, f"Uses up to {memory // MB} MB of memory"))
    for f in setting_fields(m.get("settings")):
        if f.get("type") == "url" and f.get("grants_host"):
            out.append((LOW, f"May connect to the address you type in \"{f.get('label') or f.get('key')}\""))
    # The riskiest first (the manifest's order within a level); lines that
    # read the same are one (two files picked are one line).
    merged = []
    for item in sorted(out, key=lambda i: -i[0]):
        if item not in merged:
            merged.append(item)
    return merged


def risk_level(m, items):
    """Its most sensitive permission, raised to high when it reads personal
    library data and can reach the internet (heronite_ext::permissions)."""
    p = m.get("permissions", {})
    most = max((level for level, _ in items), default=LOW)
    personal = any(s in ("activity", "notes", "paths", "hidden") for s in p.get("library", {}).get("read", []))
    auth = p.get("auth", {})
    internet = bool(p.get("network", {}).get("hosts")) or bool(auth.get("oauth")) or bool(auth.get("web_login"))
    return HIGH if personal and internet else most


def canonical(value):
    """heronite_package::revocation::canonical_json: keys sorted, no spaces."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def permissions_digest(m):
    return hashlib.sha256(canonical(m.get("permissions", {})).encode("utf-8")).hexdigest()


# ---- the entry ------------------------------------------------------------


def needs_desktop_controls(manifest):
    """Features a 2.5 client cannot load even though the extension API is still 1."""
    contributes = manifest.get("contributes", {})
    return (
        "desktop" in manifest.get("permissions", {}).get("ui", {})
        or any("replaces" in c for c in contributes.get("commands", []))
        or any("replaces" in w or {"toolbar", "footer"}.intersection(w.get("targets", []))
               for w in contributes.get("widgets", []))
    )


def entry(package):
    """The list's entry for `package` (its `package` address is the
    caller's), as heronite_ext::devtools::index_entry writes it."""
    files = unzip(package)
    m = manifest_of(files)
    items = summary(m)
    out = {
        "id": m["id"],
        "name": m["name"].strip(),
        "version": m["version"],
        "api": m["api"],
        "author": m["author"].strip(),
        "description": m.get("description", "").strip(),
        "os": systems(m),
        "hosts": [host_text(host_rule(h)) for h in m.get("permissions", {}).get("network", {}).get("hosts", [])],
        "permissionsDigest": permissions_digest(m),
        "riskSummary": {"level": LEVEL[risk_level(m, items)], "items": [{"level": LEVEL[lv], "title": t} for lv, t in items]},
    }
    if "license" in m:
        out["license"] = m["license"]
    if "homepage" in m:
        out["homepage"] = m["homepage"]
    return out, files


def check_revoked(revoked):
    """`extensions/revoked.json`: the kill switch. A version it names is
    neither installed nor started; without versions, every version."""
    if not isinstance(revoked, list):
        fail("revoked.json is a list of { id, versions?, reason }")
    for r in revoked:
        if not isinstance(r, dict) or set(r) - {"id", "versions", "reason"} or not ID.match(str(r.get("id", ""))):
            fail(f"revoked.json: {r!r} is not {{ id, versions?, reason }}")
        if not isinstance(r.get("reason", ""), str) or not all(VERSION.match(str(v)) for v in r.get("versions", [])):
            fail(f"revoked.json: {r['id']}: versions are versions such as 1.0.0, and reason is a sentence")
    return revoked
