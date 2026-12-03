# codemeticulous agent guide

## CodeMeta models and conversions

Use [pydantic-codemeta](https://github.com/SciCodes/pydantic-codemeta) for
versioned CodeMeta and schema.org models, field shapes, and JSON-LD validation
and serialization. Keep local wrappers for codemeticulous requirements such as
a required `name` and for compatibility gaps in the released dependency.

Keep cross-format mappings, direct CodeMeta migrations, diagnostics, and
provenance in codemeticulous. Direct upgrades operate on the submitted JSON
and use versioned models to validate the source and result.

When an integration is awkward, review both libraries. Put reusable model
fixes upstream and test changes to the shared contract through real callers,
including an upstream model passed to `convert()`. For fields shared by V3
and V4, check validation, serialized output, and conversion diagnostics for
both versions.

## checks and validation

- Run `make check` for the lockfile and standard tests. For packaging or CLI
  entry-point changes, use `make smoke-wheel`. `make release-test` uploads to
  TestPyPI.
- Read [the community validation spec](docs/community-validation.md) before
  changing profile validation, discovery, or report output.

## commit conventions

- Use Conventional Commits with an imperative subject of at most 72 characters,
  including the prefix. Omit the scope unless it names an established area,
  such as `deps`.
- Add a body when readers need context to understand the decision. In short
  `-` bullets, state the failure, constraint, or tradeoff and its impact, then
  explain how the change addresses it. Start with a lowercase word where
  natural and preserve the spelling of names and identifiers.
- Put branch-wide issue references in the pull request description. Use a
  `refs:` footer when the commit needs to carry the reference on its own, such as
  for a backport or cherry-pick.
