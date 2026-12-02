"""Identifier variants accepted by CFF."""

from typing import TypeAlias

from .models import DoiIdentifier, OtherIdentifier, SwhIdentifier, UrlIdentifier

CffIdentifier: TypeAlias = (
    DoiIdentifier | UrlIdentifier | SwhIdentifier | OtherIdentifier
)

__all__ = [
    "CffIdentifier",
    "DoiIdentifier",
    "OtherIdentifier",
    "SwhIdentifier",
    "UrlIdentifier",
]
