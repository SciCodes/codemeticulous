from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, Protocol, cast, overload, runtime_checkable

from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python
from pydantic_codemeta import CODEMETA_V3_CONTEXT  # type: ignore[import-untyped]

from codemeticulous.codemeta.convert import codemeta_to_software_metadata
from codemeticulous.codemeta.migrate import migrate_codemeta_to_v4
from codemeticulous.codemeta.models import CODEMETA_V4_CONTEXT, CodeMetaV3, CodeMetaV4
from codemeticulous.conversion import ConversionError, ConversionResult, Transformation
from codemeticulous.formats import (
    SOURCE_FORMATS,
    CodeMetaVersion,
    InputFormat,
    MetadataFormat,
    SoftwareMetadataVersion,
)
from codemeticulous.models import SoftwareMetadata
from codemeticulous.provenance import CollectedSoftwareMetadata, validate_collection
from codemeticulous.targets import (
    MODEL_TARGETS,
    TARGET_FORMATS,
    CodeMetaJsonV4,
    ModelT,
    Target,
)


@runtime_checkable
class _CodeMetaInput(Protocol):
    """JSON-LD interface provided by upstream CodeMeta models."""

    @property
    def context(self) -> object: ...

    def to_jsonld(self) -> dict[str, object]: ...


SourceData = (
    Mapping[str, object]
    | CodeMetaV3
    | CodeMetaV4
    | _CodeMetaInput
    | SoftwareMetadata
    | CollectedSoftwareMetadata
)


def _direct_codemeta_upgrade(
    source_format: MetadataFormat,
    target: Target[ModelT],
    source_data: SourceData,
    source_version: CodeMetaVersion | None,
) -> ConversionResult[ModelT] | None:
    if source_version is CodeMetaVersion.V2_0:
        if source_format is not MetadataFormat.CODEMETA or not isinstance(
            target, CodeMetaJsonV4
        ):
            raise ConversionError(
                "CodeMeta 2.0 input is supported for upgrades to 4.0."
            )
        if not isinstance(source_data, Mapping):
            raise ConversionError("CodeMeta 2.0 source data must be a mapping.")
    if (
        source_format is not MetadataFormat.CODEMETA
        or not isinstance(target, CodeMetaJsonV4)
        or source_version is CodeMetaVersion.V4_0
    ):
        return None
    if isinstance(source_data, CodeMetaV3):
        source_data = source_data.model_dump(
            mode="json", by_alias=True, exclude_unset=True, serialize_as_any=True
        )
    if not isinstance(source_data, Mapping):
        raise ConversionError("codemeta source data must be a mapping or CodeMetaV3")
    result = migrate_codemeta_to_v4(
        source_data, source_version or CodeMetaVersion.V3_0
    )
    # CodeMetaJsonV4 binds the target's model type to CodeMetaV4.
    return cast(ConversionResult[ModelT], result)


def _canonicalize(
    source_format: MetadataFormat,
    source_data: SourceData,
    source_version: CodeMetaVersion | None,
) -> ConversionResult[SoftwareMetadata]:
    if source_format is MetadataFormat.CODEMETA:
        try:
            model: type[CodeMetaV3] | type[CodeMetaV4] = CodeMetaV3
            if source_version is CodeMetaVersion.V4_0:
                model = CodeMetaV4
            submitted = dict(source_data) if isinstance(source_data, Mapping) else None
            if submitted is not None:
                source_data = model.model_validate(submitted)
            if not isinstance(source_data, model):
                raise ConversionError(
                    f"codemeta source data must be a mapping or {model.__name__}"
                )
            return codemeta_to_software_metadata(
                source_data, source_properties=submitted
            )
        except ValidationError as exc:
            raise ConversionError(f"Invalid codemeta source: {exc}") from exc

    if source_version is not None:
        raise ConversionError("A source schema version requires CodeMeta input.")

    if source_format is MetadataFormat.SOFTWARE_METADATA:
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

    if source_format is MetadataFormat.COLLECTED_SOFTWARE_METADATA:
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
    source_format: str,
    target: str,
    source_data: SourceData,
    *,
    source_version: CodeMetaVersion | None = None,
) -> ConversionResult[BaseModel]: ...


@overload
def convert(
    source_format: InputFormat,
    target: Target[ModelT],
    source_data: Mapping[str, object],
    *,
    source_version: CodeMetaVersion | None = None,
) -> ConversionResult[ModelT]: ...


@overload
def convert(
    source_format: Literal[MetadataFormat.CODEMETA],
    target: Target[ModelT],
    source_data: CodeMetaV3 | CodeMetaV4 | _CodeMetaInput,
    *,
    source_version: CodeMetaVersion | None = None,
) -> ConversionResult[ModelT]: ...


@overload
def convert(
    source_format: Literal[MetadataFormat.SOFTWARE_METADATA],
    target: Target[ModelT],
    source_data: SoftwareMetadata,
) -> ConversionResult[ModelT]: ...


@overload
def convert(
    source_format: Literal[MetadataFormat.COLLECTED_SOFTWARE_METADATA],
    target: Target[ModelT],
    source_data: CollectedSoftwareMetadata,
) -> ConversionResult[ModelT]: ...


def convert(
    source_format: MetadataFormat | str,
    target: Target[ModelT] | str,
    source_data: SourceData,
    *,
    source_version: CodeMetaVersion | None = None,
) -> ConversionResult[ModelT] | ConversionResult[BaseModel]:
    """Convert metadata using two format names or a MetadataFormat and typed target."""
    if isinstance(source_format, str) and isinstance(target, str):
        try:
            source_format = SOURCE_FORMATS[source_format]
        except KeyError as exc:
            raise ConversionError(
                f"Unsupported source format: {source_format!r}"
            ) from exc
        try:
            target_kind = TARGET_FORMATS[target]
        except KeyError as exc:
            raise ConversionError(f"Unsupported target format: {target!r}") from exc
        if target_kind is MetadataFormat.DATACITE_XML:
            raise ConversionError(
                "DataCite XML requires a versioned DataCiteXml target and a MetadataFormat."
            )
        target = MODEL_TARGETS[target_kind]
    elif not isinstance(source_format, MetadataFormat) or not isinstance(
        target, Target
    ):
        raise ConversionError("Pass two format names or a MetadataFormat and a Target.")
    if source_version is not None and not isinstance(source_version, CodeMetaVersion):
        raise ConversionError("CodeMeta source version must be a CodeMetaVersion.")
    if source_format is MetadataFormat.CODEMETA and isinstance(
        source_data, _CodeMetaInput
    ):
        context = source_data.context
        if context == CODEMETA_V3_CONTEXT:
            model_version = CodeMetaVersion.V3_0
        elif context == CODEMETA_V4_CONTEXT:
            model_version = CodeMetaVersion.V4_0
        else:
            raise ConversionError("CodeMeta model input requires a 3.0 or 4.0 context.")
        if source_version is not None and source_version is not model_version:
            raise ConversionError(
                f"CodeMeta source version {source_version.value} conflicts with "
                f"the model's {model_version.value} context."
            )
        source_version = model_version
        if not isinstance(source_data, (CodeMetaV3, CodeMetaV4)):
            source_data = source_data.to_jsonld()
    migrated = _direct_codemeta_upgrade(
        source_format, target, source_data, source_version
    )
    if migrated is not None:
        return migrated
    canonical = _canonicalize(source_format, source_data, source_version)
    outbound = target._convert(canonical.value)
    transformations = []
    if canonical.issues:
        submitted = (
            dict(source_data) if isinstance(source_data, Mapping) else source_data
        )
        transformations.append(
            Transformation(
                source_format=source_format.value,
                target_format=MetadataFormat.SOFTWARE_METADATA.value,
                target_version=SoftwareMetadataVersion.V1.value,
                issues=canonical.issues,
                source_data=to_jsonable_python(submitted, by_alias=True, fallback=str),
            )
        )
    if outbound.issues:
        transformations.append(
            Transformation(
                source_format=MetadataFormat.SOFTWARE_METADATA.value,
                target_format=target.name,
                target_version=target.version.value,
                issues=outbound.issues,
                source_data=(
                    None
                    if source_format is MetadataFormat.COLLECTED_SOFTWARE_METADATA
                    else canonical.value.model_dump(mode="json", exclude_none=True)
                ),
            )
        )
    return ConversionResult(
        value=outbound.value,
        issues=canonical.issues + outbound.issues,
        transformations=tuple(transformations),
    )


__all__ = ["convert"]
