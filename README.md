# codemeticulous

`codemeticulous` validates and converts software metadata with Pydantic v2.
The neutral `SoftwareMetadata` model is the hub for the currently supported
outbound graph:

```text
codemeta -------------------\
software-metadata -----------> software-metadata -> codemeta
collected-software-metadata -/                    -> cff
                                                  -> datacite
```

CodeMeta 3.0 and 4.0, canonical `SoftwareMetadata` version 1, and the
provenance-bearing `CollectedSoftwareMetadata` contract are supported inputs.
Targets include both CodeMeta versions, CFF 1.2.0, DataCite JSON 4.6, and
DataCite XML 4.5, 4.6, or 4.7.
Versioned DataCite XML output is validated offline against the requested XSD.
Existing CLI conversions from CodeMeta can omit `--version` to retain their
original output format. Conversions return a `ConversionResult`; its `value` is the target model
and its ordered `issues` describe non-fatal information loss.

## Choosing an export format

| Purpose | Format |
| --- | --- |
| General software metadata | CodeMeta 3.0 JSON-LD (`codemeta.json`), the default recommendation |
| DOI registration | DataCite XML, using the version required by the registration workflow |
| Software citation | Citation File Format 1.2.0 (`CITATION.cff`) |

CodeMeta and DataCite are the richer exports, and each preserves different
parts of the collection. Keep `provenance.json` as the full-fidelity record
alongside the exports. It retains the canonical metadata, source evidence,
unresolved conflicts, and reported transformation losses.

## Installation

```bash
pip install codemeticulous
```

For development, install with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group dev
```

## Run with Docker

Published releases also provide a CLI image for Linux AMD64 and ARM64.
To validate a repository from its root directory:

```bash
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/work:ro" ghcr.io/scicodes/codemeticulous:0.1.0 \
  validate --format codemeta --discover . --summary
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

## Command line

```bash
mkdir -p output
codemeticulous convert --from codemeta --to datacite.xml --version 4.7 --output output/datacite.xml input.json
codemeticulous validate --format datacite.xml --version 4.7 output/datacite.xml

codemeticulous convert --from collected-software-metadata --to codemeta.json --version 3.0 \
  --output output/codemeta.json --provenance-output output/provenance.json provenance.json

codemeticulous validate --format codemeta.json --version 3.0 output/codemeta.json

codemeticulous convert --from codemeta --to codemeta.json --version 4.0 \
  --output output/codemeta-4.0.json input.json
codemeticulous validate --format codemeta.json --version 4.0 output/codemeta-4.0.json
codemeticulous convert --from codemeta --source-version 4.0 --to cff output/codemeta-4.0.json
```

CodeMeta input defaults to 3.0. In `convert`, `--source-version` selects the
input version and `--version` selects the output version. In `validate`,
`--version` selects the input model, which defaults to 3.0. CodeMeta 4.0
uses `encodingFormat` for the file formats carried as `fileFormat` in 3.0.

Use `datacite.json` (or `datacite`) for DataCite JSON 4.6, and `datacite.xml`
for DataCite XML 4.5, 4.6, or 4.7. The format name selects the representation and
`--version` selects its schema version. A landing-page URL is written as `url`
in JSON and as a URL alternate identifier in XML.
DataCite XML validation rejects `DOCTYPE` declarations.

Conversion issues are printed to stderr while the target document is printed
to stdout. Use `--provenance-output` with collected input to save a new copy
of the sidecar with those issues appended. The destination must be a new file.
Invalid input, unsupported directions, validation failures, and
serialization failures exit nonzero. `validate` is independent of conversion
and supports format-specific validation for CodeMeta, CFF, and DataCite.
The CLI and Python validators check CFF documents offline against the bundled
CFF 1.2.0 JSON Schema.

The canonical record keeps all licenses and can retain the source wording in
`license_statement`. Set `license_relationship` to `OR` only when the source
offers a choice for the whole work. CFF then lists the alternatives if all
have identifiers supported by its schema. With a bare list, cumulative terms,
or component-specific licensing, the converter omits the CFF license fields
and warns so the written terms can be reported.

To apply a community JSON Schema to one or more CodeMeta files:

```bash
codemeticulous validate --format codemeta \
  --schema repository.schema.json --discover records \
  --exclude vendor --report jsonl --summary
```

Add `--check-input-model` to apply the selected CodeMeta input model as well.
See [Community validation profiles][community-validation] for a sample
schema, supported formats, and exit codes.

[community-validation]: https://github.com/SciCodes/codemeticulous/blob/main/docs/community-validation.md

`--discover ROOT` recursively finds `codemeta.json` files. Repeat
`--exclude GLOB` to skip matching directory subtrees. `--summary` reports
collection totals and ranks validation findings by affected file count.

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
