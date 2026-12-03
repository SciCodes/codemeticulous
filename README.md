# codemeticulous

Use `codemeticulous` to check a software release’s metadata, validate a collection
of repository submissions, or prepare citation and DOI deposit files from CodeMeta.
You can also upgrade an archived CodeMeta record to 4.0. When you have collected
metadata with field-level evidence, you can carry that evidence and any reported
conversion losses alongside the export.

## Choosing an export format

| Purpose | Format |
| --- | --- |
| General software metadata | CodeMeta JSON-LD (`codemeta.json`), using 4.0 for new CLI exports unless the recipient requires 3.0 |
| DOI registration | DataCite XML, using the version required by the registration workflow |
| Software citation | Citation File Format 1.2.0 (`CITATION.cff`) |

## Installation

```bash
pip install codemeticulous
```

For development, install with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group dev
```

## Command line

### Validate a release before publishing

From a checkout containing these files, run the checks that apply to your release:

```sh
codemeticulous validate CITATION.cff
codemeticulous validate --version 4.0 codemeta.json
codemeticulous validate --version 4.7 datacite.xml
```

For a renamed file, select the format explicitly. For example, use
`codemeticulous validate --format codemeta --version 2.0 archive.json`
before upgrading a CodeMeta 2.0 record.

### Validate a collection of submissions

To check two known CodeMeta 4.0 submissions together, pass both paths.
For a directory of submissions, use recursive discovery and request a summary.

```sh
codemeticulous validate --version 4.0 records/tool-a/codemeta.json records/tool-b/codemeta.json
codemeticulous validate --version 4.0 --discover records --exclude vendor --summary
```

A repository can also require fields or constrain values with a community
JSON Schema. This CI example checks each submitted document against both the
profile and the 4.0 model, and saves per-file findings and a summary as JSON Lines.

```sh
codemeticulous validate --version 4.0 --schema repository.schema.json \
  --discover records --exclude vendor --report jsonl --summary > validation.jsonl
```

Omit `--version` for a profile-only check, or use `--check-input-model` to
include the default 3.0 model. See [Community validation profiles][community-validation]
for a sample schema and the report contract.

[community-validation]: https://github.com/SciCodes/codemeticulous/blob/main/docs/community-validation.md

### Input filenames and versions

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
3.0 for both commands. For CodeMeta-to-CodeMeta conversions, output defaults
to 4.0. Use `--target-version 3.0` to export for a recipient that requires 3.0.
DataCite XML and conversions from other input formats require an explicit
target version.

The names `codemeta` and `codemeta.json` are aliases. The names `datacite`
and `datacite.json` both select DataCite JSON 4.6. JSON model inputs read
JSON by default. An explicit format also supports legacy YAML model inputs
with a `.yaml`, `.yml`, or `.cff` suffix. Community profiles take JSON input.
Use `codemeticulous --version` to see the installed application version.

### Generate a citation file for review

Run from a checkout with a CodeMeta 3.0 `codemeta.json` that names at least
one author. Write the generated file to `build/` so you can review it before
adding it to the repository.

```sh
mkdir -p build
codemeticulous validate codemeta.json
codemeticulous convert --to cff --output build/CITATION.cff codemeta.json
codemeticulous validate build/CITATION.cff
```

CFF validation uses the bundled CFF 1.2.0 JSON Schema. Set
`license_relationship` to `OR` only when the source offers a choice for the
whole work. CFF lists the alternatives when each has an identifier its schema
supports. When software has cumulative, unclear, or component-specific
terms, the converter omits the CFF license fields and reports a warning.
The canonical record can retain all licenses and the written terms in
`license_statement`.

### Upgrade a CodeMeta release record to 4.0

Keep the original 3.0 record and validate the 4.0 export. File formats are
written as `encodingFormat` in 4.0 and `fileFormat` in 3.0.

```sh
mkdir -p build/codemeta-4
codemeticulous convert --to codemeta \
  --output build/codemeta-4/codemeta.json codemeta.json
codemeticulous validate --version 4.0 build/codemeta-4/codemeta.json
```

Use `--source-version 4.0` when converting from the upgraded file.

For a record that declares CodeMeta 2.0, select the input version explicitly.
The CLI accepts the 2.0 context DOI and the GitHub URL pinned to the 2.0 tag.
CodeMeta 2.0 input supports built-in validation and direct upgrades to 4.0.

```sh
mkdir -p build/codemeta-4
codemeticulous validate --version 2.0 codemeta.json
codemeticulous convert --source-version 2.0 --to codemeta \
  --output build/codemeta-4/codemeta.json codemeta.json
codemeticulous validate --version 4.0 build/codemeta-4/codemeta.json
```

The 2.0 upgrade maps `contIntegration` and `embargoDate` to their current
names. It also accepts the DOI and Software Heritage identifier objects
used by some archives and preserves their values and property IDs.

Codemeticulous upgrades 2.0 and 3.0 to 4.0 directly in the CLI and when the Python
API uses a `CodeMetaJsonV4()` target with the corresponding source version.
The CLI writes the migrated document, and the Python API returns the validated
4.0 model. The upgrade preserves compatible fields such as `@id`, `readme`, and
structured programming-language entries. It reports changes in how the 4.0
context interprets values, retained legacy terms, and any values lost to
conflicts on stderr. A legacy property can remain under its fully qualified
source-version name when 4.0 has no equivalent. The upgrade leaves custom extension
values and nested nodes with their own JSON-LD context as supplied.
Exports from CodeMeta 3.0 or 4.0 to CFF and DataCite use `SoftwareMetadata`.

### Prepare metadata for a DOI deposit

Start with a CodeMeta 3.0 release record containing the release DOI, at least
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

### Keep an audit record with a DOI deposit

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
`--output` is omitted or set to `-`. Both commands use exit code `2` for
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

## Python API

```python
from codemeticulous import Cff, MetadataFormat, convert, serialize, validate_document

target = Cff()

result = convert(
    MetadataFormat.CODEMETA,
    target,
    {
        "@type": "SoftwareSourceCode",
        "name": "My Tool",
        "author": {"@type": "Person", "name": "Example Author"},
    },
)

document = serialize(result.value, target)
validate_document(document, target)
print(document)
for issue in result.issues:
    print(issue.path, issue.message)
```

Use a `MetadataFormat` enum and a typed target for a precise return type.
`CodeMetaJson()` selects CodeMeta 3.0 and `CodeMetaJsonV4()` selects 4.0.
Pass `source_version=CodeMetaVersion.V4_0` to `convert` when the source is a
CodeMeta 4.0 mapping. `Cff()` selects CFF 1.2.0, `SoftwareMetadataJson()`
selects the canonical model's version 1, and `DataCiteJson()` uses DataCite
4.6 JSON. For XML, choose a `DataCiteVersion` when constructing `DataCiteXml`.
Reuse the target for conversion, serialization, and validation.
For names read from configuration, use two strings, for example
`convert(source_format="codemeta", target="cff", source_data=data)`. This form
accepts the CLI's source names and fixed-version target names. `"datacite"`
selects DataCite JSON. Unknown names and mixed string/typed arguments raise
`ConversionError` before metadata processing. Use the typed form for DataCite XML.

Source validation and target model construction failures raise `ConversionError`.
Issues are warnings: they do not make a successful conversion fail.

When converting CodeMeta to CFF or DataCite, Codemeticulous uses the DOI in
`@id` as the primary DOI if present, with a DOI from `identifier` as a
fallback. Use the release DOI in `@id` for a release record, or the concept
DOI for a project-level record. If `@id` and `identifier` contain distinct
DOIs, conversion warns that their relationship is unclear and uses the DOI
from `@id`.

## Structured agent collection

Agents and other metadata providers can return a canonical, provenance-bearing
collection without depending on a particular LLM SDK:

```python
from codemeticulous import (
    CodeMetaJson,
    MetadataFormat,
    collection_json_schema,
    convert,
    validate_collection,
)

schema = collection_json_schema()  # Supply this to a structured-output provider.
collected = validate_collection(provider_output)

target = CodeMetaJson()
result = convert(MetadataFormat.COLLECTED_SOFTWARE_METADATA, target, collected)
provenance = collected.with_transformations(*result.transformations)
```

The collection contract requires supporting evidence for every populated
`SoftwareMetadata` field and preserves retrieved, inferred, ambiguous,
conflicting, and missing classifications separately from target serialization.
Use `issue_tracker` and `continuous_integration` for development links. Each
accepts one URL string or a list of URL strings, and both CodeMeta versions
can export them.

Use the `unmapped_properties` dictionary for source properties without a
typed field and for original values that normalization would simplify. The
dictionary keeps source keys and nested JSON values. For example, it can
retain a programming-language object with a URL alongside the canonical
list of language names. Supply evidence for `unmapped_properties` as a
whole. Target adapters select which values they can express and leave the
remaining source values in the canonical record.

Keep all agreeing sources in `evidence`. Only a resolved disagreement requires
`selected_evidence` and an `authority_rule`.
Passing the complete contract as `collected-software-metadata` validates that
boundary again immediately before conversion. Save the augmented collection as
`provenance.json` and give the generated artifact a separate output path.
Each transformation records the source format, target format and version, and
reported issues. The collection keeps the canonical values and their evidence
even when an export cannot express them. For a lossy direct CodeMeta import,
`result.transformations` also retains the submitted CodeMeta values. Pass those
records to `with_transformations` when assembling the object's collection.
The CLI requires an explicit `--allow-unprovenanced` opt-out before it accepts
raw `software-metadata`; the Python API retains direct canonical input for
trusted library callers.

## Agent skill

`research-software-metadata` skill teaches an agent to resolve a
research software identifier, collect and reconcile source metadata with
field-level provenance, select a supported
metadata adapter, invoke the versioned library interface, validate the result,
and report conflicts or missing data without fabrication. CodeMeta JSON,
Citation File Format, and DataCite XML are the initial adapters rather than the
boundary of the skill.

Run the install command from anywhere inside a Git checkout with Git and
Codemeticulous available:

```bash
uv run codemeticulous skill install research-software-metadata
```

The command discovers the repository root with Git and installs the skill at
`.agents/skills/research-software-metadata`.

```bash
uv run codemeticulous skill install research-software-metadata --agent all
```

| Coding agent | CLI option | Skill directory |
| --- | --- | --- |
| Codex | `--agent codex` (default) | `.agents/skills` |
| GitHub Copilot | `--agent copilot` | `.agents/skills` |
| Claude Code | `--agent claude` | `.claude/skills` |
| All supported agents | `--agent all` | `.agents/skills` and `.claude/skills` |

Skill destinations must resolve to their listed paths inside the checkout.
An install without `--force` requires filesystem support for an atomic
no-replace rename. If another install creates the directory first, its copy wins
and the competing command reports that the destination already exists.

## Tests

```bash
uv run python -m pytest -q
```

For distribution checks, TestPyPI rehearsal, and production publishing, see
the [release guide](https://github.com/SciCodes/codemeticulous/blob/main/docs/releasing.md).

## License

Codemeticulous is licensed under the
[GNU General Public License](https://www.gnu.org/licenses/gpl-3.0.html), version 3
or any later version (`GPL-3.0-or-later`).
