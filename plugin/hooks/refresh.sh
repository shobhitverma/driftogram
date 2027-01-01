#!/bin/sh
# Driftogram background refresh, run when a Claude Code session starts.
#
# It must never disturb the session, so it:
#   - prints nothing (anything on stdout would enter the conversation),
#   - never installs anything (it only runs if Driftogram is already set up),
#   - never fits topics or calls a model (driftogram --quiet guarantees that),
#   - asks the network for one thing only, at most once a day: the public announcements file,
#     with nothing about you in the request (driftogram announcements off stops that),
#   - always exits 0.

# One of Driftogram's own naming requests: stand aside.
[ -n "$DRIFTOGRAM_CHILD" ] && exit 0

# Not set up yet: the user has not run Driftogram by hand.
[ -f "${DRIFTOGRAM_HOME:-$HOME/.driftogram}/driftogram.db" ] || exit 0

command -v uvx >/dev/null 2>&1 || exit 0

# A timestamp, so "did the hook run?" can be answered by looking at one file.
date > "${DRIFTOGRAM_HOME:-$HOME/.driftogram}/last-hook" 2>/dev/null

# --offline: use what uv already has; never download in the background.
uvx --offline driftogram --quiet >/dev/null 2>&1 </dev/null
exit 0
