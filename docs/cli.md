# Command-line workflows

## Validate a release before publishing

From a checkout containing these files, run the checks that apply to your release:

```sh
codemeticulous validate CITATION.cff
codemeticulous validate --version 4.0 codemeta.json
codemeticulous validate --version 4.7 datacite.xml
```

For a renamed file, select the format explicitly. For example, use
`codemeticulous validate --format codemeta --version 2.0 archive.json`
before upgrading a CodeMeta V2 record.

## Check CodeMeta terms in JSON-LD

Use `--url` for a published record and `--check-terms` for a saved copy.
Both commands check property names against the same CodeMeta vocabulary.

```sh
codemeticulous validate --url 'https://hssi.hsdcloud.org/api/view/software/geospacelab/?view=jsonld' --fallback-version 4.0
codemeticulous validate --check-terms geospacelab.json --fallback-version 4.0
```

## Validate a collection of submissions

To check published records listed in a UTF-8 file, run
`codemeticulous validate --urls-from releases.txt --limit 3 --summary`.
Use one URL per line, or pass `--urls-from -` to read standard input.

To check two known CodeMeta V4 submissions together, pass both paths.
For a directory of submissions, use recursive discovery and request a summary.

```sh
codemeticulous validate --version 4.0 records/tool-a/codemeta.json records/tool-b/codemeta.json
codemeticulous validate --version 4.0 --discover records --exclude vendor --summary
```

A repository can also require fields or constrain values with a community
JSON Schema. This CI example checks each submitted document against both the
profile and the V4 model, and saves per-file findings and a summary as JSON Lines.

```sh
codemeticulous validate --version 4.0 --schema repository.schema.json \
  --discover records --exclude vendor --report jsonl --summary > validation.jsonl
```

Omit `--version` for a profile-only check, or use `--check-input-model` to
include the default V3 model. See [Community validation profiles][community-validation]
for a sample schema and the report contract.

[community-validation]: community-validation.md

## Input filenames and versions

The CLI recognizes these exact, case-sensitive filenames in any directory.

| Input filename | Format | Commands |
| --- | --- | --- |
| `codemeta.json` | CodeMeta JSON-LD | `validate`, `convert` |
| `CITATION.cff` | Citation File Format | `validate` |
| `datacite.json` | DataCite JSON | `validate` |
| `datacite.xml` | DataCite XML | `validate` |

Use `validate --format` or `convert --from` to override the filename or read a
file with another name. For example, check a renamed CodeMeta record with
`codemeticulous validate --format codemeta release.json`. A validation command
applies one format to all its inputs. Run separate commands for files of
different formats. `--discover ROOT` selects CodeMeta and searches recursively
for `codemeta.json`. Use `--format codemeta` if you also pass renamed files.

The filename selects only the input format. `convert` always requires
`--to` to select the output format. Use `--source-version` for the CodeMeta
input version, `--target-version` (or `--version`) for the output version, and
`validate --version` for the validation version. CodeMeta input defaults to
V3 for both commands. For CodeMeta-to-CodeMeta conversions, output defaults
to V4. Use `--target-version 3.0` to export for a recipient that requires V3.
DataCite XML and conversions from other input formats require an explicit
target version.

Version flags take the exact schema version. The CodeMeta 3.1 release updated
crosswalks and continued to use the V3 context at `https://w3id.org/codemeta/3.0`.
Validate a record declaring that context with `--version 3.0`.
[CodeMeta 3.1 release notes](https://github.com/codemeta/codemeta/releases/tag/3.1)

The names `codemeta` and `codemeta.json` are aliases. The names `datacite`
and `datacite.json` both select DataCite JSON 4.6. JSON model inputs read
JSON by default. An explicit format also supports legacy YAML model inputs
with a `.yaml`, `.yml`, or `.cff` suffix. Community profiles take JSON input.
Use `codemeticulous --version` to see the installed application version.

## Generate a citation file for review

Run from a checkout with a CodeMeta V3 `codemeta.json` that names at least
one author. Write the generated file to `build/` so you can review it before
adding it to the repository.

```sh
mkdir -p build
codemeticulous validate codemeta.json
codemeticulous convert --to cff --output build/CITATION.cff codemeta.json
codemeticulous validate build/CITATION.cff
```

Conversion checks the generated CFF against the bundled CFF 1.2.0 JSON Schema
before writing it. For example, duplicate keywords fail validation. Set
`license_relationship` to `OR` only when the source offers a choice for the
whole work. CFF lists the alternatives when each has an identifier its schema
supports. For distinct licenses with a cumulative or unknown relationship, the
converter omits the CFF license fields and warns. For an explicit choice
with additional written terms, it exports the alternatives and warns that
the CFF omits those terms.
The canonical record can retain all licenses and the written terms in
`license_statement`.

## Upgrade a CodeMeta release record to V4

Keep the original V3 record and validate the V4 export. File formats are
written as `encodingFormat` in V4 and `fileFormat` in V3.

```sh
mkdir -p build/codemeta-4
codemeticulous convert --to codemeta \
  --output build/codemeta-4/codemeta.json codemeta.json
codemeticulous validate --version 4.0 build/codemeta-4/codemeta.json
```

Use `--source-version 4.0` when converting from the upgraded file.

For a record that declares CodeMeta V2, select the input version explicitly.
The CLI accepts the V2 context DOI and the GitHub URL pinned to the V2 release tag.
CodeMeta V2 input supports built-in validation and direct upgrades to V4.

```sh
mkdir -p build/codemeta-4
codemeticulous validate --version 2.0 codemeta.json
codemeticulous convert --source-version 2.0 --to codemeta \
  --output build/codemeta-4/codemeta.json codemeta.json
codemeticulous validate --version 4.0 build/codemeta-4/codemeta.json
```

The V2 upgrade renames `contIntegration` to `continuousIntegration`
and `embargoDate` to `embargoEndDate`. In the [Awkward Array V2 record](../tests/data/codemeta/legacy/awkward-array.json),
the upgrade converts DOI and Software Heritage identifiers to `PropertyValue`
objects and preserves their values and property IDs. The [full conversion report](examples/awkward-array-conversion-report.json)
also shows what happens to the original creator list and the meaning of URL strings.

codemeticulous upgrades V2 and V3 to V4 directly in the CLI and when the Python
API uses a `CodeMetaJsonV4()` target with the corresponding source version.
The upgrade preserves compatible fields such as `@id`, `readme`, and
structured programming-language entries. It reports changes in how the V4
context interprets values, retained legacy terms, and any values lost to
conflicts. The CLI prints these diagnostics on stderr. Python callers receive
them in `result.issues`. A legacy property can remain under its fully qualified
source-version name when V4 has no equivalent. The upgrade leaves custom extension
values and nested nodes with their own JSON-LD context as supplied.
Exports from CodeMeta V3 or V4 to CFF and DataCite use `SoftwareMetadata`.

## Prepare metadata for a DOI deposit

Start with a CodeMeta V3 release record containing the release DOI, at least
one creator, a publisher, and a publication year. Use the DataCite XML version
required by the registration workflow. This example uses 4.7.

```sh
mkdir -p build
codemeticulous convert --source-version 3.0 --to datacite.xml --target-version 4.7 \
  --output build/datacite.xml --conversion-report build/conversion-report.json \
  release/codemeta.json
codemeticulous validate --version 4.7 build/datacite.xml
```

The optional report records `source_format`, `source_version`, `target_format`,
and `target_version` using the resolved schema versions. Its `transformations`
array contains each step that reported issues, in order, with the field paths,
messages, and source data for that step. A conversion with no reported issues
writes the same format and version fields with an empty array. Choose a new
report path for each export. Conversion diagnostics also go to stderr.

Versions 4.5, 4.6, and 4.7 are supported. A landing-page URL appears as `url`
in DataCite JSON and as a URL alternate identifier in XML. DataCite XML
validation rejects `DOCTYPE` declarations.

DataCite exports use canonical HTTPS URLs for recognized ORCID and ROR
identifiers. A registry URL identifies its scheme. Supply `ORCID` or `ROR`
as the scheme when using a bare ID. A CodeMeta affiliation can provide its
ROR URL as the organization's `@id`. If that conflicts with an explicit
`identifier`, the converter keeps the explicit identifier and reports the
omitted `@id` at the affiliation's field path.

## Keep an audit record with a DOI deposit

If your collection workflow produced a `CollectedSoftwareMetadata` JSON file,
you can export DataCite XML and save a copy of the collection with the reported
conversion issues. This example assumes the collected record has the DOI,
creator, publisher, and publication year needed for the deposit.

```sh
mkdir -p build/deposit
codemeticulous convert --from collected-software-metadata \
  --to datacite.xml --target-version 4.7 --output build/deposit/datacite.xml \
  --provenance-output build/deposit/provenance.json provenance.json
codemeticulous validate --version 4.7 build/deposit/datacite.xml
```

For example, if the collection includes an issue tracker URL, the DataCite
export reports its omission. The sidecar keeps the URL in `metadata`, its
field-level evidence in `fields` and `sources`, and the omission in
`transformations`. The sidecar path must be new. If the export fails, the CLI
removes the sidecar it created so you can retry.

The CLI supports `--provenance-output` with `--from collected-software-metadata`.
For direct CodeMeta or SoftwareMetadata input, use `--conversion-report FILE`
to save a structured account of that conversion. Python callers can also inspect `result.transformations`
for structured issues and source data.

Conversion issues go to stderr. The target document goes to stdout when
`--output` is omitted or set to `-`. Validation and conversion use exit code `2` for
invalid options and `1` for processing failures.

## Run with Docker

Published releases also provide a CLI image for Linux AMD64 and ARM64.
To validate a repository from its root directory:

```bash
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/work:ro" ghcr.io/scicodes/codemeticulous:0.1.0 \
  validate --discover . --summary
```

Use paths relative to `/work` for inputs and community schemas. For a
conversion that writes to the mounted checkout, omit `:ro`. To build the
image from a local checkout, run `docker build -t codemeticulous:local .`.
