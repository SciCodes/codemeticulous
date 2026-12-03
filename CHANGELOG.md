# Changelog

## [Unreleased]

## [0.1.0] - 2026-12-03

- Validate CodeMeta 3.0 and 4.0, Citation File Format 1.2.0, DataCite JSON 4.6,
  and DataCite XML 4.5, 4.6, and 4.7. CodeMeta input defaults to 3.0.
  CodeMeta-to-CodeMeta CLI conversions default to 4.0 output. Use
  `--target-version 3.0` for 3.0 output. DataCite XML requires an explicit version.
- Convert CodeMeta or collected software metadata to CodeMeta, CFF, DataCite,
  or the shared `SoftwareMetadata` model. DataCite XML exports are checked
  offline against the selected schema. Conversion diagnostics identify losses.
  Use `--conversion-report FILE` on direct conversions to save resolved
  formats, schema versions, and any reported transformations.
- Upgrade CodeMeta 3.0 directly to 4.0, preserving compatible fields and
  reporting legacy terms, changes in interpretation, and conflicts.
- Validate CodeMeta 2.0 input and upgrade it directly to 4.0, including
  DOI and Software Heritage identifier objects found in archive exports.
- Use pydantic-codemeta 0.3.0 for versioned models and role author links.
  CodeMeta exports retain each contributor role in order. V4 links roles to
  one person record when the contributors supply an unambiguous ORCID.
- Retain issue tracker and CI links in `SoftwareMetadata` and CodeMeta exports.
  Keep source values that the shared model cannot fully represent in
  `unmapped_properties`. A failed export removes the provenance sidecar it
  created so the command can be retried.
- Infer CLI input formats from conventional filenames and honor explicit
  overrides. Use `convert --source-version` and `--target-version` to select
  schema versions independently, and `codemeticulous --version` to see the
  installed version.
- Discover CodeMeta records recursively and apply community JSON Schema
  profiles. Reports support JSON Lines and collection summaries. An explicit
  `--version` also runs the selected CodeMeta model check alongside the profile.
- Install the bundled research software metadata skill in a Git checkout with
  `codemeticulous skill install research-software-metadata`.
