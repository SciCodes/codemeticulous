from __future__ import annotations

import json
import os
import stat
import traceback
from collections.abc import Iterator, Mapping
from contextlib import ExitStack
from http.client import HTTPException
from itertools import chain, islice
from pathlib import Path
from typing import Any, TextIO

import click
import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema.protocols import Validator
from pydantic import BaseModel
from referencing.exceptions import Unresolvable

from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.collection import CollectionSummary, FileOutcome, collection_paths
from codemeticulous.codemeta.remote import fetch_record
from codemeticulous.codemeta.models import CodeMetaV2
from codemeticulous.codemeta.terms import VERSIONS, term_findings
from codemeticulous.conversion import ConversionError, ConversionResult
from codemeticulous.convert import convert as convert_metadata
from codemeticulous.datacite.xml import DataCiteXmlParseError, validate_datacite_xml
from codemeticulous.formats import (
    SOURCE_FORMATS,
    CodeMetaVersion,
    DataCiteVersion,
    MetadataFormat,
)
from codemeticulous.provenance import validate_collection
from codemeticulous.serialization import serialize
from codemeticulous.validation import (
    Finding,
    _reject_json_constant,
    cff_validator,
    datacite_json_validator,
    load_cff_document,
    load_json,
    load_profile,
    model_findings,
    schema_finding,
)
from codemeticulous.skills import SKILL_NAMES, install_skill

from codemeticulous.targets import (
    MODEL_TARGETS,
    TARGET_FORMATS,
    TARGETS_BY_VERSION,
    DataCiteJson,
    DataCiteXml,
    Target,
)

_FORMATS_BY_FILENAME = {
    "CITATION.cff": MetadataFormat.CFF,
    "codemeta.json": MetadataFormat.CODEMETA,
    "datacite.json": MetadataFormat.DATACITE_JSON,
    "datacite.xml": MetadataFormat.DATACITE_XML,
}
_INPUT_FORMAT_HELP = (
    "\b\nInput format inference uses these exact filenames (case-sensitive)\n"
    + "\n".join(
        f"  {filename:<15}  {fmt.value}"
        + (" (validate only)" if fmt not in SOURCE_FORMATS.values() else "")
        for filename, fmt in _FORMATS_BY_FILENAME.items()
    )
)
_CODEMETA_INPUT_MODELS: dict[str, type[BaseModel]] = {
    CodeMetaVersion.V2_0.value: CodeMetaV2,
    **{
        version: target.model
        for version, target in TARGETS_BY_VERSION[MetadataFormat.CODEMETA].items()
    },
}


def _format_and_version_help(*, validation: bool = False) -> str:
    versions = {fmt: tuple(targets) for fmt, targets in TARGETS_BY_VERSION.items()}
    if validation:
        versions[MetadataFormat.CODEMETA] = tuple(_CODEMETA_INPUT_MODELS)
    return f"{_INPUT_FORMAT_HELP}\n\n\b\nSupported schema versions\n" + "\n".join(
        f"  {fmt.value:<18}  {', '.join(supported)}"
        for fmt, supported in versions.items()
    )


def _infer_input_format(path: str, option: str) -> MetadataFormat:
    name = Path(path).name
    try:
        return _FORMATS_BY_FILENAME[name]
    except KeyError:
        raise click.UsageError(
            f"Cannot infer the input format from {name!r}. Specify {option}."
        ) from None


def _select_target(
    fmt: MetadataFormat,
    version: str | None,
    *,
    require_version: bool = False,
    version_option: str = "--version",
) -> Target[Any]:
    targets = TARGETS_BY_VERSION[fmt]
    if version is None:
        default = MODEL_TARGETS.get(fmt)
        if default is not None and not require_version:
            return default
        raise click.UsageError(
            f"{version_option} is required for {fmt.value}. "
            f"Supported: {', '.join(targets)}."
        )
    target = targets.get(version)
    if target is None:
        raise click.UsageError(
            f"Unsupported {fmt.value} version: {version}. Supported: {', '.join(targets)}."
        )
    return target


@click.group()
@click.version_option(package_name="codemeticulous", prog_name="codemeticulous")
def cli() -> None:
    """Validate and convert research software metadata."""


@cli.command(
    name="convert",
    epilog=_format_and_version_help(),
)
@click.option(
    "-f",
    "--from",
    "source_format",
    type=click.Choice(SOURCE_FORMATS),
    help="Input metadata format. Overrides filename inference.",
)
@click.option(
    "-t",
    "--to",
    "target_format",
    type=click.Choice(TARGET_FORMATS),
    required=True,
    help="Output metadata format.",
)
@click.option(
    "--source-version",
    type=click.Choice([version.value for version in CodeMetaVersion]),
    help="CodeMeta input version. Defaults to 3.0. Use 2.0 to upgrade to 4.0.",
)
@click.option(
    "--target-version",
    "--version",
    "version",
    help=(
        "Output schema version. CodeMeta-to-CodeMeta defaults to 4.0. "
        "Required for DataCite XML and non-CodeMeta input."
    ),
)
@click.option(
    "-o",
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, readable=False),
    help="Write to FILE. Omit or use '-' for stdout.",
)
@click.option(
    "--conversion-report",
    type=click.Path(dir_okay=False, path_type=Path),
    metavar="FILE",
    help="Write a new JSON report with format versions and transformation details for a direct conversion.",
)
@click.option(
    "--provenance-output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write a new copy of the collected provenance with conversion issues appended.",
)
@click.option("-v", "--verbose", is_flag=True, help="Show exception tracebacks.")
@click.option(
    "--allow-unprovenanced",
    is_flag=True,
    default=False,
    help="Allow direct SoftwareMetadata input without collection provenance.",
)
@click.argument("input_file", type=click.Path(exists=True, dir_okay=False))
def convert_command(
    source_format: str | None,
    source_version: str | None,
    target_format: str,
    version: str | None,
    input_file: str,
    output_path: str | None,
    conversion_report: Path | None,
    provenance_output: Path | None,
    verbose: bool,
    allow_unprovenanced: bool,
) -> None:
    """Convert a metadata file to another format or schema version.

    CodeMeta input defaults to 3.0. When converting CodeMeta to CodeMeta,
    output defaults to 4.0. A 3.0 to 4.0 upgrade preserves compatible source
    properties. Use --target-version 3.0 to export CodeMeta 3.0.
    """

    if source_format is None:
        inferred = _infer_input_format(input_file, "--from")
        source_format = inferred.value
        if source_format not in SOURCE_FORMATS:
            raise click.UsageError(
                f"{inferred.value} is supported for validation only. "
                "For a renamed conversion input, specify --from."
            )
    source = SOURCE_FORMATS[source_format]
    target_kind = TARGET_FORMATS[target_format]
    if (
        conversion_report is not None
        and source is MetadataFormat.COLLECTED_SOFTWARE_METADATA
    ):
        raise click.UsageError(
            "Use --provenance-output for collected-software-metadata input."
        )
    if source_version is not None and source is not MetadataFormat.CODEMETA:
        raise click.UsageError("--source-version requires CodeMeta input.")
    if (
        provenance_output is not None
        and source is not MetadataFormat.COLLECTED_SOFTWARE_METADATA
    ):
        raise click.UsageError(
            "--provenance-output requires collected-software-metadata input."
        )
    if version is None and source is target_kind is MetadataFormat.CODEMETA:
        version = CodeMetaVersion.V4_0.value
    target = _select_target(
        target_kind,
        version,
        require_version=source is not MetadataFormat.CODEMETA,
        version_option="--target-version",
    )
    if source is MetadataFormat.SOFTWARE_METADATA and not allow_unprovenanced:
        raise click.UsageError(
            "Direct software-metadata input requires --allow-unprovenanced; "
            "agent workflows must use collected-software-metadata"
        )

    try:
        sidecar_path = conversion_report or provenance_output
        if (
            sidecar_path is not None
            and output_path not in (None, "-")
            and Path(output_path).resolve() == sidecar_path.resolve()
        ):
            option = (
                "--conversion-report" if conversion_report else "--provenance-output"
            )
            raise click.UsageError(f"--output and {option} must be different files.")
        input_data = _load_json_model_input(Path(input_file))
        if not isinstance(input_data, Mapping):
            raise ConversionError("Source metadata must be an object")
        collection = None
        input_version = CodeMetaVersion(source_version) if source_version else None
        result: ConversionResult[Any]
        if provenance_output is not None:
            collection = validate_collection(input_data)
            result = convert_metadata(
                MetadataFormat.COLLECTED_SOFTWARE_METADATA, target, collection
            )
        else:
            result = convert_metadata(
                source, target, input_data, source_version=input_version
            )
        for issue in result.issues:
            click.echo(f"{issue.path}: {issue.message}", err=True)
        if version is None and target_kind is not MetadataFormat.CFF:
            output_data = result.value.model_dump_json(by_alias=True, exclude_none=True)
        else:
            output_data = serialize(result.value, target)
        sidecar_data = None
        if conversion_report is not None:
            sidecar_data = json.dumps(
                {
                    "source_format": source.value,
                    "source_version": source_version
                    or MODEL_TARGETS[source].version.value,
                    "target_format": target.name,
                    "target_version": target.version.value,
                    "transformations": [
                        step.model_dump(mode="json") for step in result.transformations
                    ],
                },
                ensure_ascii=False,
                allow_nan=False,
                indent=2,
            )
        elif collection is not None:
            updated = collection.with_transformations(*result.transformations)
            sidecar_data = updated.model_dump_json(indent=2)
        protected_input = (
            Path(input_file)
            if source is MetadataFormat.COLLECTED_SOFTWARE_METADATA
            else None
        )
        # Keep the sidecar's inode live until rollback has finished.
        with ExitStack() as open_files, ExitStack() as rollback:
            sidecar = None
            sidecar_stat = None
            if sidecar_path is not None and sidecar_data is not None:
                sidecar = open_files.enter_context(
                    sidecar_path.open("x", encoding="utf-8")
                )
                sidecar_stat = os.fstat(sidecar.fileno())
                rollback.callback(_remove_created_sidecar, sidecar_path, sidecar_stat)
                sidecar.write(sidecar_data)
                sidecar.write("\n")
                sidecar.flush()
            if output_path in (None, "-"):
                click.echo(output_data)
            elif protected_input is not None or sidecar_stat is not None:
                _write_checked_output(
                    protected_input, Path(output_path), output_data, sidecar_stat
                )
            else:
                with click.open_file(output_path, "w") as output_file:
                    output_file.write(output_data)
            if sidecar is not None:
                # Close errors must also trigger rollback.
                sidecar.close()
            rollback.pop_all()
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as exc:
        if verbose:
            traceback.print_exc()
        raise click.ClickException(f"Error during conversion: {exc}") from exc


def _remove_created_sidecar(path: Path, created: os.stat_result) -> None:
    try:
        if os.path.samestat(path.lstat(), created):
            path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        click.echo(f"Could not remove the new sidecar {path}: {exc}", err=True)


def _write_checked_output(
    provenance: Path | None,
    destination: Path,
    document: str,
    sidecar_stat: os.stat_result | None = None,
) -> None:
    # Open without truncation so the identity check and write use the same handle.
    with destination.open("a", encoding="utf-8") as output:
        opened = os.fstat(output.fileno())
        if provenance is not None and os.path.samestat(opened, provenance.stat()):
            raise ConversionError(
                f"--output refers to the provenance input {provenance}. "
                "Choose a different output file."
            )
        if sidecar_stat is not None and os.path.samestat(opened, sidecar_stat):
            raise ConversionError("--output refers to the new sidecar file.")
        if stat.S_ISREG(opened.st_mode):
            output.truncate(0)
        output.write(document)


@cli.command(name="validate", epilog=_format_and_version_help(validation=True))
@click.option(
    "--url",
    "urls",
    multiple=True,
    help="Fetch JSON-LD over HTTP(S) and enable --check-terms.",
)
@click.option(
    "--urls-from",
    type=click.File("r", encoding="utf-8-sig"),
    metavar="FILE",
    help="Read one release URL per line; use - for stdin. Enables --check-terms.",
)
@click.option(
    "--check-terms",
    is_flag=True,
    help="Check property names in saved JSON-LD against the CodeMeta vocabulary. Enabled by --url and --urls-from.",
)
@click.option(
    "--fallback-version",
    type=click.Choice(VERSIONS),
    help="Fallback CodeMeta version for term checks (default 3.0).",
)
@click.option(
    "-f",
    "--format",
    "format_name",
    type=click.Choice(TARGET_FORMATS),
    help="Input metadata format. Overrides filename inference.",
)
@click.option(
    "--version",
    help=(
        "Input schema version. CodeMeta defaults to 3.0. Required for DataCite XML. "
        "With --schema, also check the selected CodeMeta model."
    ),
)
@click.option("-v", "--verbose", is_flag=True, help="Show exception tracebacks.")
@click.option(
    "--schema",
    "schema_path",
    type=click.Path(path_type=Path),
    help="Apply a community JSON Schema to the submitted CodeMeta JSON.",
)
@click.option(
    "--check-input-model",
    is_flag=True,
    help="Also check the selected input model. Requires --schema.",
)
@click.option(
    "--report",
    type=click.Choice(("text", "jsonl")),
    default="text",
    show_default=True,
    help="Output format for validation results.",
)
@click.option(
    "--discover",
    "roots",
    multiple=True,
    type=click.Path(exists=True, file_okay=False, readable=False, path_type=Path),
    help="Find codemeta.json files recursively and select CodeMeta (repeatable).",
)
@click.option(
    "--exclude",
    "excludes",
    multiple=True,
    metavar="GLOB",
    help="Skip matching directories during discovery (repeatable).",
)
@click.option(
    "--limit",
    type=click.IntRange(min=1),
    help="Process at most N input records in input order.",
    metavar="N",
)
@click.option("--summary", is_flag=True, help="Report collection totals and findings.")
@click.argument("input_files", nargs=-1, type=click.Path(readable=False))
def validate(
    limit: int | None,
    urls: tuple[str, ...],
    urls_from: TextIO | None,
    check_terms: bool,
    fallback_version: str | None,
    format_name: str | None,
    input_files: tuple[str, ...],
    version: str | None,
    verbose: bool,
    schema_path: Path | None,
    check_input_model: bool,
    report: str,
    roots: tuple[Path, ...],
    excludes: tuple[str, ...],
    summary: bool,
) -> None:
    """Validate metadata files or check CodeMeta terms in JSON-LD from a URL."""
    check_terms = (
        check_terms
        or bool(urls)
        or urls_from is not None
        or fallback_version is not None
    )
    if check_terms:
        if format_name and TARGET_FORMATS[format_name] is not MetadataFormat.CODEMETA:
            raise click.UsageError("Term checks require CodeMeta.")
        if version or check_input_model:
            raise click.UsageError("Use --fallback-version for CodeMeta term checks.")
        format_name = "codemeta"
    if not input_files and not roots and not urls and urls_from is None:
        raise click.UsageError(
            "Provide an input file, --discover ROOT, --url URL, or --urls-from FILE."
        )
    if format_name is None:
        formats = {_infer_input_format(path, "--format") for path in input_files}
        if roots:
            formats.add(MetadataFormat.CODEMETA)
        if len(formats) > 1:
            raise click.UsageError(
                "Inputs have different inferred formats. Run validate separately "
                "for each format, or specify --format if all inputs share one format."
            )
        fmt = formats.pop()
        format_name = fmt.value
    else:
        fmt = TARGET_FORMATS[format_name]
    xml_version = None
    if fmt is MetadataFormat.CODEMETA:
        input_version = version if version is not None else CodeMetaVersion.V3_0.value
        input_model = _CODEMETA_INPUT_MODELS.get(input_version)
        if input_model is None:
            raise click.UsageError(
                f"Unsupported {fmt.value} version: {input_version}. "
                f"Supported: {', '.join(_CODEMETA_INPUT_MODELS)}."
            )
    else:
        target = _select_target(fmt, version)
        input_version = target.version.value
        input_model = target.model
        if isinstance(target, DataCiteXml):
            xml_version = target.version
    if roots and fmt is not MetadataFormat.CODEMETA:
        raise click.UsageError("--discover requires --format codemeta.")
    if excludes and not roots:
        raise click.UsageError("--exclude requires --discover.")
    if check_input_model and schema_path is None:
        raise click.UsageError("--check-input-model requires --schema.")

    profile_name = None
    validator = None
    if schema_path is not None:
        if fmt is not MetadataFormat.CODEMETA:
            raise click.UsageError("--schema requires --format codemeta.")
        try:
            profile_name, validator = load_profile(schema_path)
        except (OSError, ValueError, SchemaError, Unresolvable, RecursionError) as exc:
            message = exc.message if isinstance(exc, SchemaError) else str(exc)
            raise click.UsageError(f"Invalid schema {schema_path}: {message}") from exc

    totals = CollectionSummary()
    model = None
    if xml_version is None and (
        validator is None or check_input_model or version is not None
    ):
        model = input_model

    def discovery_error(exc: OSError) -> None:
        totals.discovery_errors += 1
        click.echo(f"Discovery error: {exc}", err=True)

    sources = collection_paths(input_files, roots, excludes, discovery_error)

    def manifest_urls() -> Iterator[str]:
        if urls_from is not None:
            try:
                for line in urls_from:
                    if url := line.strip():
                        yield url
            except (OSError, UnicodeError) as exc:
                discovery_error(OSError(f"{urls_from.name}: {exc}"))

    inputs = chain(
        ((p, False) for p in sources), ((u, True) for u in chain(urls, manifest_urls()))
    )
    for input_file, remote in islice(inputs, limit):
        metadata: dict[str, str] = {}
        if check_terms:
            outcome, findings, metadata = _validate_terms(
                input_file, remote, fallback_version or "3.0", validator
            )
        else:
            try:
                outcome, findings = _validate_file(
                    input_file, validator, model, verbose, xml_version
                )
            except Unresolvable as exc:
                raise click.UsageError(
                    f"Cannot apply schema {schema_path}: {exc}"
                ) from exc
        totals.record(outcome, findings)

        if report == "jsonl":
            record = {
                "file": input_file,
                **metadata,
                "result": {"passed": "pass", "incomplete": "incomplete"}.get(
                    outcome, "fail"
                ),
                "findings": findings,
            }
            if profile_name is not None:
                record["profile"] = profile_name
            click.echo(json.dumps(record))
        elif check_terms and metadata:
            click.echo(
                f"{input_file} {outcome} CodeMeta {metadata['version']} ({metadata['version_source']})."
            )
            for finding in findings:
                _print_finding(finding, profile_name)
        elif findings:
            click.echo(f"Failed to validate {input_file}:", err=True)
            for finding in findings:
                _print_finding(finding, profile_name)
        elif profile_name is not None:
            checks = f"profile {profile_name!r}"
            if model is not None:
                checks += f" and the codemeticulous {input_version} input model"
            click.echo(f"{input_file} passed {checks}.")
        elif version is not None:
            click.echo(f"{input_file} is valid {format_name} {version} metadata.")
        else:
            click.echo(f"{input_file} is a valid {format_name} file.")

    if not totals.files and not totals.discovery_errors:
        click.echo("No codemeta.json files found.", err=True)
    if summary:
        _print_summary(totals, report)
    if (
        not totals.files
        or totals.discovery_errors
        or totals.outcomes["passed"] != totals.files
    ):
        raise click.exceptions.Exit(1)


def _validate_terms(
    source: str, remote: bool, fallback: str, validator: Draft202012Validator | None
) -> tuple[FileOutcome, list[Finding], dict[str, str]]:
    try:
        metadata: dict[str, str] = {}
        if remote:
            data, metadata = fetch_record(source)
        else:
            data = json.loads(
                Path(source).read_bytes(), parse_constant=_reject_json_constant
            )
        version, reason, findings = term_findings(data, fallback)
        errors = (
            [schema_finding(e, "community-schema") for e in validator.iter_errors(data)]
            if validator is not None
            else []
        )
        incomplete = any(f.get("keyword") == "unsupported-context" for f in findings)
        outcome: FileOutcome = "passed"
        if incomplete:
            outcome = "incomplete"
            metadata["term_coverage"] = "incomplete"
        if errors:
            outcome = "failed"
        return (
            outcome,
            findings + errors,
            {"version": version, "version_source": reason, **metadata},
        )
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        return (
            (
                "unreadable"
                if isinstance(exc, (OSError, HTTPException))
                else "malformed"
            ),
            [{"check": "input", "pointer": "", "message": str(exc)}],
            {},
        )


def _validate_file(
    path: str,
    validator: Draft202012Validator | None,
    model: type[BaseModel] | None,
    verbose: bool,
    xml_version: DataCiteVersion | None = None,
) -> tuple[FileOutcome, list[Finding]]:
    data: object
    try:
        if xml_version is not None:
            data = Path(path).read_bytes()
        elif model is CitationFileFormat:
            data = load_cff_document(Path(path).read_bytes())
        elif validator is not None:
            data = load_json(Path(path))
        else:
            data = _load_json_model_input(Path(path))
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as exc:
        if verbose:
            traceback.print_exc()
        outcome: FileOutcome = "unreadable" if isinstance(exc, OSError) else "malformed"
        return outcome, [{"check": "input", "pointer": "", "message": str(exc)}]

    findings: list[Finding] = []
    schema_validator: Validator | None
    if model is CitationFileFormat:
        schema_validator = cff_validator()
        check = "cff-schema"
    elif model is DataCiteJson.model:
        schema_validator = datacite_json_validator()
        check = "datacite-schema"
    else:
        schema_validator = validator
        check = "community-schema"
    if schema_validator is not None:
        try:
            findings.extend(
                schema_finding(error, check)
                for error in schema_validator.iter_errors(data)
            )
        except RecursionError:
            findings.append(
                {
                    "check": check,
                    "pointer": "",
                    "message": "Schema evaluation exceeded the recursion limit",
                }
            )
    if xml_version is not None and isinstance(data, bytes):
        try:
            validate_datacite_xml(data, xml_version)
        except DataCiteXmlParseError as exc:
            if verbose:
                traceback.print_exc()
            return "malformed", [{"check": "input", "pointer": "", "message": str(exc)}]
        except ValueError as exc:
            findings.append(
                {"check": "input-model", "pointer": "", "message": str(exc)}
            )
    if model is not None and model not in (CitationFileFormat, DataCiteJson.model):
        findings.extend(model_findings(model, data))
    return ("failed" if findings else "passed"), findings


def _print_summary(totals: CollectionSummary, report: str) -> None:
    record = totals.as_record()
    if report == "jsonl":
        click.echo(json.dumps(record))
        return
    discovery_label = "error" if record["discovery_errors"] == 1 else "errors"
    click.echo(
        f"Collection summary: {record['files']} total, {record['passed']} passed, "
        f"{record['failed']} failed validation, {record['unreadable']} unreadable, "
        f"{record['malformed']} malformed, "
        f"{record['discovery_errors']} discovery {discovery_label}."
    )
    if record.get("incomplete"):
        click.echo(f"Incomplete term checks: {record['incomplete']}")
    if record["top_findings"]:
        click.echo("Validation findings by affected file count:")
        for group in record["top_findings"]:
            label = group["check"]
            if "keyword" in group:
                label += f"/{group['keyword']}"
            click.echo(f"  {label}: {group['files']}")


def _print_finding(
    finding: Finding, profile_name: str | None, indent: str = "  "
) -> None:
    check = finding["check"]
    if check == "community-schema":
        check = f"profile {profile_name!r}"
    if finding.get("severity") == "warning":
        check = f"warning {finding.get('keyword')}"
    pointer = finding["pointer"] or "(root)"
    click.echo(f"{indent}[{check}] {pointer}: {finding['message']}", err=True)
    for detail in finding.get("details", []):
        _print_finding(detail, profile_name, indent + "  ")


@cli.group(name="skill")
def skill_group() -> None:
    """Manage agent skills bundled with codemeticulous."""


@skill_group.command(name="install")
@click.argument("name", type=click.Choice(SKILL_NAMES))
@click.option(
    "--agent",
    type=click.Choice(("codex", "copilot", "claude", "all")),
    default="codex",
    show_default=True,
)
@click.option(
    "--force",
    is_flag=True,
    help="Replace an existing installed copy.",
)
def install_skill_command(
    name: str,
    agent: str,
    force: bool,
) -> None:
    """Install a bundled skill into the current Git repository."""

    try:
        destinations = install_skill(
            name=name,
            agent=agent,
            force=force,
        )
    except (FileExistsError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc

    for destination in destinations:
        click.echo(f"Installed {name} to {destination}")


def _load_json_model_input(path: Path) -> object:
    # Keep accepting YAML under the suffixes recognized by earlier versions.
    return load_json(path, allow_yaml=path.suffix.lower() in {".yaml", ".yml", ".cff"})
