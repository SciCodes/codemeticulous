# Changelog

## [Unreleased]

- Export and validate DataCite XML 4.7 with bundled offline schemas.
- Import, export, and validate CodeMeta 4.0 with explicit version selection.
  Existing CLI calls continue to default to CodeMeta 3.0.

## [0.1.0]

- Validate CodeMeta 3.0, Citation File Format, and DataCite metadata.
- Convert CodeMeta 3.0 to Citation File Format, DataCite, or the intermediate
  software metadata model, with diagnostics for conversion losses.
- Apply community JSON Schema profiles to CodeMeta files and report validation
  results for collections discovered recursively.
