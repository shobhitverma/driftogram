#!/bin/sh
# Driftogram's guard: policies checked as things happen. Runs before each action Claude Code takes.
#
# It must never get in the way, so it:
#   - does nothing at all unless real-time checking was switched on (driftogram guard live on),
#   - never installs anything (uvx --offline uses only what is already there),
#   - says nothing unless a policy asks first or stops the action,
#   - always exits 0: a policy that cannot be checked lets the action through.

# One of Driftogram's own requests to Claude: stand aside.
[ -n "$DRIFTOGRAM_CHILD" ] && exit 0

# Off unless the user turned it on.
[ -f "${DRIFTOGRAM_HOME:-$HOME/.driftogram}/guard-live-on" ] || exit 0

command -v uvx >/dev/null 2>&1 || exit 0

uvx --offline driftogram guard hook 2>/dev/null
exit 0
