# codemeticulous

codemeticulous is a Python library for validating and translating research
software metadata. It provides typed models for CodeMeta, Citation File Format
(CFF), and DataCite, and a shared model for converting CodeMeta records to
CFF or DataCite. When a conversion changes or omits metadata, the library can
report the affected fields and retain source values for review.

The reference CLI works with individual metadata files and collections.
Stable releases also provide a [Docker image][docker].

You can also access codemeticulous from an AI agent that is compatible with agent skills via the bundled
[research-software-metadata agent skill](#use-the-agent-skill).

## Install

Requires Python 3.11 or newer.

```sh
python -m pip install codemeticulous
```

## Convert a record in Python

Sam reproduced the results of an ensemble of simulations for the fictional
RiverGrid release. The CodeMeta record credits Sam with the CRediT role
`Validation`.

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
codemeticulous validate --version 4.0 codemeta.json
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

Export the project's CodeMeta V4 record to DataCite JSON 4.6 and validate the
result. The conversion report records any fields changed or omitted during export.

```sh
mkdir -p build
codemeticulous convert --source-version 4.0 --to datacite.json --output build/datacite.json \
  --conversion-report build/conversion-report.json codemeta.json
codemeticulous validate build/datacite.json
```

The CLI exports CodeMeta V3 or V4 to CFF 1.2.0, DataCite JSON 4.6, or DataCite
XML 4.5–4.7. CodeMeta V2 and V3 can upgrade directly to V4.

The CLI defaults to V3 for CodeMeta input and V4 for CodeMeta-to-CodeMeta
output. Use `--from` to specify the input format, `--source-version` to select
the CodeMeta input schema, and `--target-version` to select the output schema.

The [CLI guide][cli] has recipes for citation files and DOI deposits.

## Use the agent skill

From the Git checkout where you use Codex, GitHub Copilot, or Claude Code,
install the skill for those agents:

```sh
codemeticulous skill install research-software-metadata --agent all  # installs into .claude/skills and .agents/skills
```

For example, ask your agent: “Generate CodeMeta 4.0 metadata for
https://github.com/SciCodes/codemeticulous and show the evidence for each
author.” The agent collects the evidence, uses codemeticulous to convert and
validate the record, and saves `provenance.json` alongside the output.
See the [agent skill guide][skill] for per-agent installation options.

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
[skill]: https://github.com/SciCodes/codemeticulous/blob/main/docs/python-api.md#agent-skill
[release]: https://github.com/SciCodes/codemeticulous/blob/main/docs/releasing.md

## License

codemeticulous is licensed under the
[GNU General Public License](https://spdx.org/licenses/GPL-3.0-or-later.html), version 3
or any later version (`GPL-3.0-or-later`).
