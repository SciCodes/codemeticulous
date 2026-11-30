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

CodeMeta 3.0 is the supported input format for conversion. Conversions return
a `ConversionResult` with a target model in `value` and ordered `issues` that
describe non-fatal information loss.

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
well. See [Community validation profiles][community-validation] for a sample
schema, supported formats, and exit codes.

[community-validation]: https://github.com/SciCodes/codemeticulous/blob/main/docs/community-validation.md

`--discover ROOT` recursively finds `codemeta.json` files. Repeat
`--exclude GLOB` to skip matching directory subtrees. `--summary` reports
collection totals and ranks validation findings by affected file count.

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
