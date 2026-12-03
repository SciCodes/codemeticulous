from __future__ import annotations

import re
from string import ascii_lowercase, ascii_uppercase
from urllib.parse import unquote, urlsplit

_DOI = re.compile(r"^10\.\d{4,9}(?:\.\d+)?/\S+$", re.IGNORECASE)
_DOI_CASE_TRANSLATION = str.maketrans(ascii_uppercase, ascii_lowercase)


def orcid_url(value: str, scheme: str | None) -> str | None:
    """Return the canonical URL for a checksum-valid ORCID identifier."""
    label = (scheme or "").strip().lower()
    if label not in ("", "orcid"):
        return None
    match = re.fullmatch(
        r"(https?://orcid\.org/)?([0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X])",
        value.strip(),
        re.IGNORECASE | re.ASCII,
    )
    if not match or (not label and not match[1]):
        return None
    number = match[2].upper()
    total = 0
    for digit in number.replace("-", "")[:-1]:
        total = (total + int(digit)) * 2
    if "0123456789X"[(12 - total % 11) % 11] != number[-1]:
        return None
    return f"https://orcid.org/{number}"


def ror_url(value: str, scheme: str | None) -> str | None:
    """Return the canonical URL for a checksum-valid ROR identifier."""
    label = (scheme or "").strip().lower()
    if label not in ("", "ror"):
        return None
    match = re.fullmatch(
        r"(https?://ror\.org/)?(0[0-9a-hjkmnp-tv-z]{6})([0-9]{2})",
        value.strip(),
        re.IGNORECASE | re.ASCII,
    )
    if not match or (not label and not match[1]):
        return None
    prefix = match[2].lower()
    number = 0
    for character in prefix:
        number = number * 32 + "0123456789abcdefghjkmnpqrstvwxyz".index(character)
    if 98 - (number * 100 % 97) != int(match[3]):
        return None
    return f"https://ror.org/{prefix}{match[3]}"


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


__all__ = ["doi_comparison_key", "normalize_doi", "orcid_url", "ror_url"]
