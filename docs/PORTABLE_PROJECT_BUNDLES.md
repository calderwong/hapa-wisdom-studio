# Portable project bundles

`ProjectBundle` exports one writing project without silently carrying rows owned
by another project. It starts from an online SQLite snapshot, selects every row
owned by the requested project, follows declared foreign keys in both directions
to preserve referenced Cards and append-only lineage, retains project aggregate
events, then verifies the resulting relational projection with SQLite integrity
and foreign-key checks.

## Custody choices

- `private` is a recovery artifact. It includes the scoped SQLite projection,
  manuscript bodies, content artifacts, original absolute source paths, stable
  IDs, accepted/rejected case history, Cards, story state, and lineage. Treat it
  as sensitive author material. It contains no credentials or provider config.
- `public` is a non-restorable evidence summary. It contains stable IDs, content
  digests, component counts, and table audit digests, but omits private titles,
  manuscript bodies, source paths, artifact bytes, credentials, and provider
  configuration.

Every payload member has its own SHA-256 and byte count in the closed
`hapa.wisdom-studio.project-bundle.v1` manifest. The manifest has a canonical
SHA-256 of its unsigned fields. Verification rejects unexpected, missing,
duplicated, symlink, path-traversal, size-mismatched, or digest-mismatched
members before restore writes anything.

## API and UI

- `GET /v1/projects/{projectId}/project-bundles/preview?scope=private|public`
  builds and discards a temporary verified export; it performs no Studio write.
- `POST /v1/projects/{projectId}/project-bundles/export` accepts only
  `{"scope":"private"}` or `{"scope":"public"}` and returns a path-free
  base64 download with manifest and archive digest.
- Settings shows the privacy boundary, counts, manifest digest, restore status,
  and authority limits before enabling download. A project or scope change
  invalidates the preview.

The live API does not expose restore. Restore is an offline CLI operation that
requires absent database and artifact destinations:

```sh
python3 -m hapa_wisdom_studio --db studio.sqlite3 project-bundle create PROJECT_ID project.private.hapa.zip --scope private --artifact-root artifacts
python3 -m hapa_wisdom_studio project-bundle verify project.private.hapa.zip
python3 -m hapa_wisdom_studio project-bundle restore project.private.hapa.zip fresh/studio.sqlite3 --target-artifact-root fresh/artifacts
python3 -m hapa_wisdom_studio --db studio.sqlite3 project-bundle drill PROJECT_ID /tmp/hapa-project-drill --artifact-root artifacts
```

Restore installs exactly the sealed scoped database and artifact tree. It does
not merge with a live Studio, move an accepted head, promote canon, invoke a
model, or claim literary quality. `qualityMeasured` therefore remains `false`.
