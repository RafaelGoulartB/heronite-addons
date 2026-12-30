# Adding an add-on

Your add-on stays in **your** repository (GitHub, GitLab or Codeberg). Here
you add one file that points to it.

## 1. In your repository

- **A desktop theme**: make it with Heronite's guide
  ([docs/extension/themes.md](https://github.com/RafaelGoulartB/Heronite/blob/main/docs/extension/themes.md)),
  check it with `heronite-rs theme check <folder>`, and write its package
  with `heronite-rs theme pack <folder>` (or `scripts/addons.py pack`). Commit
  the package (`<id>-<version>.heronite-theme`) or attach it to a release.
- **A console theme**: export it from console mode and make its package
  as [themes/console/README.md](themes/console/README.md) says, with
  `scripts/addons.py pack`. Commit the package
  (`<id>-<version>.heronite-console-theme`) or attach it to a release.
- **A metadata source**: make it with
  [docs/extension/metadata.md](https://github.com/RafaelGoulartB/Heronite/blob/main/docs/extension/metadata.md).
- **An extension**: make it with
  [docs/extension/extensions.md](https://github.com/RafaelGoulartB/Heronite/blob/main/docs/extension/extensions.md),
  check it with `heronite-rs ext check <folder>`, and write its package
  with `heronite-rs ext pack <folder> <out-dir>`. Commit the package
  (`<id>-<version>.heronite-ext`) or attach it to a release.

Push, and note the commit (40 hex digits).

## 2. Here: your entry

Add `metadata/entries/<id>.json`, `themes/desktop/entries/<id>.json`,
`themes/console/entries/<id>.json` or `extensions/entries/<id>.json`, named
after the add-on's id. Every
address names that commit
(`https://raw.githubusercontent.com/<you>/<repo>/<commit>/<path>`), or a
release's file (`https://github.com/<you>/<repo>/releases/download/<tag>/<file>`).

A desktop theme:

```json
{
  "id": "neon-nights",
  "owner": "your-github-login",
  "repository": "https://github.com/your-github-login/neon-nights",
  "package": {
    "url": "https://raw.githubusercontent.com/your-github-login/neon-nights/<commit>/neon-nights-1.0.0.heronite-theme",
    "sha256": "<sha256 of the package>"
  },
  "preview": "https://raw.githubusercontent.com/your-github-login/neon-nights/<commit>/preview.webp",
  "previewLight": "https://raw.githubusercontent.com/your-github-login/neon-nights/<commit>/preview-light.webp"
}
```

A console theme has the same shape without `previewLight`; see
[themes/console/README.md](themes/console/README.md).

A metadata source:

```json
{
  "id": "mysource",
  "owner": "your-github-login",
  "repository": "https://github.com/your-github-login/heronite-mysource",
  "files": {
    "source.toml": { "url": "https://raw.githubusercontent.com/…/<commit>/source.toml", "sha256": "…" },
    "source.js":   { "url": "https://raw.githubusercontent.com/…/<commit>/source.js",   "sha256": "…" }
  }
}
```

An extension:

```json
{
  "id": "steam-news",
  "owner": "your-github-login",
  "repository": "https://github.com/your-github-login/heronite-steam-news",
  "package": {
    "url": "https://raw.githubusercontent.com/your-github-login/heronite-steam-news/<commit>/steam-news-1.0.0.heronite-ext",
    "sha256": "<sha256 of the package>"
  }
}
```

`sha256sum <file>` gives each SHA-256. Everything else (name, version,
colours, fields) is read from the files themselves. Do not edit
`index.json`: it is rebuilt after the merge.

## Keeping an older release available

The same entry can serve several versions of Heronite. Put the newest
release's pins at the top. When it needs a newer API, theme format or app
feature, copy the earlier file pins to `previous` before replacing them.
List the retained releases in descending semantic version order. Each one
uses the same id, owner and repository. It supplies **all** its own files.

For example, an extension can use new desktop controls while keeping its
older version available to Heronite 2.5.0.

```json
{
  "id": "shelves",
  "owner": "your-github-login",
  "repository": "https://github.com/your-github-login/shelves",
  "minHeronite": "2.6.0",
  "package": {
    "url": "https://raw.githubusercontent.com/your-github-login/shelves/<new-commit>/shelves-2.0.0.heronite-ext",
    "sha256": "<new SHA-256>"
  },
  "previous": [
    {
      "package": {
        "url": "https://raw.githubusercontent.com/your-github-login/shelves/<old-commit>/shelves-1.3.0.heronite-ext",
        "sha256": "<old SHA-256>"
      }
    }
  ]
}
```

- For a theme, retain the package and its previews together. See
  [Bento Grid](themes/desktop/entries/bento-grid.json).
- For a metadata source, retain the entire `files` object with both files.
- API and format numbers come from each package. Use `minHeronite` for an
  additional, inclusive app requirement within the same contract. Include
  any earlier minimum alongside that release's own pins. A release with an
  explicit minimum goes only to readers that understand release selection.
  The catalog requires a minimum for new desktop widget regions, workflow
  or panel replacements and the desktop permission. Set it for scripts
  that require newer features such as HUI `layout` or `disclosure` nodes
  too. The catalog cannot tell which nodes a script creates at runtime.
- No history is needed when a higher version works for everyone the old
  version supported. Never change the files of an already published version.
  Keep old assets online while a release remains listed. When moving a
  repository, update every pin and preserve the exact bytes of each file.

For local clones, `python3 scripts/addons.py pin --repo PATH --keep-current
--min-heronite 2.6.0 extensions shelves` saves the current pins and updates
the entry. Omit `--min-heronite` when the new package's contract alone
expresses the requirement.

## 3. The pull request

The `check` workflow then:

- downloads every file, checks its SHA-256, and checks it as Heronite does
  (a theme's files, layouts, pictures and contrast; a console theme's
  `console-theme.json` and pictures; a source's manifest; an extension's
  package, its manifest and what it asks for);
- makes sure every address is pinned and in the repository you name;
- for a change to an existing entry: that you are its `owner`, and that
  each changed package has a higher version and older clients still have a compatible release;
- shows which release Heronite 2.5.0 will see, if any, and links to what
  changed between the two commits.

A maintainer then reviews what a machine cannot: the licence (yours and
your fonts'), the right to use the pictures, a name without others'
trademarks, quality, and, for a metadata source or an extension, its
script and the sites it reaches. An extension is also read for what it
does with what it asks for: every permission must be used for what its
description says, and personal data must not leave the computer unless
that is the extension's purpose and it says so. Once merged, the add-on
appears in Heronite's gallery.

**An update** is the same pull request again: new commit, new SHA-256,
higher version. **To leave the list**, open a pull request that deletes
your entry; installed copies keep working.

## Rules

- One entry per add-on; the id never changes.
- Only the owner (or a maintainer) changes an entry.
- Nothing outside `*/entries/` changes without a maintainer.
- An extension asks only for the permissions it uses. One that misbehaves
  can be revoked: Heronite then stops it on every computer.
