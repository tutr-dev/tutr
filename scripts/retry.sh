#!/bin/sh
# Run a command until it succeeds, up to six tries a minute apart. A file just
# published to an index can take a few minutes to become installable.
set -u
for attempt in 1 2 3 4 5 6; do
    if "$@"; then
        exit 0
    fi
    echo "Attempt $attempt failed; retrying in 60 seconds." >&2
    [ "$attempt" -lt 6 ] && sleep 60
done
exit 1
