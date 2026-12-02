from __future__ import annotations

from codemeticulous.conversion import ConversionError
from codemeticulous.targets import ModelT, Target


def serialize(value: ModelT, target: Target[ModelT]) -> str:
    """Serialize a converted model using the target's format and version."""
    if not isinstance(target, Target):
        raise ConversionError("target must be a Target")
    if not isinstance(value, target.model):
        raise ConversionError(
            f"{target.name} serialization requires {target.model.__name__}"
        )
    return target._serialize(value)


__all__ = ["serialize"]
