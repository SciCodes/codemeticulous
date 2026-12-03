# Releasing codemeticulous

codemeticulous releases contain a wheel and a source distribution. The
release workflow publishes both distributions to PyPI and a CLI image to
GitHub Container Registry from a stable GitHub Release in
`SciCodes/codemeticulous`.

## Prepare and verify

1. Set the version in `pyproject.toml`, `CITATION.cff`, and `codemeta.json`.
   Add a matching heading to `CHANGELOG.md` and date it when preparing the
   final release commit. Use Python package version spelling for candidates,
   such as `0.1.0rc1`.
2. Run `uv lock`, then `uv sync --locked`.
3. Run `make release-check check smoke-wheel`. The smoke test installs the
   checked wheel in isolation, discovers and validates a CodeMeta file using
   a community profile and the default CodeMeta V3 model, then converts the
   file to the default CodeMeta V4 output, CFF, DataCite JSON 4.6, and DataCite XML (4.5, 4.6,
   and 4.7) and validates each result. It also converts the CodeMeta V4
   result back to V3 with an explicit target version and checks the version
   and file format. It validates a CodeMeta V2 record and exercises the
   direct V2-to-V4 upgrade.
   It uses Git to create a temporary repository, installs the bundled skill
   for all supported agents, and checks the installed skill and its references.
4. Merge the release commit to `main` and verify the test workflow passes.

## Rehearse on TestPyPI

Use a TestPyPI API token configured for the `testpypi` Twine repository in
`~/.pypirc`. Then run:

```bash
make release-test
make smoke-test
```

The first command checks and uploads the current version's two artifacts.
The second installs the wheel for that exact version from TestPyPI and
resolves its dependencies from PyPI. Each index has its own version history, so
use a new candidate version for a subsequent upload to the same index.

## Configure production publishing once

In the upstream GitHub repository, create the environment `pypi`. Protect
the environment with release tag rules and, where available, required
reviewers. In PyPI's Trusted Publishing settings, register the publisher
with these values:

| Field | Value |
| --- | --- |
| Project | `codemeticulous` |
| Owner | `SciCodes` |
| Repository | `codemeticulous` |
| Workflow filename | `release.yml` |
| Environment | `pypi` |

Use a [pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
for the first publication. A maintainer can add the publisher from the
project's Publishing settings if the project already exists.

## Publish

1. Tag the verified release commit on `main` with `v` followed by the exact
   package version and push that tag to `SciCodes/codemeticulous`. Stable
   releases use `MAJOR.MINOR.PATCH`.
2. Publish a GitHub Release for the tag. The workflow checks the tag and
   release metadata, tests and builds the distributions, and transfers those
   exact files to the PyPI job. The production job uses GitHub OIDC through the
   `pypi` environment. The independent container job builds and smoke-tests
   the CLI image for Linux AMD64 and ARM64. The smoke test runs offline, and
   BuildKit pushes the image to GHCR with an SBOM for each platform. GitHub
   prereleases run the package build only.
3. Check that PyPI lists both distributions and run `codemeticulous --help`
   from a fresh installation. After the first container push, set the GHCR
   package visibility to public for anonymous pulls. Verify the versioned image
   with `docker run --rm ghcr.io/scicodes/codemeticulous:0.1.0 --help`, substituting
   the release version as needed.

GHCR publishes the exact version tag, a major-minor tag, and `latest` for
stable releases. Use the exact version tag when repeatable CLI behavior matters.

The `PYTHON_IMAGE` and `UV_IMAGE` arguments at the top of the Dockerfile set the
image references for local, CI, and release builds. Check them when preparing a
release. Use `docker build --pull .` to test with the current images for those
tags. An upstream security fix reaches GHCR users after we build and publish a
new CLI image and they pull it.

## Verify the container SBOMs

After publication, use Docker Buildx and `jq` to check both SPDX inventories
on GHCR. Substitute the exact release version or use the published image digest.

```bash
(
  set -e -o pipefail
  image=ghcr.io/scicodes/codemeticulous:0.1.0
  for platform in linux/amd64 linux/arm64; do
    printf '%s\n' "$platform"
    docker buildx imagetools inspect "$image" \
      --format "{{ json (index .SBOM \"$platform\").SPDX }}" |
      jq -e 'any(.packages[]; .name == "codemeticulous") and
             any(.packages[]; .name == "lxml") and
             any(.packages[]; .name == "base-files")'
  done
)
```

Expect `true` for each platform. The inventory covers the final image,
including its Python and OS packages.
