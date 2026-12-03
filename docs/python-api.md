# Python API and metadata collection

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
`CodeMetaJson()` selects CodeMeta V3 and `CodeMetaJsonV4()` selects V4.
Pass `source_version=CodeMetaVersion.V4_0` to `convert` when the source is a
CodeMeta V4 mapping. `Cff()` selects CFF 1.2.0, `SoftwareMetadataJson()`
selects the canonical model's version 1, and `DataCiteJson()` uses DataCite
4.6 JSON. For XML, choose a `DataCiteVersion` when constructing `DataCiteXml`.
Reuse the target for conversion, serialization, and validation.

Serializing a CodeMeta result preserves explicit nulls in its extension
properties, including extensions on nested actors.

Pass a `pydantic-codemeta` model directly to `convert()` to convert its
`to_jsonld()` representation. Its V3 or V4 context selects the source
version. An explicit `source_version` must agree with that context.
For a direct upgrade that must preserve the submitted JSON, pass the original
mapping. An upstream model can supply defaults such as a nested actor's type.

For names read from configuration, use two strings, for example
`convert(source_format="codemeta", target="cff", source_data=data)`. This form
accepts the CLI's source names and fixed-version target names. `"datacite"`
selects DataCite JSON. Unknown names and mixed string/typed arguments raise
`ConversionError` before metadata processing. Use the typed form for DataCite XML.

Source validation and target model construction failures raise `ConversionError`.
CFF and DataCite JSON conversion also raise `ConversionError` if the generated
document fails the bundled target schema. A successful conversion can still return warnings
in `result.issues`.

When converting CodeMeta to CFF or DataCite, codemeticulous uses the DOI in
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

Use the collection returned by `validate_collection` for conversion and the
provenance sidecar. It revalidates even an existing collection instance.

The collection contract requires supporting evidence for every populated
`SoftwareMetadata` field and preserves retrieved, inferred, ambiguous,
conflicting, and missing classifications separately from target serialization.
Use `issue_tracker` and `continuous_integration` for development links. Each
accepts one URL string or a list of URL strings, and CodeMeta V3 and V4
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

The `research-software-metadata` skill guides an agent through resolving a
software identifier, collecting evidence for each field, and validating the
export. It records conflicting or missing values for review.

Run the install command from anywhere inside a Git checkout with Git and
codemeticulous available:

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
