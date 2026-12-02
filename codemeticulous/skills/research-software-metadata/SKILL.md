---
name: research-software-metadata
description: Resolve a research software URL or persistent identifier, reconcile metadata with provenance, and generate validated CodeMeta, DataCite, or CFF output. Use for research software metadata generation and transformation, not generic citation writing.
---

# Research Software Metadata

Generate metadata through this pipeline:

`identifier/URL -> resolve object -> discover evidence -> collect SoftwareMetadata + provenance -> select adapter -> transform -> validate selected schema/version -> output`

## Inputs and target selection

Require a research software URL, DOI, or other persistent identifier. If it cannot be resolved, report the failure and stop.

Use the requested target when supported. When the request leaves the format open, choose based on the intended use.

- Default to CodeMeta 3.0 JSON-LD (`codemeta.json`) for general software metadata.
- Use DataCite XML for DOI registration. Use the version required by the registration workflow. If that version is unknown, ask which supported version to use.
- Use CFF 1.2.0 (`CITATION.cff`) for software citation.

Read [supported-formats.md](references/supported-formats.md) for the supported versions and exact commands. Report unsupported requests and state the selected standard, serialization, and version for supported conversions.

## Workflow

1. Read [source-discovery.md](references/source-discovery.md), resolve the identifier, and collect relevant records. Prefer version-specific records when the request identifies a release.
2. Reconcile each field independently. Treat a source as authoritative only for fields it owns: for example, a repository release for source/version details and a DOI registration record for DOI deposit details. Record all material conflicts.
3. Produce and validate the [`CollectedSoftwareMetadata` contract](references/collection-contract.md). Support every populated field with registered evidence. Keep all agreeing sources. When resolving a disagreement, select the evidence and record the authority rule. Keep **retrieved** and **agent-inferred** values distinct; an inference must name its evidence and reasoning.
4. Keep the validated collection as the full-fidelity `provenance.json` record. Record unknown values as missing. If the target requires a missing value, report that generation cannot complete.
5. Pass the complete collection to the registered `codemeticulous` transformation as `collected-software-metadata`. Include conversion issues in the transformation records and completion report.
6. Run the registered validator against the same standard, serialization, and explicit version. If validation fails, repair the collected or normalized source value, rerun transformation, and validate again. Never patch a generated artifact merely to silence validation, and never drop or fabricate data silently.
7. Write the artifact after validation succeeds. Save the augmented `provenance.json` alongside the artifact with the canonical metadata, source evidence, unresolved conflicts, and reported transformation losses. Use [report-template.md](references/report-template.md) for the final response and classify fields as retrieved, inferred, ambiguous, conflicting, or missing.

The skill orchestrates discovery, reconciliation, adapter selection, and judgment only. Do not implement transformation, serialization, schema validation, identifier parsing, or reusable normalization in skill-side scripts. Add new standards and generally useful deterministic behavior to `codemeticulous` with offline unit tests, then register the adapter in [supported-formats.md](references/supported-formats.md).

## Examples

- "Generate `codemeta.json` for `https://github.com/example/software` using version 3.0."
- "Create `CITATION.cff` for `https://github.com/example/software` using version 1.2.0."
- "Create DataCite XML metadata for DOI `10.xxxx/example` using DataCite schema version 4.6."
- "Generate software metadata for DOI `10.xxxx/example`." Use the CodeMeta 3.0 default and retain `provenance.json`.
