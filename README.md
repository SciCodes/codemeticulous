# codemeticulous

`codemeticulous` validates and converts software metadata with Pydantic v2.
The neutral `SoftwareMetadata` model is the hub for the currently supported
outbound graph:

```text
codemeta -> software-metadata
         -> codemeta
         -> cff
         -> datacite
```

CodeMeta v3 is the only supported input format. CFF and DataCite ingestion is
deferred. Conversions return a `ConversionResult`; its `value` is the target
model and its ordered `issues` describe non-fatal information loss.

## Installation

```bash
pip install codemeticulous
```

For development, install with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group dev
```

## Python API

```python
from codemeticulous import convert

result = convert(
    "codemeta",
    "cff",
    {
        "@type": "SoftwareSourceCode",
        "name": "My Tool",
        "author": {"@type": "Person", "name": "Example Author"},
    },
)

print(result.value)
for issue in result.issues:
    print(issue.path, issue.message)
```

Input validation and target construction failures raise `ConversionError`.
Issues are warnings: they do not make a successful conversion fail.

## Command line

```bash
codemeticulous convert --from codemeta --to cff codemeta.json > CITATION.cff
codemeticulous validate --format cff CITATION.cff
```

Conversion issues are printed to stderr while the target document is printed
to stdout. Invalid input, unsupported directions, validation failures, and
serialization failures exit nonzero. `validate` is independent of conversion
and supports format-specific validation for CodeMeta, CFF, and DataCite.

To apply a community JSON Schema to one or more CodeMeta files:

```bash
codemeticulous validate --format codemeta \
  --schema repository.schema.json --discover records \
  --exclude vendor --report jsonl --summary
```

Add `--check-input-model` to run the Codemeticulous 3.0 input-model check as
well. See [Community validation profiles](docs/community-validation.md) for a
sample schema, supported formats, and exit codes.

`--discover ROOT` recursively finds `codemeta.json` files. Repeat
`--exclude GLOB` to skip matching directory subtrees. `--summary` reports
collection totals and ranks validation findings by affected file count.

## Tests

```bash
uv run python -m pytest -q
```
