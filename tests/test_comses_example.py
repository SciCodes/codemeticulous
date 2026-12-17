import json


def test_malformed_catalog_entries_allow_later_records(monkeypatch):
    from runpy import run_path
    from pathlib import Path
    from email.message import Message
    from urllib.response import addinfourl
    from io import BytesIO

    catalog_records = run_path(
        str(
            Path(__file__).resolve().parents[1] / "docs/examples/comses_release_urls.py"
        )
    )["catalog_records"]

    entries = [
        {"absoluteUrl": "/codebases/1/", "latestVersionNumber": "1", "releases": None},
        {
            "absoluteUrl": "/codebases/2/",
            "latestVersionNumber": "1",
            "releases": [None],
        },
        {
            "absoluteUrl": "/codebases/4/",
            "releases": [{"absoluteUrl": "/codebases/4/releases/9/"}],
        },
        {"absoluteUrl": "/codebases/5/", "latestVersionNumber": "2", "releases": []},
        {
            "absoluteUrl": "/codebases/3/",
            "latestVersionNumber": "2",
            "releases": [
                {"absoluteUrl": "/codebases/3/releases/1/", "versionNumber": "1"},
                {"absoluteUrl": "/codebases/3/releases/2/", "versionNumber": "2"},
            ],
        },
    ]

    def response(request, timeout):
        return addinfourl(
            BytesIO(json.dumps({"results": entries, "isLastPage": True}).encode()),
            Message(),
            request.full_url,
        )

    monkeypatch.setitem(catalog_records.__globals__, "urlopen", response)
    errors = []
    assert list(
        catalog_records("https://www.comses.net/codebases/", errors.append)
    ) == ["https://www.comses.net/codebases/3/releases/2/"]
    assert len(errors) == 4
    assert "Missing latestVersionNumber" in str(errors[2])
    assert "No catalog release matches" in str(errors[3])
