"""Fetch published software records and extract JSON-LD embedded in HTML."""

import json
from html.parser import HTMLParser
from importlib.metadata import version
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from codemeticulous.validation import _reject_json_constant


def fetch(url: str, accept: str) -> tuple[str, str, bytes]:
    if urlsplit(url).scheme not in {"http", "https"}:
        raise OSError("Expected an HTTP(S) URL.")
    request = Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": f"codemeticulous/{version('codemeticulous')}",
        },
    )
    with urlopen(request, timeout=20) as response:
        body = response.read(8_388_609)
        if len(body) > 8_388_608:
            raise OSError("Response exceeds 8 MiB.")
        return response.geturl(), response.headers.get_content_type(), body


class ReleaseHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []
        self.in_json = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script":
            self.in_json = (values.get("type") or "").lower() == "application/ld+json"

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.in_json = False

    def handle_data(self, data: str) -> None:
        if self.in_json:
            self.blocks.append(data)


def parse_page(body: bytes) -> ReleaseHTML:
    parser = ReleaseHTML()
    parser.feed(body.decode("utf-8"))
    parser.close()
    return parser


def _software_node(value: object, contexts: list[object]) -> dict[str, object] | None:
    for node in value if isinstance(value, list) else [value]:
        if not isinstance(node, dict):
            continue
        active = contexts
        if "@context" in node:
            local = node["@context"]
            active = contexts + (local if isinstance(local, list) else [local])
        types = node.get("@type")
        if "SoftwareSourceCode" in (types if isinstance(types, list) else [types]):
            if contexts and active:
                return {**node, "@context": active[0] if len(active) == 1 else active}
            return node
        if "@graph" in node:
            found = _software_node(node["@graph"], active)
            if found is not None:
                return found
    return None


def embedded_record(body: bytes) -> object:
    last_error = None
    for block in parse_page(body).blocks:
        try:
            obj = json.loads(block, parse_constant=_reject_json_constant)
        except ValueError as exc:
            last_error = exc
            continue
        record = _software_node(obj, [])
        if record is not None:
            return record
    message = "Release page has no embedded SoftwareSourceCode JSON-LD record."
    if last_error is not None:
        raise ValueError(
            f"{message} Invalid JSON-LD block: {last_error}"
        ) from last_error
    raise ValueError(message)


def fetch_record(url: str) -> tuple[object, dict[str, str]]:
    metadata = {}
    try:
        final, media, raw = fetch(url, "application/ld+json")
    except HTTPError as exc:
        if exc.code != 406:
            raise
        exc.close()
        final, media, raw = fetch(url, "text/html, application/json")
    if final != url:
        metadata["resolved_url"] = final
    if media != "application/ld+json":
        metadata["fallback_media_type"] = media
    if media == "text/html":
        return embedded_record(raw), metadata
    data = json.loads(raw, parse_constant=_reject_json_constant)
    if media != "application/ld+json" and (
        not isinstance(data, dict) or "@context" not in data
    ):
        raise ValueError("JSON fallback has no JSON-LD @context.")
    return data, metadata
