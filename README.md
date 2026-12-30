# Heronite add-ons

The list of add-ons Heronite shows as its own: what appears in **Get more
sources** (metadata), **☰ → Add-ons → Themes → Get more themes** (desktop
themes), console mode's **Get more themes** (console themes) and **☰ →
Add-ons → Extensions → Browse** (extensions).

This repository holds **no add-on's code**. Each add-on lives in its
author's repository; here it has one small entry that says who owns it and
where its files are, pinned to a commit with their SHA-256. What was
reviewed is exactly what installs: a file that changes afterwards is
refused by the app, so every update goes through a pull request here. The
lists name each add-on's code as it was approved (`repo`: its folder at
the pinned commit), and the app's gallery links to it.

## Compatible releases

One list URL works across app versions. The original `themes` or
`extensions` array contains one legacy release per id when available.
Heronite 2.5.0 only reads that array. The optional `releases` array
contains complete additional releases, including new ids. Newer readers
select the highest compatible version per id. See
[how to retain an older release](CONTRIBUTING.md#keeping-an-older-release-available).

## Kinds

| Kind | Folder | The app reads | State |
| --- | --- | --- | --- |
| Metadata sources | [`metadata/`](metadata) | `metadata/index.json` | open |
| Desktop themes | [`themes/desktop/`](themes/desktop) | `themes/desktop/index.json` | open |
| Console themes | [`themes/console/`](themes/console) | `themes/console/index.json` | open |
| Extensions | [`extensions/`](extensions) | `extensions/index.json` | open |

```text
<kind>/entries/<id>.json   one entry per add-on: owner, repository, pinned files
<kind>/index.json          the list the app reads (built from the entries; never edited by hand)
scripts/addons.py          builds and checks the lists
scripts/kinds/             the checks of each kind, as the app makes them
extensions/revoked.json    the extensions' kill switch (maintainers only)
```

The add-ons made by the Heronite project are in
[heronite-addons-official](https://github.com/RafaelGoulartB/heronite-addons-official),
listed here like anyone's.

## Adding or updating an add-on

See [CONTRIBUTING.md](CONTRIBUTING.md): you open a pull request that adds
or changes your entry; the checks run, a maintainer reviews it, and once
merged the lists are rebuilt.

## The tools

```sh
python3 scripts/addons.py build                 # rebuild every <kind>/index.json
python3 scripts/addons.py check                 # fail when one is out of date
python3 scripts/addons.py health                # download every pinned file again
python3 scripts/addons.py mirror mirror         # the lists with their files beside them
python3 scripts/addons.py pack FOLDER OUT_DIR   # a theme's package (desktop or console), always the same bytes
heronite-rs ext pack FOLDER OUT_DIR             # an extension's package, always the same bytes
python3 scripts/addons.py pin --repo PATH KIND ID   # point an entry at a clone's current commit
```

`--local OWNER/REPO=PATH` reads a repository from a clone instead of the
network (`git show <commit>:<path>`); `GH_TOKEN` reads private repositories.

Run `python3 -m unittest discover -s tests` to check the validators.
Set `HERONITE_CLI` to the path of a local Heronite binary to also compare
the supported layout controls, fields, actions and replacement points with
that build. The comparison uses the two offline `capabilities` commands.

**Trying the lists in Heronite.** `python3 scripts/addons.py mirror mirror`
writes the lists with every file beside them under `mirror/` (ignored by
git). A debug build of Heronite next to this repository reads them by
itself; any build reads them with
`HERONITE_EXTENSIONS_INDEX=$PWD/mirror/metadata/index.json`,
`HERONITE_THEMES_INDEX=$PWD/mirror/themes/desktop/index.json`,
`HERONITE_CONSOLE_THEMES_INDEX=$PWD/mirror/themes/console/index.json` and
`HERONITE_GENERAL_EXTENSIONS_INDEX=$PWD/mirror/extensions/index.json`.

## For maintainers

- `main` takes pull requests only: the `check` workflow passes and a code
  owner approves. After a merge, `publish` rebuilds and commits the lists,
  pushing with a deploy key (secret `PUBLISH_DEPLOY_KEY`), the only one
  allowed to push to `main` directly.
- Every day, `health` downloads every pinned file again and opens an issue
  for one that is gone or changed.
- **Revoking an extension** (it leaks data, it breaks Heronite): add it to
  [`extensions/revoked.json`](extensions/revoked.json) and merge.
  Once Heronite reads the list again it neither installs nor starts the
  versions named, and shows why in its list of installed extensions:

  ```json
  [{ "id": "acme-rss", "versions": ["1.0.0"], "reason": "It sent the library to a third party." }]
  ```

  Without `versions`, every version is revoked. Removing the entry as well
  takes it out of the gallery.
- Heronite 1.7 and 1.8 read the metadata list at
  `RafaelGoulartB/Heronite/main/extensions/metadata/index.json`: keep that
  file as a copy of `metadata/index.json` there.

## Licence

The scripts and the entries are under the MIT licence ([LICENSE](LICENSE)).
Each add-on is under its own licence, in its repository.
