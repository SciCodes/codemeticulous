import json

import pytest
from urllib.error import HTTPError

from click.testing import CliRunner

from codemeticulous.cli import cli


def test_remote_and_saved_term_findings_match(tmp_path, monkeypatch):
    data = json.dumps(
        {"@context": "https://w3id.org/codemeta/4.0", "softwareSuggestions": "lib"}
    ).encode()
    monkeypatch.setattr(
        "codemeticulous.codemeta.remote.fetch",
        lambda url, accept: (url, "application/ld+json", data),
    )
    path = tmp_path / "saved.json"
    path.write_bytes(data)
    runner = CliRunner()
    records = []
    for source in (
        ["--check-terms", str(path)],
        ["--url", "https://example.org/record"],
    ):
        result = runner.invoke(
            cli, ["validate", *source, "--report", "jsonl", "--summary"]
        )
        assert result.exit_code == 0
        record, summary = map(json.loads, result.output.splitlines())
        assert summary["warnings"] == 1
        records.append(record)
    saved, remote = records
    assert saved["findings"] == remote["findings"]
    assert saved["version_source"] == "declared"
    assert saved["findings"][0]["keyword"] == "other-version"


def test_limit_counts_failed_inputs_and_skips_fetch(tmp_path, monkeypatch):
    def unexpected_fetch(*args, **kwargs):
        raise AssertionError("Fetched beyond limit")

    monkeypatch.setattr("codemeticulous.codemeta.remote.fetch", unexpected_fetch)
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            "--limit",
            "1",
            str(tmp_path / "missing.json"),
            "--url",
            "https://example.org/record",
            "--report",
            "jsonl",
            "--summary",
        ],
    )
    assert result.exit_code == 1
    record, summary = map(json.loads, result.output.splitlines())
    assert record["result"] == "fail"
    assert summary["files"] == summary["unreadable"] == 1


@pytest.mark.parametrize("stdin", [False, True])
def test_url_manifest_limit(tmp_path, monkeypatch, stdin):
    visited = []

    def fetch(url, accept):
        visited.append(url)
        if url.endswith("/bad"):
            raise OSError("unreadable")
        return (
            url,
            "application/ld+json",
            b'{"@context":"https://w3id.org/codemeta/3.0"}',
        )

    monkeypatch.setattr("codemeticulous.codemeta.remote.fetch", fetch)
    content = "\nhttps://example.org/bad\nhttps://example.org/next\n"
    path = tmp_path / "urls.txt"
    path.write_text(content)
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            "--url",
            "https://example.org/first",
            "--urls-from",
            "-" if stdin else str(path),
            "--limit",
            "2",
            "--report",
            "jsonl",
            "--summary",
        ],
        input=content if stdin else None,
    )
    assert visited == ["https://example.org/first", "https://example.org/bad"]
    assert result.exit_code == 1
    assert json.loads(result.stdout.splitlines()[-1])["unreadable"] == 1


def test_skipped_context_has_incomplete_outcome(tmp_path):
    path = tmp_path / "software.json"
    path.write_text(
        json.dumps({"@context": "https://example.org/unknown", "name": "tool"})
    )
    result = CliRunner().invoke(
        cli, ["validate", "--check-terms", str(path), "--report", "jsonl", "--summary"]
    )
    record, summary = map(json.loads, result.stdout.splitlines())
    assert result.exit_code == 1
    assert record["result"] == record["term_coverage"] == "incomplete"
    assert summary["incomplete"] == 1 and summary["passed"] == 0


def test_tagged_v2_overrides_fallback():
    from codemeticulous.codemeta.models import CODEMETA_V2_TAGGED_CONTEXT
    from codemeticulous.codemeta.terms import term_findings

    assert term_findings(
        {"@context": CODEMETA_V2_TAGGED_CONTEXT, "embargoDate": "2020-01-01"}, "4.0"
    ) == ("2.0", "declared", [])


def test_object_form_codemeta_prefix():
    from codemeticulous.codemeta.terms import term_findings

    doc = {
        "@context": {
            "@vocab": "https://schema.org/",
            "codemeta": {"@id": "https://w3id.org/codemeta/terms/", "@prefix": True},
        },
        "codemeta:developmentStatus": "active",
    }
    assert term_findings(doc, "4.0")[2] == []


def test_generic_json_fallback_rejects_api_envelope(monkeypatch):
    calls = []

    def fetch(url, accept):
        calls.append(accept)
        if accept == "application/ld+json":
            raise HTTPError(url, 406, "Not acceptable", {}, None)
        return url, "application/json", b'{"results":[]}'

    monkeypatch.setattr("codemeticulous.codemeta.remote.fetch", fetch)
    result = CliRunner().invoke(
        cli, ["validate", "--url", "https://example.org/tool", "--report", "jsonl"]
    )
    assert calls == ["application/ld+json", "text/html, application/json"]
    assert result.exit_code == 1
    assert "@context" in json.loads(result.output)["findings"][0]["message"]


@pytest.mark.parametrize("local", [None, {"custom": "https://example.org/ns/"}])
def test_extract_graph_node_after_malformed_block(local):
    from codemeticulous.codemeta.remote import embedded_record

    ctx = "https://w3id.org/codemeta/3.0"
    node = {
        "@type": ["SoftwareApplication", "SoftwareSourceCode"],
        "description": "a<b",
    }
    if local:
        node["@context"] = local
    graph = {"@context": ctx, "@graph": [{"@type": "Person"}, node]}
    page = (
        '<script type="application/ld+json">{broken</script><script type="application/ld+json">'
        + json.dumps(graph)
        + "</script>"
    )
    assert embedded_record(page.encode()) == {
        **node,
        "@context": [ctx, local] if local else ctx,
    }


def test_report_malformed_block_when_no_software_record():
    from codemeticulous.codemeta.remote import embedded_record

    with pytest.raises(ValueError, match="Invalid JSON-LD block"):
        embedded_record(b'<script type="application/ld+json">bad</script>')
