#!/bin/sh
# One line when a session starts, and only for an important or critical announcement about
# Driftogram itself: each is shown once.
#
# It must never hold a session up, so it:
#   - runs no program of Driftogram's and asks nothing of the network,
#   - only prints a small file that Driftogram left the last time it ran, then removes it,
#   - prints nothing at all when there is no such file, which is nearly always,
#   - always exits 0.
#
# Turn announcements off altogether with: driftogram announcements off

# One of Driftogram's own requests to Claude: stand aside.
[ -n "$DRIFTOGRAM_CHILD" ] && exit 0

notice="${DRIFTOGRAM_HOME:-$HOME/.driftogram}/session-notice.json"
[ -f "$notice" ] || exit 0
cat "$notice" 2>/dev/null
rm -f "$notice" 2>/dev/null
exit 0
