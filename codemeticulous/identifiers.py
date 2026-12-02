from __future__ import annotations

import re
from string import ascii_lowercase, ascii_uppercase
from urllib.parse import unquote, urlsplit

_DOI = re.compile(r"^10\.\d{4,9}(?:\.\d+)?/\S+$", re.IGNORECASE)
_DOI_CASE_TRANSLATION = str.maketrans(ascii_uppercase, ascii_lowercase)


def normalize_doi(value: str) -> str | None:
    """Return a bare DOI for supported DOI spellings, or None if invalid."""
    candidate = value.strip()
    if candidate.lower().startswith("doi:"):
        candidate = candidate[4:]
    else:
        try:
            parsed = urlsplit(candidate)
            if parsed.scheme in {"http", "https"}:
                if parsed.netloc.lower() not in {"doi.org", "dx.doi.org"}:
                    return None
                candidate = unquote(parsed.path.lstrip("/"), errors="strict")
        except ValueError:
            return None
    return candidate if _DOI.fullmatch(candidate) else None


def doi_comparison_key(normalized_doi: str) -> str:
    """Fold ASCII case for comparison while preserving the DOI's other characters."""
    return normalized_doi.translate(_DOI_CASE_TRANSLATION)


__all__ = ["doi_comparison_key", "normalize_doi"]
