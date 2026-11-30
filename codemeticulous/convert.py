from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, overload

from pydantic import ValidationError

from codemeticulous.codemeta.convert import codemeta_to_software_metadata
from codemeticulous.codemeta.models import CodeMetaV3
from codemeticulous.conversion import ConversionError, ConversionResult
from codemeticulous.formats import SourceFormat
from codemeticulous.models import SoftwareMetadata
from codemeticulous.provenance import CollectedSoftwareMetadata, validate_collection
from codemeticulous.targets import ModelT, Target

SourceData = (
    Mapping[str, object] | CodeMetaV3 | SoftwareMetadata | CollectedSoftwareMetadata
)


def _canonicalize(
    source_format: SourceFormat, source_data: SourceData
) -> ConversionResult[SoftwareMetadata]:
    if source_format is SourceFormat.CODEMETA:
        try:
            if isinstance(source_data, Mapping):
                source_data = CodeMetaV3.model_validate(dict(source_data))
            if not isinstance(source_data, CodeMetaV3):
                raise ConversionError(
                    "codemeta source data must be a mapping or CodeMetaV3"
                )
        except ValidationError as exc:
            raise ConversionError(f"Invalid codemeta source: {exc}") from exc
        return codemeta_to_software_metadata(source_data)

    if source_format is SourceFormat.SOFTWARE_METADATA:
        try:
            if isinstance(source_data, Mapping):
                source_data = SoftwareMetadata.model_validate(dict(source_data))
            if not isinstance(source_data, SoftwareMetadata):
                raise ConversionError(
                    "software-metadata source data must be a mapping or SoftwareMetadata"
                )
        except ValidationError as exc:
            raise ConversionError(f"Invalid software-metadata source: {exc}") from exc
        return ConversionResult(value=source_data)

    if source_format is SourceFormat.COLLECTED_SOFTWARE_METADATA:
        if not isinstance(source_data, (Mapping, CollectedSoftwareMetadata)):
            raise ConversionError(
                "collected-software-metadata source data must be a mapping "
                "or CollectedSoftwareMetadata"
            )
        try:
            collected = validate_collection(source_data)
        except (TypeError, ValueError) as exc:
            raise ConversionError(
                f"Invalid collected-software-metadata source: {exc}"
            ) from exc
        return ConversionResult(value=collected.metadata)

    raise ConversionError(f"Unsupported source format: {source_format}")


@overload
def convert(
    source_format: SourceFormat,
    target: Target[ModelT],
    source_data: Mapping[str, object],
) -> ConversionResult[ModelT]: ...


@overload
def convert(
    source_format: Literal[SourceFormat.CODEMETA],
    target: Target[ModelT],
    source_data: CodeMetaV3,
) -> ConversionResult[ModelT]: ...


@overload
def convert(
    source_format: Literal[SourceFormat.SOFTWARE_METADATA],
    target: Target[ModelT],
    source_data: SoftwareMetadata,
) -> ConversionResult[ModelT]: ...


@overload
def convert(
    source_format: Literal[SourceFormat.COLLECTED_SOFTWARE_METADATA],
    target: Target[ModelT],
    source_data: CollectedSoftwareMetadata,
) -> ConversionResult[ModelT]: ...


def convert(
    source_format: SourceFormat, target: Target[ModelT], source_data: SourceData
) -> ConversionResult[ModelT]:
    """Convert source metadata to the model associated with a typed target."""
    if not isinstance(target, Target):
        raise ConversionError("target must be a Target")
    canonical = _canonicalize(source_format, source_data)
    outbound = target._convert(canonical.value)
    return ConversionResult(
        value=outbound.value, issues=canonical.issues + outbound.issues
    )


__all__ = ["convert"]
