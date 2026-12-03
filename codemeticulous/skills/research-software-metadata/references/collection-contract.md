# Structured collection contract

Use `codemeticulous.CollectedSoftwareMetadata` as the boundary between agentic
collection and deterministic outbound conversion. Obtain its provider-neutral
JSON Schema with `collection_json_schema()` and validate provider output with
`validate_collection()`.

The contract contains:

- `sources`: unique retrieved source references with URI, kind, retrieval time,
  and optional media type, object version, and content hash;
- `metadata`: canonical `SoftwareMetadata` selected from the evidence;
- `fields`: one collection record per populated or explicitly missing canonical
  field;
- `requested_identifier`: the original identifier when one was supplied.

Each field uses a canonical path such as `title`, `publisher.name`, or
`creators[0].identifiers[0]`. Evidence records a normalized candidate value,
its source ID, whether it was retrieved or inferred, and an optional source
selector and raw value. Inferred evidence requires reasoning. Retain every
candidate. For a retrieved or inferred field, each candidate's normalized
value must agree with the canonical value. You may omit `selected_evidence` when there is one candidate
or all agree. At least one candidate must support the stated acquisition method.
An unresolved disagreement is ambiguous: leave the canonical field unpopulated.
For a resolved disagreement, use `conflicting`, give the zero-based index in
`selected_evidence`, and explain the choice in `authority_rule`.

The validator rejects unknown source IDs, duplicate sources or field paths,
invalid selections, selected evidence that differs from `SoftwareMetadata`,
populated fields marked missing, and populated canonical values without
supporting evidence.
Object evidence may omit default-valued members or state their defaults
explicitly, such as a null identifier scheme or an empty list of given names.

Record development links in `issue_tracker` and `continuous_integration`.
Use `unmapped_properties` for original JSON values without a complete
typed representation. Provide evidence at the path `unmapped_properties`
for the entire dictionary. Source property names inside it may contain
punctuation that canonical field paths reserve.

```python
from codemeticulous import (
    CodeMetaJson,
    MetadataFormat,
    collection_json_schema,
    convert,
    validate_collection,
)

schema = collection_json_schema()
collected = validate_collection(provider_output)

result = convert(
    MetadataFormat.COLLECTED_SOFTWARE_METADATA,
    CodeMetaJson(),
    collected,
)
provenance = collected.with_transformations(*result.transformations)
```

Save the augmented collection as `provenance.json` alongside the target
artifact, or retain it as an execution result. With the CLI, use
`--provenance-output` to write the augmented collection to a new path.
Transformation records explain target omissions and coercions while the
collection retains their canonical values and source evidence.
Agent workflows must pass the complete collection to
conversion so contract validation cannot be bypassed.
Direct `software-metadata` input remains available for trusted non-agent
library callers.
