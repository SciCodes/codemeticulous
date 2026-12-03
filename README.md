# codemeticulous

codemeticulous is a Python library for validating and translating research
software metadata. It provides typed models for CodeMeta, Citation File Format
(CFF), and DataCite. Ambiguous or conflicting data and differences between
formats can lead to lossy conversions. The library reports the problems it
detects and can preserve source data and transformation details for review.

The included reference CLI works with individual metadata files and collections.

## Install

Requires Python 3.11 or newer.

```sh
python -m pip install codemeticulous
```

## Convert a record in Python

Sam verified that the results for the fictional RiverGrid release could be
reproduced. The CodeMeta record credits Sam with the CRediT role `Validation`.

```python
from codemeticulous import DataCiteJson, MetadataFormat, convert

record = {
    "@context": "https://w3id.org/codemeta/3.0",
    "@type": "SoftwareSourceCode",
    "name": "RiverGrid",
    "identifier": "10.1234/example",
    "datePublished": "2025-04-02",
    "publisher": {"@type": "Organization", "name": "Example Archive"},
    "author": {"@type": "Person", "name": "Ada Example"},
    "contributor": {
        "@type": "Role",
        "roleName": "Validation",
        "author": {"@type": "Person", "name": "Sam Example"},
    },
}

result = convert(MetadataFormat.CODEMETA, DataCiteJson(), record)
export = next(
    step for step in result.transformations if step.target_format == "datacite.json"
)

print(result.value.contributors[0].contributorType.value)  # Other
print(export.source_data["contributors"][0]["roles"][0])  # Validation
```

DataCite uses a fixed list of contributor types, so the export credits Sam
as `Other`. The export step in `result.transformations` reports the mapping
and keeps the original role in `source_data`. See the [Python and provenance
guide][api] for models, validation, and collecting evidence.

## Reference CLI

### Validate a release or collection

```sh
codemeticulous validate --version 3.0 codemeta.json
codemeticulous validate --version 4.0 --schema repository.schema.json \
  --discover records --summary
```

The second command finds `codemeta.json` files recursively under `records/`,
checks them against the CodeMeta V4 model and `repository.schema.json`, and
prints collection totals. Each validation command checks files of one format.
The CLI infers that format from the exact filenames `codemeta.json`,
`CITATION.cff`, `datacite.json`, and `datacite.xml`. Use `--format` for other
filenames. `--version` selects the schema version for that format.

See [community validation profiles][profiles] for the schema and report options.

### Export a record or upgrade CodeMeta

Convert a CodeMeta V3 file from the shell. `--to` selects the target format,
and `--conversion-report` saves the findings and source data.

```sh
codemeticulous convert --to datacite.json --output datacite.json \
  --conversion-report conversion-report.json codemeta.json
```

The CLI exports CodeMeta V3 or V4 to CFF 1.2.0, DataCite JSON 4.6, or DataCite
XML 4.5–4.7. CodeMeta V2 and V3 can upgrade directly to V4.

The CLI defaults to V3 for CodeMeta input and V4 for CodeMeta-to-CodeMeta
output. Use `--from` to specify the input format, `--source-version` to select
the CodeMeta input schema, and `--target-version` to select the output schema.

The [CLI guide][cli] has recipes for citation files and DOI deposits. A
[Docker image][docker] is available for stable releases.

## Development

Run `uv sync --group dev` and `make check` from a checkout. Packaging and
publishing are covered in the [release guide][release].

## How to cite

If you use codemeticulous in your work, please cite the release you used. The
project’s [CITATION.cff][cite] provides the author, title, and version.

[docker]: https://github.com/SciCodes/codemeticulous/blob/main/docs/cli.md#run-with-docker
[cite]: https://github.com/SciCodes/codemeticulous/blob/main/CITATION.cff
[cli]: https://github.com/SciCodes/codemeticulous/blob/main/docs/cli.md
[profiles]: https://github.com/SciCodes/codemeticulous/blob/main/docs/community-validation.md
[api]: https://github.com/SciCodes/codemeticulous/blob/main/docs/python-api.md
[release]: https://github.com/SciCodes/codemeticulous/blob/main/docs/releasing.md

## License

codemeticulous is licensed under the
[GNU General Public License](https://spdx.org/licenses/GPL-3.0-or-later.html), version 3
or any later version (`GPL-3.0-or-later`).
