# The checks every pull request must pass. Agents, CI and people all run: make check
#
# Every check uses the same locked tools and Python version. CI also runs the
# tests at other supported versions with `make test PYTHON=3.13`.
PYTHON ?= 3.12.11
RUN = uv run --locked --python $(PYTHON) --extra mcp

# Tests that start a server read their port from TEST_PORT.
TEST_PORT ?= 8765
export TEST_PORT

# Pyright must use the contributor's installed Node, checked below.
export PYRIGHT_PYTHON_GLOBAL_NODE = on
export PYRIGHT_PYTHON_NODEJS_WHEEL = off

.PHONY: check runtime lock lint types plugin test test-lowest

check: runtime lock lint types plugin test

runtime:
	$(RUN) python -c 'import subprocess, sys; assert sys.version_info[:3] == (3, 12, 11), sys.version; assert subprocess.check_output(["uv", "--version"], text=True).split()[1] == "0.9.9"; assert subprocess.check_output(["node", "--version"], text=True).strip() == "v22.20.0"'

lock:
	$(RUN) uv lock --check

lint:
	$(RUN) ruff check .
	$(RUN) ruff format --check .

types:
	$(RUN) pyright

# Both plugin manifests and marketplaces must agree with the package version.
plugin:
	$(RUN) python scripts/check_plugin.py

# These tests build both artefacts and check clean, outside-checkout consumers.
test:
	$(RUN) pytest -q

# The tests again with the oldest dependency releases pyproject.toml allows, in
# a throwaway environment, so the declared lower bounds stay true.
LOWEST = $(CURDIR)/.venv-lowest
test-lowest:
	rm -rf "$(LOWEST)"
	uv venv --quiet --python $(PYTHON) "$(LOWEST)"
	uv pip install --quiet --python "$(LOWEST)/bin/python" --resolution lowest-direct --group dev -e '.[mcp]'
	"$(LOWEST)/bin/python" -m pytest -q
