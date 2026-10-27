# The checks every pull request must pass. Agents, CI and people all run: make check
#
# The real package checks are not installed yet. Keep this seed fail-closed.

# Every future check uses this pinned runtime wrapper.
RUN ?= uv run --locked --python 3.12.11

# Tests that start a server read their port from TEST_PORT.
TEST_PORT ?= 8765
export TEST_PORT

.PHONY: check

check:
	@echo "Setup pending: define and install the real validation checks for this repository."
	@exit 1
