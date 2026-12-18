"""Print the latest release URL for each CoMSES catalog entry, one per line."""

import argparse
import json
import sys
from collections.abc import Callable, Iterator
from http.client import HTTPException
from itertools import islice
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen


def _release_url(entry: object, final: str) -> str:
    if not isinstance(entry, dict) or not isinstance(entry.get("absoluteUrl"), str):
        raise ValueError("Missing codebase URL in CoMSES catalog.")
    latest = entry.get("latestVersionNumber")
    if not isinstance(latest, str) or not latest.strip():
        raise ValueError("Missing latestVersionNumber in CoMSES catalog.")
    releases = entry.get("releases", [])
    if not isinstance(releases, list):
        raise ValueError("Expected a list of releases.")
    for release in releases:
        if not isinstance(release, dict):
            raise ValueError("Expected a release object.")
        if release.get("versionNumber") == latest:
            href = release.get("absoluteUrl")
            break
    else:
        raise ValueError(f"No catalog release matches latest version {latest!r}.")
    if not isinstance(href, str) or not href.strip():
        raise ValueError("Expected a release URL string.")
    current = urlsplit(final)
    link = urljoin(final, href)
    parts = urlsplit(link)
    if (
        parts.netloc != current.netloc
        or parts.scheme != current.scheme
        or not parts.path.startswith("/codebases/")
    ):
        raise ValueError("Unexpected codebase URL in CoMSES catalog.")
    return link


def catalog_records(url: str, on_error: Callable[[OSError], None]) -> Iterator[str]:
    seen: set[str] = set()
    while url:
        request = Request(url, headers={"Accept": "application/json"})
        with urlopen(request, timeout=20) as response:
            final = response.geturl()
            body = response.read(8_388_609)
        if len(body) > 8_388_608:
            raise ValueError("Catalog response exceeds 8 MiB.")
        current = urlsplit(final)
        query = parse_qs(current.query, keep_blank_values=True)
        page = int(query.get("page", ["1"])[0])
        catalog = json.loads(body)
        if not isinstance(catalog, dict) or not isinstance(
            catalog.get("results"), list
        ):
            raise ValueError("Expected a CoMSES catalog results list.")
        for index, entry in enumerate(catalog["results"]):
            try:
                link = _release_url(entry, final)
            except ValueError as exc:
                on_error(OSError(f"{final} results[{index}]: {exc}"))
                continue
            if link not in seen:
                seen.add(link)
                yield link
        if catalog.get("isLastPage") is True:
            return
        if catalog.get("currentPage") != page or catalog.get("isLastPage") is not False:
            raise ValueError("Invalid CoMSES catalog pagination.")
        query["page"] = [str(page + 1)]
        url = current._replace(query=urlencode(query, doseq=True)).geturl()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "catalog", nargs="?", default="https://www.comses.net/codebases/"
    )
    parser.add_argument(
        "--limit", type=int, help="Stop after emitting N distinct release URLs."
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    failed = False

    def report(error: OSError) -> None:
        nonlocal failed
        failed = True
        print(error, file=sys.stderr)

    try:
        for url in islice(catalog_records(args.catalog, report), args.limit):
            print(url)
    except (ValueError, OSError, HTTPException) as exc:
        print(exc, file=sys.stderr)
        return 1
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
