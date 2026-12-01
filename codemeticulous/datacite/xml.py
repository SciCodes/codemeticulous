from __future__ import annotations

from enum import Enum
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from lxml import etree

from codemeticulous.conversion import ConversionError
from codemeticulous.datacite.models import AlternateIdentifier, DataCite
from codemeticulous.formats import DataCiteVersion

DATACITE_NAMESPACE = "http://datacite.org/schema/kernel-4"
XSI_NAMESPACE = "http://www.w3.org/2001/XMLSchema-instance"
XML_NAMESPACE = "http://www.w3.org/XML/1998/namespace"


class DataCiteXmlParseError(ValueError):
    """Raised when the input document cannot be parsed as XML."""


def _value(value: Any) -> str:
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def _attributes(**values: Any) -> dict[str, str]:
    return {key: _value(value) for key, value in values.items() if value is not None}


def _element(
    parent: etree._Element,
    name: str,
    text: Any = None,
    attributes: dict[str, str] | None = None,
) -> etree._Element:
    child = etree.SubElement(parent, f"{{{DATACITE_NAMESPACE}}}{name}")
    if attributes:
        for key, value in attributes.items():
            child.set(key, value)
    if text is not None:
        child.text = _value(text)
    return child


def _language(attributes: dict[str, str], language: str | None) -> None:
    if language:
        attributes[f"{{{XML_NAMESPACE}}}lang"] = language


def _person(parent: etree._Element, person: Any, *, contributor: bool) -> None:
    element_name = "contributor" if contributor else "creator"
    attributes = (
        _attributes(contributorType=person.contributorType) if contributor else {}
    )
    element = _element(parent, element_name, attributes=attributes)
    name_attributes = _attributes(nameType=person.nameType)
    _language(name_attributes, person.lang)
    _element(
        element,
        "contributorName" if contributor else "creatorName",
        person.name,
        name_attributes,
    )
    if person.givenName is not None:
        _element(element, "givenName", person.givenName)
    if person.familyName is not None:
        _element(element, "familyName", person.familyName)
    for identifier in person.nameIdentifiers or ():
        _element(
            element,
            "nameIdentifier",
            identifier.nameIdentifier,
            _attributes(
                nameIdentifierScheme=identifier.nameIdentifierScheme,
                schemeURI=identifier.schemeUri,
            ),
        )
    for affiliation in person.affiliation or ():
        _element(
            element,
            "affiliation",
            affiliation.name,
            _attributes(
                affiliationIdentifier=affiliation.affiliationIdentifier,
                affiliationIdentifierScheme=affiliation.affiliationIdentifierScheme,
                schemeURI=affiliation.schemeUri,
            ),
        )


def _schema_path(version: DataCiteVersion) -> Path:
    resource = files("codemeticulous.datacite.schemas").joinpath(
        version.value, "metadata.xsd"
    )
    return Path(str(resource))


def _schema_url(version: DataCiteVersion) -> str:
    if not isinstance(version, DataCiteVersion):
        raise TypeError("DataCite XML version must be a DataCiteVersion")
    return f"https://schema.datacite.org/meta/kernel-{version.value}/metadata.xsd"


@lru_cache(maxsize=None)
def _schema(version: DataCiteVersion) -> etree.XMLSchema:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    return etree.XMLSchema(etree.parse(str(_schema_path(version)), parser))


def validate_datacite_xml(document: str | bytes, version: DataCiteVersion) -> None:
    schema_url = _schema_url(version)
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        root = etree.fromstring(
            document.encode("utf-8") if isinstance(document, str) else document,
            parser,
        )
    except etree.XMLSyntaxError as exc:
        raise DataCiteXmlParseError(
            f"Invalid DataCite {version.value} XML: {exc}"
        ) from exc
    # lxml-stubs omits DocInfo.doctype.
    if root.getroottree().docinfo.doctype:  # type: ignore[union-attr]
        raise ValueError("DOCTYPE declarations are unsupported in DataCite XML")
    try:
        locations = root.get(f"{{{XSI_NAMESPACE}}}schemaLocation", "").split()
        if len(locations) % 2:
            raise ValueError("schemaLocation must contain namespace and URL pairs")
        pairs = zip(locations[::2], locations[1::2])
        if (DATACITE_NAMESPACE, schema_url) not in pairs:
            raise ValueError(
                f"schemaLocation does not declare requested DataCite version {version.value}"
            )
        _schema(version).assertValid(root)
    except (etree.XMLSyntaxError, etree.DocumentInvalid, OSError) as exc:
        raise ValueError(f"Invalid DataCite {version.value} XML: {exc}") from exc


def _xml_alternate_identifiers(value: DataCite) -> list[AlternateIdentifier]:
    alternates = list(value.alternateIdentifiers or ())
    if value.url is None:
        return alternates

    url = str(value.url)
    generic_index = None
    for index, alternate in enumerate(alternates):
        if alternate.alternateIdentifier != url:
            continue
        scheme = alternate.alternateIdentifierType.lower()
        if scheme == "url":
            return alternates
        if scheme == "other" and generic_index is None:
            generic_index = index

    landing_page = AlternateIdentifier(
        alternateIdentifier=url, alternateIdentifierType="URL"
    )
    if generic_index is None:
        alternates.append(landing_page)
    else:
        alternates[generic_index] = landing_page
    return alternates


def to_datacite_xml(value: DataCite, version: DataCiteVersion) -> str:
    schema_url = _schema_url(version)
    if value.doi is None:
        raise ConversionError("DataCite XML requires a DOI identifier")
    unsupported = [
        name
        for name in (
            "relatedItems",
            "geoLocations",
            "fundingReferences",
            "container",
        )
        if getattr(value, name) is not None
    ]
    if unsupported:
        raise ConversionError(
            "DataCite XML serialization does not yet support: " + ", ".join(unsupported)
        )

    # lxml accepts None as the prefix for the default namespace.
    root = etree.Element(
        f"{{{DATACITE_NAMESPACE}}}resource",
        nsmap={None: DATACITE_NAMESPACE, "xsi": XSI_NAMESPACE},  # type: ignore[dict-item]
    )
    root.set(
        f"{{{XSI_NAMESPACE}}}schemaLocation",
        f"{DATACITE_NAMESPACE} {schema_url}",
    )

    _element(root, "identifier", value.doi, {"identifierType": "DOI"})
    creators = _element(root, "creators")
    for creator in value.creators:
        _person(creators, creator, contributor=False)

    titles = _element(root, "titles")
    for title in value.titles:
        attributes = _attributes(titleType=title.titleType)
        _language(attributes, title.lang)
        _element(titles, "title", title.title, attributes)

    publisher_attributes = _attributes(
        publisherIdentifier=value.publisher.publisherIdentifier,
        publisherIdentifierScheme=value.publisher.publisherIdentifierScheme,
        schemeURI=value.publisher.schemeUri,
    )
    _language(publisher_attributes, value.publisher.lang)
    _element(root, "publisher", value.publisher.name, publisher_attributes)
    _element(root, "publicationYear", value.publicationYear)
    _element(
        root,
        "resourceType",
        value.types.resourceType,
        _attributes(resourceTypeGeneral=value.types.resourceTypeGeneral),
    )

    if value.subjects:
        subjects = _element(root, "subjects")
        for subject in value.subjects:
            attributes = _attributes(
                subjectScheme=subject.subjectScheme,
                schemeURI=subject.schemeUri,
                valueURI=subject.valueUri,
                classificationCode=subject.classificationCode,
            )
            _language(attributes, subject.lang)
            _element(subjects, "subject", subject.subject, attributes)

    if value.contributors:
        contributors = _element(root, "contributors")
        for contributor in value.contributors:
            _person(contributors, contributor, contributor=True)

    if value.dates:
        dates = _element(root, "dates")
        for date in value.dates:
            _element(
                dates,
                "date",
                date.date,
                _attributes(
                    dateType=date.dateType, dateInformation=date.dateInformation
                ),
            )
    if value.language is not None:
        _element(root, "language", value.language)
    alternates = _xml_alternate_identifiers(value)
    if alternates:
        identifiers = _element(root, "alternateIdentifiers")
        for alternate in alternates:
            _element(
                identifiers,
                "alternateIdentifier",
                alternate.alternateIdentifier,
                _attributes(
                    alternateIdentifierType=alternate.alternateIdentifierType,
                ),
            )
    if value.relatedIdentifiers:
        identifiers = _element(root, "relatedIdentifiers")
        for related in value.relatedIdentifiers:
            _element(
                identifiers,
                "relatedIdentifier",
                related.relatedIdentifier,
                _attributes(
                    relatedIdentifierType=related.relatedIdentifierType,
                    relationType=related.relationType,
                    relatedMetadataScheme=related.relatedMetadataScheme,
                    schemeURI=related.schemeUri,
                    schemeType=related.schemeType,
                    resourceTypeGeneral=related.resourceTypeGeneral,
                ),
            )
    if value.sizes:
        sizes = _element(root, "sizes")
        for size in value.sizes:
            _element(sizes, "size", size)
    if value.formats:
        formats = _element(root, "formats")
        for format_name in value.formats:
            _element(formats, "format", format_name)
    if value.version is not None:
        _element(root, "version", value.version)
    if value.rightsList:
        rights = _element(root, "rightsList")
        for right in value.rightsList:
            attributes = _attributes(
                rightsURI=right.rightsUri,
                rightsIdentifier=right.rightsIdentifier,
                rightsIdentifierScheme=right.rightsIdentifierScheme,
                schemeURI=right.schemeUri,
            )
            _language(attributes, right.lang)
            _element(rights, "rights", right.rights, attributes)
    if value.descriptions:
        descriptions = _element(root, "descriptions")
        for description in value.descriptions:
            attributes = _attributes(descriptionType=description.descriptionType)
            _language(attributes, description.lang)
            _element(descriptions, "description", description.description, attributes)

    document = etree.tostring(
        root, encoding="UTF-8", xml_declaration=True, pretty_print=True
    ).decode("utf-8")
    try:
        validate_datacite_xml(document, version)
    except ValueError as exc:
        raise ConversionError(str(exc)) from exc
    return document


__all__ = [
    "DATACITE_NAMESPACE",
    "DataCiteXmlParseError",
    "to_datacite_xml",
    "validate_datacite_xml",
]
