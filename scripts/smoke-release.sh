#!/bin/sh
# Install a tutr-dev release the ways the documentation tells people to, in an
# empty folder outside any checkout, and run the first documented commands.
#
#   scripts/smoke-release.sh SOURCE VERSION [TAG]
#
# SOURCE is anything `uvx --from` and `uv pip install` accept: a wheel, an
# sdist, or a requirement such as tutr-dev==1.0.0rc1. Index settings come from
# uv's environment variables, such as UV_INDEX_URL for TestPyPI. With TAG, the
# plugin skill's first command also installs the example course from that tag.
set -eu

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "usage: $0 SOURCE VERSION [TAG]" >&2
    exit 2
fi
source=$1
# A relative file path must still name the file once the script leaves for its
# empty folder.
if [ -e "$source" ]; then
    source="$(cd "$(dirname "$source")" && pwd)/$(basename "$source")"
fi
version=$2
tag=${3:-}
repository=$(cd "$(dirname "$0")/.." && pwd)
launcher="$repository/plugins/tutr/skills/learn/scripts/tutr"

work=$(mktemp -d "${TMPDIR:-/tmp}/tutr-smoke.XXXXXXXX")
trap 'rm -rf "$work"' 0
cd "$work"

expect_version() {
    if [ "$2" != "$version" ]; then
        echo "::error::$1 reported version '$2', expected '$version'." >&2
        exit 1
    fi
    echo "$1: $2"
}

expect_version "uvx --from SOURCE tutr --version" \
    "$(uvx --isolated --refresh-package tutr-dev --from "$source" tutr --version)"
expect_version "plugin launcher --version" \
    "$(TUTR_FROM="$source" "$launcher" --version)"

uv venv --quiet consumer
uv pip install --quiet --python consumer/bin/python "$source"
expect_version "import tutr" \
    "$(consumer/bin/python -c 'import tutr; print(tutr.__version__)')"
consumer/bin/tutr --help >/dev/null

if [ -n "$tag" ]; then
    # The exact first command in plugins/tutr/skills/learn/SKILL.md.
    mkdir learner
    cd learner
    "$work/consumer/bin/tutr" course add \
        "gh:tutr-dev/tutr@$tag#examples/reusable-prompt" --json >"$work/added.json"
    "$work/consumer/bin/python" - "$work/added.json" <<'PY'
import json
import sys

reply = json.load(open(sys.argv[1], encoding="utf-8"))
if not reply["ok"] or reply["course"] != "reusable-prompt":
    sys.exit(f"::error::The SKILL.md first command failed: {reply['message']}")
print("SKILL.md first command: added", reply["course"])
PY
fi
echo "tutr-dev $version installs and runs from $source."
