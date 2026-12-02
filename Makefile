.DEFAULT_GOAL := help

.PHONY: help sync lock lock-check test type-check format format-check check build package \
	package-check release-check release-test smoke-wheel smoke-test

UV ?= uv
DIST_DIR ?= dist
BLACK_EXCLUDE ?= codemeticulous/(cff|datacite)/models\.py
READ_VERSION = $(UV) run --locked python scripts/check_release.py --version
WHEEL = $(DIST_DIR)/codemeticulous-$$version-py3-none-any.whl
SDIST = $(DIST_DIR)/codemeticulous-$$version.tar.gz

help:
	@echo "Common targets:"
	@echo "  make sync         - install locked project and development dependencies"
	@echo "  make lock         - update the dependency lockfile"
	@echo "  make test         - run the test suite"
	@echo "  make format       - format Python sources and tests"
	@echo "  make format-check - check Python formatting without changing files"
	@echo "  make type-check   - check the Python API with strict mypy"
	@echo "  make check        - validate the lockfile and run tests and type checks"
	@echo "  make build        - run tests and check the built distributions"
	@echo "  make release-check - verify version and changelog metadata"
	@echo "  make smoke-wheel  - build, check, and test the wheel in isolation"
	@echo "  make release-test - build, check, and upload to TestPyPI"
	@echo "  make smoke-test   - install and test the TestPyPI release"

sync:
	$(UV) sync --locked

lock:
	$(UV) lock

lock-check:
	$(UV) lock --check

test:
	$(UV) run --frozen python -m pytest tests

type-check:
	$(UV) run --frozen mypy

format:
	$(UV) run --frozen black --extend-exclude '$(BLACK_EXCLUDE)' codemeticulous tests

format-check:
	$(UV) run --frozen black --check --extend-exclude '$(BLACK_EXCLUDE)' codemeticulous tests

check: lock-check test type-check

build: check package-check

package:
	$(UV) build --out-dir "$(DIST_DIR)"

package-check: package
	@version=$$($(READ_VERSION)) && \
		$(UV) run --locked twine check --strict "$(WHEEL)" "$(SDIST)"

release-check:
	$(UV) run --locked python scripts/check_release.py

smoke-wheel: package-check
	@version=$$($(READ_VERSION)) && \
		$(UV) run --no-project --isolated --with "$(WHEEL)" \
			python scripts/smoke_release.py "$$version" --check-skill

release-test: release-check check smoke-wheel
	@version=$$($(READ_VERSION)) && \
		$(UV) run --locked twine upload --repository testpypi "$(WHEEL)" "$(SDIST)"

smoke-test:
	@version=$$($(READ_VERSION)) && \
		wheel=$$($(UV) run --locked python scripts/check_release.py --testpypi-wheel) && \
		$(UV) run --no-project --isolated --default-index https://pypi.org/simple/ \
			--with "codemeticulous @ $$wheel" python scripts/smoke_release.py "$$version" --check-skill
