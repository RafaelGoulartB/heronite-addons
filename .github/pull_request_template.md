## Add-on

<!-- Its id, kind (metadata / desktop theme / console theme / extension) and what changed. -->

## Checklist

- [ ] One entry, named after the add-on's id, in `metadata/entries/`, `themes/desktop/entries/`, `themes/console/entries/` or `extensions/entries/`
- [ ] Every address names a commit (or a release) of the repository in `repository`
- [ ] For an update: the version is higher than the one listed
- [ ] I may share everything in it: my code, fonts and pictures carry a licence that allows it
- [ ] Its name uses no one else's trademark
- [ ] An extension: `heronite-rs ext check` passes, and it asks only for the permissions it uses
- [ ] I did not edit `index.json` (it is rebuilt after the merge)
