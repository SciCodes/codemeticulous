from __future__ import annotations

import json
import os
import traceback
from pathlib import Path

import click
import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel
from referencing.exceptions import Unresolvable

from codemeticulous.collection import CollectionSummary, FileOutcome, collection_paths
from codemeticulous.convert import (
    TARGETS,
    VALIDATION_MODELS,
    convert as convert_metadata,
)
from codemeticulous.conversion import ConversionError
from codemeticulous.validation import (
    Finding,
    load_json,
    load_profile,
    model_findings,
    schema_finding,
)


@click.group()
def cli() -> None:
    pass


@cli.command(name="convert")
@click.option(
    "-f", "--from", "source_format", type=click.Choice(("codemeta",)), required=True
)
@click.option("-t", "--to", "target_format", type=click.Choice(TARGETS), required=True)
@click.option("-o", "--output", "output_file", type=click.File("w"), default=None)
@click.option("-v", "--verbose", is_flag=True, default=False)
@click.argument("input_file", type=click.Path(exists=True))
def convert_command(
    source_format: str, target_format: str, input_file, output_file, verbose: bool
) -> None:
    try:
        input_data = load_file_autodetect(input_file)
        result = convert_metadata(source_format, target_format, input_data)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        if verbose:
            traceback.print_exc()
        raise click.ClickException(f"Error during conversion: {exc}") from exc

    for issue in result.issues:
        click.echo(f"{issue.path}: {issue.message}", err=True)
    try:
        output_data = dump_data(result.value, target_format)
    except (ConversionError, ValueError) as exc:
        if verbose:
            traceback.print_exc()
        raise click.ClickException(f"Error during serialization: {exc}") from exc
    if output_file:
        output_file.write(output_data)
    else:
        click.echo(output_data)


@cli.command(name="validate")
@click.option(
    "-f",
    "--format",
    "format_name",
    type=click.Choice(tuple(VALIDATION_MODELS)),
    required=True,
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
    if roots and format_name != "codemeta":
        raise click.UsageError("--discover requires --format codemeta.")
    if excludes and not roots:
        raise click.UsageError("--exclude requires --discover.")

    profile_name = None
    validator = None
    if schema_path is not None:
        if format_name != "codemeta":
            raise click.UsageError("--schema requires --format codemeta.")
        try:
            profile_name, validator = load_profile(schema_path)
        except (OSError, ValueError, SchemaError, Unresolvable, RecursionError) as exc:
            message = exc.message if isinstance(exc, SchemaError) else str(exc)
            raise click.UsageError(f"Invalid schema {schema_path}: {message}") from exc

    totals = CollectionSummary()
    model = (
        VALIDATION_MODELS[format_name]
        if validator is None or check_input_model
        else None
    )

    def discovery_error(exc: OSError) -> None:
        totals.discovery_errors += 1
        click.echo(f"Discovery error: {exc}", err=True)

    for input_file in collection_paths(input_files, roots, excludes, discovery_error):
        try:
            outcome, findings = _validate_file(input_file, validator, model, verbose)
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
                checks += " and the Codemeticulous 3.0 input model"
            click.echo(f"{input_file} passed {checks}.")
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
) -> tuple[FileOutcome, list[Finding]]:
    try:
        data = (
            load_json(Path(path))
            if validator is not None
            else load_file_autodetect(path)
        )
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as exc:
        if verbose:
            traceback.print_exc()
        outcome = "unreadable" if isinstance(exc, OSError) else "malformed"
        return outcome, [{"check": "input", "pointer": "", "message": str(exc)}]

    findings: list[Finding] = []
    if validator is not None:
        try:
            findings.extend(
                schema_finding(error) for error in validator.iter_errors(data)
            )
        except RecursionError:
            findings.append(
                {
                    "check": "community-schema",
                    "pointer": "",
                    "message": "Schema evaluation exceeded the recursion limit",
                }
            )
    if model is not None:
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


def dump_data(data: BaseModel, target_format: str) -> str:
    if target_format == "cff":
        return data.yaml()
    return data.model_dump_json(by_alias=True, exclude_none=True)


def load_file_autodetect(file_path: str) -> object:
    _, ext = os.path.splitext(file_path)
    if ext.lower() == ".json":
        return load_json(Path(file_path))
    if ext.lower() in {".yaml", ".yml", ".cff"}:
        with open(file_path, encoding="utf-8") as file:
            return yaml.safe_load(file)
    raise ValueError(f"Unsupported file extension: {ext}.")
