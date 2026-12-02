# codemeticulous agent guide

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
