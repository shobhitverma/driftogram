#!/bin/sh
# Optional: open Driftogram when the prompt is exactly the word "driftogram".
#
# NOT enabled in hooks.json. The Claude Code docs do not say whether a prompt blocked by a
# UserPromptSubmit hook is billed. Enable it only after confirming on your own usage view
# that it costs nothing. To enable, add to hooks.json under "hooks":
#
#   "UserPromptSubmit": [{ "hooks": [{ "type": "command",
#       "command": "${CLAUDE_PLUGIN_ROOT}/hooks/open.sh", "args": [], "timeout": 10 }] }]

[ -n "$DRIFTOGRAM_CHILD" ] && exit 0
input=$(cat)

# Only a prompt that is exactly the word, nothing more. Anything longer goes to Claude.
case "$input" in
  *'"prompt":"driftogram"'*|*'"prompt": "driftogram"'*) ;;
  *) exit 0 ;;
esac

command -v uvx >/dev/null 2>&1 || exit 0
log="${DRIFTOGRAM_HOME:-$HOME/.driftogram}/last-open.log"
mkdir -p "$(dirname "$log")" 2>/dev/null
# Detached, so the page keeps being served after this hook returns.
nohup uvx driftogram --names keywords >"$log" 2>&1 </dev/null &

printf '%s\n' '{"decision":"block","reason":"Opening Driftogram in your browser. This prompt was not sent to Claude.","hookSpecificOutput":{"hookEventName":"UserPromptSubmit","suppressOriginalPrompt":true}}'
exit 0
