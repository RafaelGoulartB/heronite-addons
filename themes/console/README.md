# Console themes

What appears in console mode's **Get more themes**. Each theme lives in
its author's repository; here it has one entry,
`entries/<id>.json`, and `index.json` is the list the app reads (built from
the entries; never edited by hand).

## The package

A console theme is shared as a package: a zip of its folder, named
`<id>-<version>.heronite-console-theme`.

```text
console-theme.json   the theme (required, at most 256 KB)
preview.webp         a picture of it (required): a static WebP, 960 × 540, at most 512 KB
README.md            optional
LICENSE              optional (or LICENSE.md, LICENSE.txt)
images/<file>        pictures: WebP, PNG or JPEG, at most 4 MB and 4096 px a side
```

Nothing else, at most 32 files and 24 MB together.

`console-theme.json` is the theme as console mode exports it (Settings →
Console mode → Export), with what a list needs:

- `format`: 1;
- `id`: 2 to 40 lowercase letters, digits and dashes, never a built-in
  theme's (`classic`, `minimal`, `pulse`, `cinema`, `arcade`, `hub`,
  `living-room`);
- `name` (up to 40 characters), `author` (64), `description` (300),
  `version` (semver: `1.0.0`), `license`;
- `homepage` (https) and `tags` (up to 6 lowercase words), optional;
- `tabs`: 1 to 6, each with a known `layout` (`shelves`, `spotlight`,
  `cinema`, `dashboard`, `grid`, `wheel`, `carousel`, `xbox`);
- `background.image`, when set, names a picture of the package:
  `images/<file>`. An export carries its picture inside the file; take it
  out into `images/` and name it there.

```json
{
  "format": 1,
  "id": "night-shelf",
  "name": "Night Shelf",
  "author": "Your name",
  "version": "1.0.0",
  "description": "Covers on a dark shelf.",
  "license": "MIT",
  "tags": ["dark"],
  "tabs": [{ "name": "Games", "layout": "carousel", "source": "all" }],
  "background": { "source": "image", "image": "images/shelf.webp" }
}
```

Write the package with
`python3 scripts/addons.py pack <folder> <out-dir>`: it checks the folder
as Heronite does, and the same folder always gives the same bytes. Commit
the package (or attach it to a release) and the folder beside it.

## The entry

`entries/<id>.json`, named after the theme's id. Every address names a
commit (or a release) of the repository you give:

```json
{
  "id": "night-shelf",
  "owner": "your-github-login",
  "repository": "https://github.com/your-github-login/night-shelf",
  "package": {
    "url": "https://raw.githubusercontent.com/your-github-login/night-shelf/<commit>/night-shelf-1.0.0.heronite-console-theme",
    "sha256": "<sha256 of the package>"
  },
  "preview": "https://raw.githubusercontent.com/your-github-login/night-shelf/<commit>/preview.webp"
}
```

`preview` is the same `preview.webp` as the one in the package, from its
folder: the list links to that folder as the theme's code. The rest (name,
version, layouts) is read from the package. See
[CONTRIBUTING.md](../../CONTRIBUTING.md) for the pull request.
