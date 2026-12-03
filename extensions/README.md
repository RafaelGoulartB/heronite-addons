# Extensions

Add-ons that change what Heronite does: a command, a page, a widget on a
game's page, a store of games, an intro video. Heronite runs each one in a
process of its own, sandboxed, and answers every request it makes only
after checking the permissions the user approved when installing it.

```text
entries/<id>.json   one entry per extension: owner, repository, its pinned package
index.json          the list Heronite reads (built from the entries; never edited by hand)
revoked.json        the kill switch: versions Heronite neither installs nor starts
```

To write one, see Heronite's guide
([docs/extension/extensions.md](https://github.com/RafaelGoulartB/Heronite/blob/main/docs/extension/extensions.md))
and the examples in
[heronite-addons-official](https://github.com/RafaelGoulartB/heronite-addons-official/tree/main/extensions).
To list one here, see [CONTRIBUTING.md](../CONTRIBUTING.md).

## What the list says about each

Everything is read from the package itself (`scripts/kinds/extensions.py`,
as Heronite reads it): its name, version, description, the hosts it
reaches, the digest of its `[permissions]` (an update that asks for more is
noticed before it is downloaded) and a summary of what it can access with
its risk, shown in the gallery before installing. Heronite checks the whole
package again when it installs it.
