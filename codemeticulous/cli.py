from __future__ import annotations

import json
import os
import stat
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import click
import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel
from referencing.exceptions import Unresolvable

from codemeticulous.cff.models import CitationFileFormat
from codemeticulous.collection import CollectionSummary, FileOutcome, collection_paths
from codemeticulous.conversion import ConversionError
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
    cff_validator,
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
    CodeMetaJsonV4,
    DataCiteXml,
    Target,
)


def _parse_target(fmt: MetadataFormat, version: str | None) -> Target[Any]:
    if fmt is MetadataFormat.DATACITE_XML:
        if version is None:
            raise ConversionError("--version is required for DataCite XML validation.")
        try:
            return DataCiteXml(DataCiteVersion(version))
        except ValueError as exc:
            choices = ", ".join(item.value for item in DataCiteVersion)
            raise ConversionError(
                f"Unsupported {fmt.value} version: {version}. Supported: {choices}"
            ) from exc

    target = MODEL_TARGETS[fmt]
    if fmt is MetadataFormat.CODEMETA and version == CodeMetaVersion.V4_0.value:
        return CodeMetaJsonV4()
    if version is not None and version != target.version.value:
        choices = (
            ", ".join(item.value for item in CodeMetaVersion)
            if fmt is MetadataFormat.CODEMETA
            else target.version.value
        )
        raise ConversionError(
            f"Unsupported {fmt.value} version: {version}. Supported: {choices}"
        )
    return target


@click.group()
def cli() -> None:
    pass


@cli.command(name="convert")
@click.option(
    "-f", "--from", "source_format", type=click.Choice(SOURCE_FORMATS), required=True
)
@click.option(
    "-t", "--to", "target_format", type=click.Choice(TARGET_FORMATS), required=True
)
@click.option(
    "--source-version",
    type=click.Choice([version.value for version in CodeMetaVersion]),
    help="CodeMeta input version. Defaults to 3.0.",
)
@click.option("--version", help="Exact target schema version.")
@click.option(
    "-o", "--output", "output_path", type=click.Path(dir_okay=False, readable=False)
)
@click.option(
    "--provenance-output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write a new copy of the collected provenance with conversion issues appended.",
)
@click.option("-v", "--verbose", is_flag=True, default=False)
@click.option(
    "--allow-unprovenanced",
    is_flag=True,
    default=False,
    help="Allow direct SoftwareMetadata input without collection provenance.",
)
@click.argument("input_file", type=click.Path(exists=True, dir_okay=False))
def convert_command(
    source_format: str,
    source_version: str | None,
    target_format: str,
    version: str | None,
    input_file: str,
    output_path: str | None,
    provenance_output: Path | None,
    verbose: bool,
    allow_unprovenanced: bool,
) -> None:
    """Convert INPUT_FILE to an explicitly versioned target."""

    source = SOURCE_FORMATS[source_format]
    target_kind = TARGET_FORMATS[target_format]
    if source_version is not None and source is not MetadataFormat.CODEMETA:
        raise click.UsageError("--source-version requires CodeMeta input.")
    if (
        provenance_output is not None
        and source is not MetadataFormat.COLLECTED_SOFTWARE_METADATA
    ):
        raise click.UsageError(
            "--provenance-output requires collected-software-metadata input."
        )
    # Only the original short option spellings enable unversioned output.
    legacy = (
        version is None
        and source_format == "codemeta"
        and target_kind is not MetadataFormat.DATACITE_XML
        and target_format == target_kind.value.removesuffix(".json")
    )
    if version is None and not legacy:
        raise click.UsageError("--version is required for this conversion.")

    try:
        if (
            provenance_output is not None
            and output_path not in (None, "-")
            and Path(output_path).resolve() == provenance_output.resolve()
        ):
            raise click.UsageError(
                "--output and --provenance-output must be different files."
            )
        target = _parse_target(target_kind, version)
        if source is MetadataFormat.SOFTWARE_METADATA and not allow_unprovenanced:
            raise ConversionError(
                "Direct software-metadata input requires --allow-unprovenanced; "
                "agent workflows must use collected-software-metadata"
            )
        input_data = load_file_autodetect(input_file)
        if not isinstance(input_data, Mapping):
            raise ConversionError("Source metadata must be an object")
        collection = None
        if provenance_output is not None:
            collection = validate_collection(input_data)
            result = convert_metadata(
                MetadataFormat.COLLECTED_SOFTWARE_METADATA, target, collection
            )
        else:
            result = convert_metadata(
                source,
                target,
                input_data,
                source_version=(
                    CodeMetaVersion(source_version)
                    if source_version is not None
                    else None
                ),
            )
        for issue in result.issues:
            click.echo(f"{issue.path}: {issue.message}", err=True)
        output_data = (
            _dump_legacy(result.value) if legacy else serialize(result.value, target)
        )
        sidecar_stat = None
        if provenance_output is not None and collection is not None:
            updated = collection.with_transformations(*result.transformations)
            sidecar_data = updated.model_dump_json(indent=2)
            with provenance_output.open("x", encoding="utf-8") as sidecar:
                sidecar_stat = os.fstat(sidecar.fileno())
                sidecar.write(sidecar_data)
                sidecar.write("\n")
        if output_path is None:
            click.echo(output_data)
        elif (
            source is MetadataFormat.COLLECTED_SOFTWARE_METADATA and output_path != "-"
        ):
            _write_collected_output(
                Path(input_file), Path(output_path), output_data, sidecar_stat
            )
        else:
            with click.open_file(output_path, "w") as output_file:
                output_file.write(output_data)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        if verbose:
            traceback.print_exc()
        raise click.ClickException(f"Error during conversion: {exc}") from exc


def _write_collected_output(
    provenance: Path,
    destination: Path,
    document: str,
    sidecar_stat: os.stat_result | None = None,
) -> None:
    # Open without truncation so the identity check and write use the same handle.
    with destination.open("a", encoding="utf-8") as output:
        opened = os.fstat(output.fileno())
        if os.path.samestat(opened, provenance.stat()):
            raise ConversionError(
                f"--output refers to the provenance input {provenance}. "
                "Choose a different output file."
            )
        if sidecar_stat is not None and os.path.samestat(opened, sidecar_stat):
            raise ConversionError("--output refers to the new provenance file.")
        if stat.S_ISREG(opened.st_mode):
            output.truncate(0)
        output.write(document)


@cli.command(name="validate")
@click.option(
    "-f",
    "--format",
    "format_name",
    type=click.Choice(TARGET_FORMATS),
    required=True,
)
@click.option(
    "--version",
    help="Exact schema version. CodeMeta defaults to 3.0. Required for DataCite XML.",
)
@click.option("-v", "--verbose", is_flag=True, default=False)
@click.option(
    "--schema",
    "schema_path",
    type=click.Path(path_type=Path),
    help="Apply a community JSON Schema to the submitted CodeMeta JSON.",
)
@click.option(
    "--check-input-model",
    is_flag=True,
    help="Also check the Codemeticulous input model when using a schema.",
)
@click.option(
    "--report",
    type=click.Choice(("text", "jsonl")),
    default="text",
    help="Output format for validation results.",
)
@click.option(
    "--discover",
    "roots",
    multiple=True,
    type=click.Path(exists=True, file_okay=False, readable=False, path_type=Path),
    help="Find codemeta.json files recursively under this directory (repeatable).",
)
@click.option(
    "--exclude",
    "excludes",
    multiple=True,
    metavar="GLOB",
    help="Skip matching directories during discovery (repeatable).",
)
@click.option("--summary", is_flag=True, help="Report collection totals and findings.")
@click.argument("input_files", nargs=-1, type=click.Path(readable=False))
def validate(
    format_name: str,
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
    """Validate one or more metadata files."""
    if not input_files and not roots:
        raise click.UsageError("Provide an input file or --discover ROOT.")
    fmt = TARGET_FORMATS[format_name]
    try:
        target = _parse_target(fmt, version)
    except ConversionError as exc:
        raise click.UsageError(str(exc)) from exc
    xml_version = target.version if isinstance(target, DataCiteXml) else None
    if roots and fmt is not MetadataFormat.CODEMETA:
        raise click.UsageError("--discover requires --format codemeta.")
    if excludes and not roots:
        raise click.UsageError("--exclude requires --discover.")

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
    if xml_version is None and (validator is None or check_input_model):
        model = target.model

    def discovery_error(exc: OSError) -> None:
        totals.discovery_errors += 1
        click.echo(f"Discovery error: {exc}", err=True)

    for input_file in collection_paths(input_files, roots, excludes, discovery_error):
        try:
            outcome, findings = _validate_file(
                input_file, validator, model, verbose, xml_version
            )
        except Unresolvable as exc:
            raise click.UsageError(f"Cannot apply schema {schema_path}: {exc}") from exc
        totals.record(outcome, findings)

        if report == "jsonl":
            record = {
                "file": input_file,
                "result": "fail" if findings else "pass",
                "findings": findings,
            }
            if profile_name is not None:
                record["profile"] = profile_name
            click.echo(json.dumps(record))
        elif findings:
            click.echo(f"Failed to validate {input_file}:", err=True)
            for finding in findings:
                _print_finding(finding, profile_name)
        elif profile_name is not None:
            checks = f"profile {profile_name!r}"
            if check_input_model:
                checks += f" and the Codemeticulous {target.version.value} input model"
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
            data = load_file_autodetect(path)
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as exc:
        if verbose:
            traceback.print_exc()
        outcome: FileOutcome = "unreadable" if isinstance(exc, OSError) else "malformed"
        return outcome, [{"check": "input", "pointer": "", "message": str(exc)}]

    findings: list[Finding] = []
    schema_validator = cff_validator() if model is CitationFileFormat else validator
    if schema_validator is not None:
        check = "cff-schema" if model is CitationFileFormat else "community-schema"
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
    if model is not None and model is not CitationFileFormat:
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
    pointer = finding["pointer"] or "(root)"
    click.echo(f"{indent}[{check}] {pointer}: {finding['message']}", err=True)
    for detail in finding.get("details", []):
        _print_finding(detail, profile_name, indent + "  ")


def _dump_legacy(data: BaseModel) -> str:
    if isinstance(data, CitationFileFormat):
        return data.yaml()
    return data.model_dump_json(by_alias=True, exclude_none=True)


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


def load_file_autodetect(file_path: str) -> object:
    _, ext = os.path.splitext(file_path)
    if ext.lower() == ".json":
        return load_json(Path(file_path))
    if ext.lower() in {".yaml", ".yml", ".cff"}:
        with open(file_path, encoding="utf-8-sig") as file:
            return yaml.safe_load(file)
    raise ValueError(f"Unsupported file extension: {ext}.")
