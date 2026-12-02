# Changelog

## [Unreleased]

- Export and validate DataCite XML 4.7 with bundled offline schemas.
- Import, export, and validate CodeMeta 4.0 with explicit version selection.
  Existing CLI calls continue to default to CodeMeta 3.0.
- Align CLI format aliases and usage errors, add `convert --target-version`,
  and report the installed application version with `codemeticulous --version`.
- Infer CLI input formats from conventional filenames and select CodeMeta for
  recursive discovery. Explicit input format flags take precedence.
- Preserve issue tracker and CI links in `SoftwareMetadata` and CodeMeta
  exports. Keep unmatched and partially mapped source values in
  `unmapped_properties`.
- Upgrade CodeMeta 3.0 documents to 4.0 directly, preserving compatible source
  properties and reporting incompatible terms and conflicts.
- Run the selected CodeMeta model check when profile validation specifies a version.
- Remove the newly created provenance sidecar when an export fails.

## [0.1.0]

- Validate CodeMeta 3.0, Citation File Format, and DataCite metadata.
- Convert CodeMeta 3.0 to Citation File Format, DataCite, or the intermediate
  software metadata model, with diagnostics for conversion losses.
- Apply community JSON Schema profiles to CodeMeta files and report validation
  results for collections discovered recursively.
