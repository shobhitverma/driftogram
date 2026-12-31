"""Why an action failed, read from the start of its error text. Plain patterns; no language model.

A failed action is not always the assistant's failure. When the person declines a tool,
sends a plan back or presses Escape, Claude Code records an error too. That is the person's
decision, and counting it as a failure makes turns look rougher than they were. So the cause
is worked out here, and ``declined`` is kept apart from the rest.
"""

from __future__ import annotations

import re

# key, what the page calls it. The order is the order they are listed in; index 0 means "did not fail".
CAUSES: list[tuple[str, str]] = [
    ("", ""),
    ("declined", "You said no"),
    ("blocked", "Blocked by a hook or permission"),
    ("stale", "Edit before read, or file changed"),
    ("missing", "Something was not there"),
    ("timeout", "Ran out of time"),
    ("exit", "A command ended in an error"),
    ("toobig", "Too large to read in one go"),
    ("input", "Called the wrong way"),
    ("network", "A page or service did not answer"),
    ("sibling", "Stopped because a call beside it failed"),
    ("other", "Other"),
]
INDEX = {key: i for i, (key, _) in enumerate(CAUSES)}
DECLINED = INDEX["declined"]

_DECLINED = re.compile(r"user doesn't want to proceed|tool use was rejected|request interrupted by user|rejected by (the )?user|user rejected|"
                       r"interrupted by (the )?user|user (has )?denied|denied by (the )?user", re.I)
_BLOCKED = re.compile(r"permission (for|to) .{0,200}denied|denied this tool|hook .{0,40}(denied|blocked)|blocked by|auto mode classifier|"
                      r"not allowed|requires approval|operation not permitted|write blocked|outside (the )?allowed director|\bEPERM\b|\bEACCES\b", re.I | re.S)
_STALE = re.compile(r"has not been read|read it first|must be read|modified since|unexpectedly modified|string to replace not found|"
                    r"old_string|found \d+ matches|is not unique|file has changed", re.I)
_TIMEOUT = re.compile(r"timed out|time ?out", re.I)
_MISSING = re.compile(r"no such file|does not exist|doesn't exist|not found|enoent|cannot find|could not find|unknown (skill|agent|command|tool)|"
                      r"no such (tool|command|agent)", re.I)
_EXIT = re.compile(r"exit code|exited with|non-zero|returned \d+", re.I)
_TOOBIG = re.compile(r"exceeds (the )?maximum|too large|file is too big|output too large", re.I)
_INPUT = re.compile(r"InputValidationError|input validation error|invalid (input|argument|parameter)|missing required (parameter|argument)", re.I)
_SIBLING = re.compile(r"sibling tool call errored|cancelled: parallel tool call", re.I)
_NETWORK = re.compile(r"status code \d|failed to fetch|fetch error|\bHTTP \d{3}\b|ECONNREFUSED|ECONNRESET|ENOTFOUND|getaddrinfo|network error|socket hang up", re.I)
_SHELL = {"Bash", "!", "PowerShell", "Shell"}


def cause(tool: str, error: str) -> str:
    """The cause of one failed action, as a key of ``CAUSES``."""
    text = error or ""
    if _DECLINED.search(text):
        return "declined"
    if _SIBLING.search(text):
        return "sibling"
    if _BLOCKED.search(text):
        return "blocked"
    if _STALE.search(text):
        return "stale"
    if _TIMEOUT.search(text):
        return "timeout"
    if tool in _SHELL:
        # A shell command that fails says "exit code" whatever went wrong inside it. Only a
        # command that is not installed is counted as something missing.
        return "missing" if re.search(r"command not found|exit code 127", text, re.I) else "exit"
    if _TOOBIG.search(text):
        return "toobig"
    if _INPUT.search(text):
        return "input"
    if _NETWORK.search(text):
        return "network"
    if _MISSING.search(text):
        return "missing"
    return "exit" if _EXIT.search(text) else "other"
