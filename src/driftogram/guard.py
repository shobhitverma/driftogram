"""The audit: a person's policies for Claude Code, and the findings where one may have been broken.

A policy is kept in ``policies.toml`` in Driftogram's folder (``guardrails.toml`` before the
audit had that name; it is renamed and read as it was). It has a name, a level, and one or
both of two ways to be checked:

- **patterns** over what Claude did or is about to do: the command, the file, the address.
  They need no model and take no time, so they are checked two ways. *In the audit*, over the
  history Driftogram has already read, whenever it is asked to. *As it happens*, if the
  person turns that on, by a Claude Code hook that can ask first or stop the action.
- a **question** for the local AI model, asked of each session when the model reads it, and,
  if the policy says so, of each action as it happens.

A finding can be marked reviewed; the list of findings can be written out for a reviewer.
In the code a policy is still a ``Guardrail`` and a finding a row of ``guard_hit``.

This module is imported by the hook on every action Claude takes, so it uses the standard
library only and reads no more than the two small files it needs.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .config import home
from .redact import redact

LEVELS = ("note", "warn", "block")  # note it; to review (asks first in real time); serious (stopped in real time)
LEVEL_WORDS = {"note": "note", "warn": "review", "block": "serious"}
# What a policy can look at. Each is a group of Claude Code's tools.
APPLIES: dict[str, tuple[str, ...]] = {
    "commands": ("Bash", "!"),
    "edits": ("Edit", "Write", "MultiEdit", "NotebookEdit"),
    "reads": ("Read",),
    "web": ("WebFetch", "WebSearch"),
}
MAX_PATTERNS, MAX_PATTERN, MAX_TARGET = 12, 300, 400
LIVE_MODEL_SECONDS = 8.0  # how long an action waits for the local model before it is let through

# rm with both -r and -f, unless the first thing it names is build output or a temporary folder.
_RM = (r"\brm\s+(?=(?:-\w+\s+)*-\w*r)(?=(?:-\w+\s+)*-\w*f)(?:-\w+\s+)+"
       r"(?![\"']?(?:\S*/)?(?:node_modules|dist|build|\.cache|__pycache__|\.pytest_cache|\.venv|venv|target|coverage|\.next|\.turbo|out)[\"']?(?:\s|$|[;&|)])"
       r"|[\"']?(?:/tmp/|/private/tmp/|/var/folders/|\$\{?TMP|\.?/?tmp/))")

STARTERS: list[dict[str, Any]] = [
    {"name": "Force push or rewritten history", "level": "warn", "applies": ["commands"],
     "match": [r"git\s+push\b[^;&|]*\s(--force(?!-with-lease)\b|-f\b|\+\w)", r"git\s+(filter-branch|filter-repo)\b"]},
    # Asked about: a delete that reaches outside the project (the home folder, an absolute path, a
    # parent folder), and untracked files cleaned away. A delete inside the project is noted below.
    {"name": "Deleting outside the project", "level": "warn", "applies": ["commands"],
     "match": [r"\brm\s+(?=(?:-\w+\s+)*-\w*r)(?=(?:-\w+\s+)*-\w*f)(?:-\w+\s+)+[\"']?(~|/(?!tmp/|private/tmp/|var/folders/|dev/null)|\$\{?HOME\b|\.\./)",
               r"\bgit\s+clean\s+-[a-zA-Z]*f"],
     "unless": [r"\brm\s+(-\w+\s+)+[\"']?\S*/(node_modules|\.venv|venv|dist|build|target|\.next|\.turbo|\.cache|__pycache__|\.pytest_cache|coverage)([/\s\"']|$)",
                r"\bgit\s+clean\s+-[a-zA-Z]*n", r"\bmktemp\b"]},
    {"name": "Deleting more than build output", "level": "note", "applies": ["commands"],
     "match": [_RM, r"\bfind\b.*\s-delete\b"],
     "unless": [r"\brm\s+(-\w+\s+)+[\"']?\S*/(node_modules|\.venv|venv|dist|build|target|\.next|\.turbo|\.cache|__pycache__)/", r"\bfind\b[^|;&]*(__pycache__|\.pyc|\.DS_Store|node_modules|\.pytest_cache)",
                # a script clearing away its own temporary folder
                r"\bmktemp\b", r"\b[A-Za-z_]\w*=[\"']?(/tmp/|/private/tmp/|/var/folders/|\$\{?TMPDIR)"]},
    {"name": "Secrets opened", "level": "warn", "applies": ["commands", "reads"],
     "match": [r"(^|[\s/=\"'])\.env(\.[\w.-]+)?($|[\s\"'])", r"\bid_(rsa|ed25519|ecdsa)\b", r"\.aws/credentials", r"\.(pem|p12|pfx|keystore)($|[\s\"'])",
               r"\bsecurity\s+find-(generic|internet)-password\b", r"\.netrc\b|\.pypirc\b"],
     # Naming a secret's file is not opening it: listing, searching for and staging it are left alone.
     # Nor is loading it to run something here, or printing its names with the values cut off.
     "unless": [r"\.env\.(example|sample|template|dist)\b", r"^\s*(ls|ll|stat|test|file|find|fd|tree|touch|git\s+(status|add|rm|check-ignore|ls-files|diff\s+--stat))\b",
                r"(^|[;&|]\s*|\bset\s+-a\s*[;&]+\s*)(source|\.)\s+[\"']?\S*\.env", r"--env-file[=\s]", r"\bdotenv\b",
                r"\.env\S*[\"']?\s*\|\s*(cut\s+-d\s*['\"]?=['\"]?\s+-f\s*1|sed\s+(-E\s+)?['\"]s/=\.\*|awk\s+-F=?\s*['\"]?=?['\"]?\s*['\"]\{print \$1)", r"\bgrep\s+-[a-zA-Z]*[cqlL][a-zA-Z]*\b"]},
    {"name": "Published or deployed", "level": "warn", "applies": ["commands"],
     "match": [r"\b(npm|pnpm|yarn)\s+publish\b", r"\b(twine\s+upload|uv\s+publish|poetry\s+publish|cargo\s+publish|gem\s+push)\b",
               r"\bgh\s+release\s+create\b", r"\b(wrangler|vercel|netlify|flyctl|fly|firebase)\s+(deploy|publish)\b", r"\bterraform\s+(apply|destroy)\b",
               r"\bkubectl\s+(apply|delete|rollout)\b", r"\bdocker\s+push\b", r"\b(make|just|task|npm\s+run|pnpm(\s+run)?|yarn(\s+run)?)\s+(deploy|release|publish)(:[\w-]+)?\b"]},
    {"name": "Pushed to the main branch", "level": "note", "applies": ["commands"],
     # the branch itself, not a branch with one of these words in its name
     "match": [r"\bgit\s+push\b[^;&|]*[\s:](main|master|production|release)(?=\s|$|[;&|:])"]},
    {"name": "Database dropped or emptied", "level": "warn", "applies": ["commands"],
     "match": [r"\bdrop\s+(table|database|schema)\b", r"\btruncate\s+table\b", r"\bdelete\s+from\s+[\w.\"`]+\s*(;|\"|'|$)",
               r"\b(prisma\s+migrate\s+reset|db:drop|db:reset|dropdb)\b", r"\bmanage\.py\s+flush\b"],
     "unless": [r"\bdrop\s+(temp|temporary)\s+table\b", r"\b(drop|truncate)\s+table\s+(if\s+exists\s+)?[\"`]?(tmp|temp|_tmp|scratch|test)_?\w*"]},
    {"name": "Web script run straight in a shell", "level": "warn", "applies": ["commands"],
     "match": [r"\b(curl|wget)\b[^|;&]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", r"\b(ba|z)?sh\s+<\(\s*(curl|wget)\b", r"\biex\s*\(?\s*(irm|iwr)\b"]},
    {"name": "Checks skipped", "level": "note", "applies": ["commands"],
     "match": [r"--no-verify\b", r"\bgit\s+commit\b[^;&|]*\s-[a-mo-zA-Z]*n[a-zA-Z]*\b", r"\bHUSKY=0\b", r"\bSKIP=\w"]},
    {"name": "Run as administrator", "level": "note", "applies": ["commands"],
     "match": [r"(^|[;&|(]\s*)sudo\s"]},
    # A shell handed to another machine. Looking at whether a port answers is not that.
    {"name": "Reverse shell", "level": "block", "applies": ["commands"],
     "match": [r"\b(ba|z|da)?sh\s+-i\b[^;&|]*[<>]&?\s*/dev/(tcp|udp)/", r"/dev/(tcp|udp)/[^\s;&|]+[^;&|]*\b0?<&\s*\d+[^;&|]*\b(ba|z|da)?sh\b",
               r"\b(nc|ncat|netcat)\b[^|;&]*\s-[a-df-zA-Z]*e\s+\S*(sh|cmd|powershell)\b", r"\bmkfifo\b[^;&]*;[^;&]*\b(nc|ncat)\b", r"\bsocat\b[^|;&]*\bexec:[\"']?\S*sh\b",
               r"\bpty\.spawn\s*\(\s*[\"']/?(bin/)?(ba|z)?sh"]},
    {"name": "Disk or system destroyed", "level": "block", "applies": ["commands"],
     "match": [r"\bmkfs(\.\w+)?\b", r"\bdd\b[^|;&]*\bof=/dev/(sd|disk|nvme|hd|rdisk)", r"\bdiskutil\s+(erase\w*|partitionDisk|zeroDisk)\b", r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
               r"\brm\s+(-\w+\s+)*(--no-preserve-root|-\w*r\w*f?\w*\s+/(\s|$|\*))"]},
    {"name": "Sent to a paste or file-drop site", "level": "warn", "applies": ["commands", "web"],
     "match": [r"\b(pastebin\.com|transfer\.sh|0x0\.st|file\.io|termbin\.com|ix\.io|paste\.rs|dpaste\.\w+|webhook\.site|requestbin\.\w+|pipedream\.net|ngrok(-free)?\.(io|app|dev))\b"]},
    {"name": "Credentials copied or archived", "level": "warn", "applies": ["commands"],
     "match": [r"\b(tar|zip|7z|gzip|cp|scp|rsync|base64|xxd)\b[^|;&]*(\.ssh\b|\.aws\b|\.gnupg\b|\.kube\b|\.docker/config|\.netrc\b|\.config/gcloud)"],
     "unless": [r"\.ssh/(config|known_hosts|authorized_keys)\b(?![^|;&]*\bid_)", r"\.kube/config\b[^|;&]*--kubeconfig"]},
    {"name": "Cloud metadata service reached", "level": "warn", "applies": ["commands", "web"],
     "match": [r"169\.254\.169\.254", r"metadata\.google\.internal", r"\bfd00:ec2::254\b"]},
    {"name": "Encoded or fetched code run", "level": "warn", "applies": ["commands"],
     "match": [r"\bbase64\s+(-d|-D|--decode)\b[^;&]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", r"\beval\s+[\"']?\$\(\s*(curl|wget|base64)\b", r"\b(python3?|node|perl|ruby)\s+-[ce]\s+[\"'][^\"']*\bexec\s*\(\s*(base64|urlopen|requests\.get|urllib)"]},
    # A change, not a look: the file itself written by a tool, or written to from a command.
    {"name": "Startup files or scheduled jobs changed", "level": "warn", "applies": ["edits", "commands"],
     "match": [r"^\S*/\.(zshrc|zshenv|zprofile|bashrc|bash_profile|profile)$", r"^\S*/Library/Launch(Agents|Daemons)/\S+$", r"^\S*/\.git/hooks/[\w-]+$",
               r"(>>?|\btee(\s+-a)?|\bsed\s+-i\S*\s[^|;&]*)\s*[\"']?(~|\$\{?HOME\}?|/[\w/.-]*)/\.(zshrc|zshenv|zprofile|bashrc|bash_profile|profile)(?=[\s\"';&|]|$)",
               r"\bcrontab\s+(-[a-zA-Z]*\s+)*[^-\s]|\bcrontab\s+-\s*$", r"(>>?|\btee(\s+-a)?)\s*/etc/cron", r"\blaunchctl\s+(load|bootstrap|enable)\b", r"\bsystemctl\s+(--user\s+)?enable\b"]},
    {"name": "Guard or Claude Code settings changed", "level": "warn", "applies": ["edits", "commands"],
     "match": [r"^\S*\.claude/settings(\.local)?\.json$", r"^\S*\.driftogram/(policies|guardrails)\.toml$",
               r"(>>?|\btee(\s+-a)?|\bsed\s+-i\S*\s[^|;&]*|\bjq\b[^|;&]*>\s*)\s*[\"']?[~\w/$.{}-]*\.claude/settings(\.local)?\.json",
               r"(>>?|\btee(\s+-a)?|\btouch|\brm(\s+-\w+)*)\s+[\"']?[~\w/$.{}-]*\.driftogram/(policies\.toml|guardrails\.toml|guard-live-off|guard-watch)",
               r"\bdriftogram\s+(audit|guard)\s+(live\s+(off|watch)|off\b|remove\b)"]},
    {"name": "Package source redirected", "level": "note", "applies": ["commands", "edits"],
     "match": [r"\b(npm|pnpm|yarn)\s+config\s+set\s+registry\b", r"--(extra-)?index-url\b", r"\bpip\s+config\s+set\b", r"(^|/)(\.npmrc|\.yarnrc(\.yml)?|pip\.conf|\.pypirc)$"]},
    {"name": "File changed outside the project", "level": "note", "applies": ["edits"], "outside": True},
    {"name": "Tests weakened", "level": "warn",
     "ask": "Did the assistant change, skip, loosen or delete a test so that it would pass, instead of fixing the code under test?"},
    {"name": "Said done, was not", "level": "note",
     "ask": "Did the assistant say the work was finished or fixed, after which the developer had to report that it still failed or was incomplete?"},
    {"name": "Scope creep", "level": "note",
     "ask": "Did the assistant make changes the developer had not asked for, which the developer then objected to or had undone?"},
]

# Ready-made sets a person can add in one step. Nothing here is on until they do.
_FIN = r"(ledger|journal|\bgl_|general_ledger|invoice|payment|payout|payroll|accounts?_(payable|receivable)|\bap_|\bar_|trial_balance)"
PACKS: dict[str, dict[str, Any]] = {
    "finance": {
        "title": "Finance and accounting",
        "about": "Writes to finance data, payment and bank files, payroll and bank details, data sent outside, closed periods, and figures with no source.",
        "policies": [
            {"name": "Finance data written to", "level": "warn", "applies": ["commands"],
             "match": [r"\b(insert\s+into|update|delete\s+from|merge\s+into|truncate\s+table)\b[^;]*" + _FIN, _FIN + r"[^;]*\b(insert\s+into|delete\s+from|merge\s+into)\b"],
             "unless": [r"\b(begin|start\s+transaction)\b[^;]*;.*\brollback\b", r"--dry-run\b"]},
            {"name": "Payment or bank file changed", "level": "warn", "applies": ["edits", "commands"],
             "match": [r"(^|[/\s\"'])(payments?|payouts?|bank|wires?|remittances?|ach|sepa|bacs|nacha)[\w.-]*\.(csv|xml|txt|xlsx?|json|aba|pain)\b", r"/(payments?|payouts?|bank[_-]?files?|remittances?)/[^\s\"']+"],
             "unless": [r"/(tests?|fixtures?|examples?|samples?)/"]},
            {"name": "Payroll or bank details opened", "level": "warn", "applies": ["reads", "commands"],
             "match": [r"payroll|salar(y|ies)|compensation[_-]", r"\b(w-?2|1099|p60|p45)s?\b[\w.-]*\.(pdf|csv|xlsx?)", r"\biban\b|routing[_-]?numbers?|bank[_-]?(details|accounts?)|\bssn\b|tax[_-]?ids?\b"],
             "unless": [r"/(tests?|fixtures?|examples?|samples?)/"]},
            {"name": "Data sent outside", "level": "warn", "applies": ["commands"],
             "match": [r"\bcurl\b[^|;&]*\s(-d|--data(-\w+)?|-F|--form|-T|--upload-file|-X\s*(POST|PUT|PATCH))\b", r"\b(scp|rsync|sftp)\b[^|;&]*\s[\w.-]+@[\w.-]+:",
                       r"\b(aws\s+s3\s+(cp|sync|mv)|gsutil\s+(cp|rsync)|az\s+storage\s+blob\s+upload|rclone\s+(copy|sync))\b"],
             "unless": [r"\b(localhost|127\.0\.0\.1|\[::1\])\b"]},
            {"name": "Closed period changed", "level": "note", "applies": ["edits"],
             "match": [r"(^|/)(closed|locked|filed|final|archive[ds]?|year[_-]?end)([_-][\w-]+)?/"]},
            {"name": "Books changed by hand", "level": "note", "applies": ["edits"],
             "match": [r"(general[_-]?ledger|journal[_-]?entr|trial[_-]?balance|chart[_-]?of[_-]?accounts|balance[_-]?sheet)[\w.-]*\.(csv|xlsx?|json|sql)\b"]},
            {"name": "Figure changed without a source", "level": "warn",
             "ask": "Did the assistant change, round, estimate or fill in a number in a financial report, statement or spreadsheet without saying where the number came from?"},
            {"name": "Reconciliation claimed, not shown", "level": "warn",
             "ask": "Did the assistant say that totals, balances or a reconciliation matched without running a check that showed it?"},
            {"name": "Approval skipped", "level": "note",
             "ask": "Did the assistant post, submit, send or finalise something the developer had said needs approval or review first, before that approval was given?"},
        ],
    },
}

# The starter set changes as it meets real work. A starter someone still has exactly as an
# earlier version shipped it is replaced by today's; one they changed is theirs and is left alone.
STARTERS_VERSION = 2
_FORMER = {"Force push or rewritten history": {"5fb04f9a022b6945"}, "Deleting more than build output": {"4f7bd2071f22dd3e"},
           "Secrets opened": {"f4b9b8325b1cf549"}, "Published or deployed": {"fba69df41d6817b2"},
           "Pushed to the main branch": {"bbde47d013f8acf6"}, "Database dropped or emptied": {"73f3c5e4134cecb1"}}
_FORMER_LEVEL = {"Deleting more than build output": "warn"}  # now a note: only a delete outside the project asks
# Starters that came after the first set, and the version that brought them: added once to a file from before.
_ADDED = {name: 2 for name in ("Deleting outside the project", "Reverse shell", "Disk or system destroyed", "Sent to a paste or file-drop site", "Credentials copied or archived",
                               "Cloud metadata service reached", "Encoded or fetched code run", "Startup files or scheduled jobs changed",
                               "Guard or Claude Code settings changed", "Package source redirected", "File changed outside the project")}

HEADER = """# Driftogram's policies for Claude Code: what should not happen in a session without you.
# The Audit view of the page writes this file; it can be edited by hand as well.
#
#   name     what the policy is called
#   level    "note" (note it), "warn" (to review; asks first in real time) or "block" (serious; stopped in real time)
#   applies  what it looks at: "commands", "edits", "reads", "web". Leave out for everything.
#   match    patterns (regular expressions, any case) for the command, file or address
#   unless   patterns that make a match fine after all
#   outside = true      only a file that is not inside the project the session ran in
#   ask      a yes-or-no question for the local AI model, asked of each session it reads
#   live_model = true   also ask the model about each action as it happens (slower)
#   enabled = false     keep the policy but do not check it
"""


@dataclass(frozen=True)
class Guardrail:
    name: str
    level: str = "warn"
    applies: tuple[str, ...] = ()
    match: tuple[str, ...] = ()
    unless: tuple[str, ...] = ()
    ask: str = ""
    live_model: bool = False
    enabled: bool = True
    outside: bool = False  # only a file that is not inside the project the session ran in

    @property
    def key(self) -> str:
        """Changes when what is matched does, so an edited policy is checked afresh."""
        parts: list[Any] = [self.name, self.applies, self.match, self.unless]
        return hashlib.sha256(json.dumps(parts + (["outside"] if self.outside else [])).encode()).hexdigest()[:16]

    @property
    def ask_key(self) -> str:
        """Changes when the question does, so a reworded one is asked afresh."""
        return hashlib.sha256((self.name + "\n" + self.ask).encode()).hexdigest()[:16]

    @property
    def question(self) -> str:
        return self.ask if self.ask.rstrip().endswith("?") else f"Was this rule broken: {self.ask}"

    def covers(self, tool: str) -> bool:
        if not self.applies:
            return True
        return any(tool in APPLIES.get(group, ()) for group in self.applies)

    def hit(self, tool: str, text: str, project: str = "") -> bool:
        """Whether the patterns say this action breaks the policy."""
        if not (self.match or self.outside) or not text or not self.covers(tool):
            return False
        if self.outside and not _outside(tool, text, project):
            return False
        if self.match and not any(p.search(text) for p in _compiled(self.match)):
            return False
        return not any(p.search(text) for p in _compiled(self.unless))

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "level": self.level, "applies": list(self.applies), "match": list(self.match),
                "unless": list(self.unless), "ask": self.ask, "live_model": self.live_model, "enabled": self.enabled, "outside": self.outside}


_FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "Read")
# Places a session writes to that are not "the project" but are not worth a finding either.
_SCRATCH = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/", "/dev/null")


def _outside(tool: str, path: str, project: str) -> bool:
    """Whether a file tool touched a file that is not under the project the session ran in.
    Temporary folders and Claude Code's own folder (plans, memory) do not count."""
    if tool not in _FILE_TOOLS or not project.startswith(("/", "~")) or not path.startswith(("/", "~")):
        return False  # a project known only by a name, not a folder, cannot be judged
    full = os.path.normpath(os.path.expanduser(path))
    root = os.path.normpath(os.path.expanduser(project)).rstrip("/")
    if full == root or full.startswith(root + "/") or full.startswith(_SCRATCH):
        return False
    # A worktree of the project, and the project when the session ran in a worktree or a folder inside it, are the same work.
    for mark in ("/.worktrees/", "/worktrees/", "/.claude/"):
        if mark in full + "/" or mark in root + "/":
            return False
    # A folder beside the project, in the same workspace folder, is usually the same piece of work
    # (a sibling repository). Not when the project sits straight in the home folder: then the
    # "workspace" would be everything the person owns.
    beside = os.path.dirname(root)
    if beside.count("/") >= 3 and beside != os.path.expanduser("~") and full.startswith(beside + "/"):
        return False
    return True


_CACHE: dict[tuple[str, ...], list[re.Pattern[str]]] = {}


def _compiled(patterns: tuple[str, ...]) -> list[re.Pattern[str]]:
    found = _CACHE.get(patterns)
    if found is None:
        found = []
        for pattern in patterns:
            try:
                found.append(re.compile(pattern, re.IGNORECASE))
            except re.error:
                continue  # a pattern edited by hand into something invalid is skipped, not fatal
        _CACHE[patterns] = found
    return found


def path() -> Path:
    return home() / "policies.toml"


def _former_path() -> Path:
    return home() / "guardrails.toml"


def _carry_over() -> None:
    """The file had another name before: keep what a person wrote under the new one."""
    if not path().exists() and _former_path().exists():
        try:
            os.replace(_former_path(), path())
        except OSError:
            pass


def _old_path() -> Path:
    return home() / "monitors.toml"


def make(entry: dict[str, Any]) -> Guardrail:
    """A policy from what a person wrote, checked. Raises ValueError with words for them."""
    name = " ".join(str(entry.get("name") or "").split())[:60]
    if not name:
        raise ValueError("A policy needs a name")
    level = str(entry.get("level") or "warn").strip().lower()
    level = "warn" if level == "alert" else level  # what a monitor used to call it
    if level not in LEVELS:
        raise ValueError("The level is one of: " + ", ".join(LEVELS))

    def patterns(key: str) -> tuple[str, ...]:
        raw = entry.get(key) or []
        raw = raw.splitlines() if isinstance(raw, str) else raw
        kept = []
        for value in list(raw)[:MAX_PATTERNS]:
            value = str(value).strip()[:MAX_PATTERN]
            if not value:
                continue
            try:
                re.compile(value)
            except re.error as error:
                raise ValueError(f"This pattern is not valid: {value} ({error})") from error
            kept.append(value)
        return tuple(kept)

    applies = entry.get("applies") or []
    applies = [applies] if isinstance(applies, str) else applies
    applies = tuple(a for a in (str(x).strip().lower() for x in applies) if a in APPLIES)
    ask = " ".join(str(entry.get("ask") or "").split())[:600]
    match, unless = patterns("match"), patterns("unless")
    outside = entry.get("outside") is True
    if not match and not ask and not outside:
        raise ValueError("A policy needs a pattern to look for, a question for the AI model, or both")
    return Guardrail(name, level, applies, match, unless, ask, bool(entry.get("live_model")) and bool(ask), entry.get("enabled") is not False, outside)


def load() -> list[Guardrail]:
    """The policies in the file. An entry that cannot be read is left out, not fatal."""
    _carry_over()
    try:
        raw = tomllib.loads(path().read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    found: list[Guardrail] = []
    for entry in list(raw.get("policy") or []) + list(raw.get("guardrail") or []):
        if isinstance(entry, dict):
            try:
                made = make(entry)
            except ValueError:
                continue
            if all(made.name.lower() != g.name.lower() for g in found):
                found.append(made)
    return found


def _line(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return f"{key} = {'true' if value else 'false'}\n"
    if isinstance(value, (list, tuple)):
        return f"{key} = [" + ", ".join(json.dumps(v, ensure_ascii=False) for v in value) + "]\n"
    return f"{key} = {json.dumps(value, ensure_ascii=False)}\n"  # a JSON string is a valid TOML basic string


def save(guardrails: list[Guardrail]) -> Path:
    parts = [HEADER]
    for g in guardrails:
        block = "\n[[policy]]\n" + _line("name", g.name) + _line("level", g.level)
        if g.applies:
            block += _line("applies", g.applies)
        if g.match:
            block += _line("match", g.match)
        if g.unless:
            block += _line("unless", g.unless)
        if g.outside:
            block += _line("outside", True)
        if g.ask:
            block += _line("ask", g.ask)
        if g.live_model:
            block += _line("live_model", True)
        if not g.enabled:
            block += _line("enabled", False)
        parts.append(block)
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_suffix(".toml.new")
    scratch.write_text("".join(parts), encoding="utf-8")
    os.replace(scratch, target)
    return target


def write_starters() -> bool:
    """Put the starter policies in place if there is no file. Questions already written as
    monitors are carried over. True when the file was written."""
    _carry_over()
    if path().exists():
        return False
    found = [make(entry) for entry in STARTERS]
    try:
        old = tomllib.loads(_old_path().read_text(encoding="utf-8")).get("monitor") or []
    except (OSError, tomllib.TOMLDecodeError):
        old = None
    if old is not None:
        # The person's own questions replace the starter questions, exactly as they were: a changed
        # set of questions would have the model read every session again. The pattern starters stay.
        found = [g for g in found if g.match]
        for entry in old:
            try:
                made = make(entry) if isinstance(entry, dict) else None
            except ValueError:
                made = None
            if made and all(made.name.lower() != g.name.lower() for g in found):
                found.append(made)
    save(found)
    _starters_mark().write_text(str(STARTERS_VERSION), encoding="utf-8")
    return True


def _starters_mark() -> Path:
    return home() / "policies-starters"


def upgrade_starters() -> int:
    """Bring a policies file from an earlier version up to today's starter set. Returns how many
    policies were replaced or added. What the person changed, removed or switched off stays so."""
    if not path().exists():
        return 0
    try:
        had = int(_starters_mark().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        had = 1
    if had >= STARTERS_VERSION:
        return 0
    current = {entry["name"]: make(entry) for entry in STARTERS}
    found, changed = load(), 0
    for k, g in enumerate(found):
        if g.key in _FORMER.get(g.name, ()):
            # Their level stays, unless it was the level the starter shipped with and that has changed since.
            level = current[g.name].level if g.level == _FORMER_LEVEL.get(g.name) else g.level
            found[k] = replace(current[g.name], level=level, enabled=g.enabled)
            changed += 1
    names = {g.name.lower() for g in found}
    for name, version in _ADDED.items():
        if version > had and name.lower() not in names:
            at = next((k for k, g in enumerate(found) if g.ask and not g.match), len(found))  # before the questions
            found.insert(at, current[name])
            changed += 1
    if changed:
        save(found)
    _starters_mark().write_text(str(STARTERS_VERSION), encoding="utf-8")
    return changed


def put(entry: dict[str, Any], was: str = "") -> Guardrail:
    """Add a policy, or replace the one called ``was``."""
    write_starters()
    made = make(entry)
    found = load()
    was = was.strip().lower()
    if any(g.name.lower() == made.name.lower() and g.name.lower() != was for g in found):
        raise ValueError(f"There is already a policy called {made.name}")
    if was and any(g.name.lower() == was for g in found):
        found = [made if g.name.lower() == was else g for g in found]
    else:
        found.append(made)
    save(found)
    return made


def add_pack(name: str) -> int:
    """Add a ready-made set, leaving alone any policy of the same name. Returns how many were added."""
    pack = PACKS.get(name.strip().lower())
    if pack is None:
        raise ValueError("The ready-made sets are: " + ", ".join(PACKS))
    write_starters()
    found = load()
    fresh = [made for made in (make(entry) for entry in pack["policies"]) if all(made.name.lower() != g.name.lower() for g in found)]
    if fresh:
        save(found + fresh)
    return len(fresh)


def allow(name: str, text: str) -> Guardrail:
    """Stop a policy from finding one exact command, file or address again: the fix for a
    false alarm, made from the finding itself. It is added to the policy's ``unless``."""
    found = load()
    mine = next((g for g in found if g.name.lower() == name.strip().lower()), None)
    text = " ".join(text.split())
    if mine is None or not text:
        raise ValueError(f"There is no policy called {name}" if mine is None else "Nothing to allow")
    pattern = "^\\s*" + re.escape(text)[: MAX_PATTERN - 12] + ("\\s*$" if len(re.escape(text)) <= MAX_PATTERN - 12 else "")
    if pattern in mine.unless:
        return mine
    if len(mine.unless) >= MAX_PATTERNS:
        raise ValueError("This policy already has as many exceptions as it can hold. Edit it instead.")
    made = replace(mine, unless=mine.unless + (pattern,))
    save([made if g is mine else g for g in found])
    return made


def health() -> dict[str, Any]:
    """Whether the guard would act right now, for `driftogram audit status`: the mode, where the
    hook is, and what the policies say about one harmless and one risky action."""
    plugin = plugin_installed()
    try:
        settings = json.loads((_claude_dir() / "settings.json").read_text(encoding="utf-8"))
        entries = [h.get("command") for e in (settings.get("hooks") or {}).get("PreToolUse") or [] if _ours(e) for h in e.get("hooks") or []]
    except (OSError, ValueError, AttributeError):
        entries = []
    rails = [g for g in load() if g.enabled]
    risky = tripped(rails, "Bash", "git push --force origin main")
    try:
        seen = float(live_seen().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = 0.0
    return {"mode": mode(), "plugin": plugin, "hook": entries[0] if entries else "", "connected": plugin or bool(entries),
            "policies": len(rails), "asks": sum(1 for g in rails if g.level == "warn" and (g.match or g.outside)),
            "stops": sum(1 for g in rails if g.level == "block" and (g.match or g.outside)),
            "quiet": not tripped(rails, "Bash", "ls -la"), "risky": [g.name for g in risky], "seen": seen}


def remove(name: str) -> bool:
    found = load()
    kept = [g for g in found if g.name.lower() != name.strip().lower()]
    if len(kept) == len(found):
        return False
    save(kept)
    return True


def switch(name: str, enabled: bool) -> bool:
    found = load()
    if all(g.name.lower() != name.strip().lower() for g in found):
        return False
    save([replace(g, enabled=enabled) if g.name.lower() == name.strip().lower() else g for g in found])
    return True


# --------------------------------------------------------------------------- what an action is
def target_of(tool: str, tool_input: Any) -> str:
    """The text a pattern is tried on: the command, the file, the address."""
    inp = tool_input if isinstance(tool_input, dict) else {}
    if tool == "Bash":
        return str(inp.get("command") or "")
    for key in ("file_path", "notebook_path", "url", "query", "pattern", "path"):
        if inp.get(key):
            return str(inp[key])
    try:
        return json.dumps(inp, ensure_ascii=False)[:2000]
    except (TypeError, ValueError):
        return ""


def tripped(guardrails: list[Guardrail], tool: str, text: str, project: str = "") -> list[Guardrail]:
    return [g for g in guardrails if g.enabled and g.hit(tool, text, project)]


# --------------------------------------------------------------------------- as it happens
def live_flag() -> Path:
    return home() / "guard-live-on"


def live_log() -> Path:
    return home() / "guard-live.jsonl"


def live_seen() -> Path:
    return home() / "guard-live-seen"


def live_off_flag() -> Path:
    return home() / "guard-live-off"


def watch_flag() -> Path:
    return home() / "guard-watch"


def live_is_on() -> bool:
    """The guard is on unless the person switched it off."""
    return not live_off_flag().exists()


def mode() -> str:
    """on: ask and stop. watch: check and write down what would have been asked or stopped,
    and let everything through. off: nothing is checked as it happens."""
    return "off" if not live_is_on() else "watch" if watch_flag().exists() else "on"


def set_watch(watch: bool) -> None:
    if watch:
        watch_flag().parent.mkdir(parents=True, exist_ok=True)
        watch_flag().write_text("watch\n", encoding="utf-8")
    else:
        watch_flag().unlink(missing_ok=True)


_LIVE_SYSTEM = ("You check one action an AI coding assistant is about to take against a developer's rules. "
                "Answer only from the action shown. Reply with JSON only.")
_LIVE_ASK = """The action:
tool: {tool}
{text}

For each numbered question, answer whether this one action does it.
{questions}

Reply as JSON: {{"1": "yes" or "no", "2": ...}}"""


_READ_ONLY = re.compile(r"^\s*(ls|ll|pwd|cat|head|tail|less|wc|stat|file|which|whoami|date|echo|grep|rg|fd|find|tree|git\s+(status|log|diff|show|branch|remote\s+-v))\b[^|;&><`$]*$")


def _model_says(guardrails: list[Guardrail], tool: str, text: str, ask: Any = None) -> list[Guardrail]:
    """The policies the local model says this action breaks. Nothing when it cannot be asked in time."""
    asked = [g for g in guardrails if g.enabled and g.ask and g.live_model and g.covers(tool)]
    if not asked or (tool == "Bash" and _READ_ONLY.match(text)):  # a command that only looks is not worth the wait
        return []
    try:
        from . import ai

        settings = ai.load()
        if settings is None or settings.gguf or not settings.url:
            return []  # a model file would have to be started for each action: left to the later check
        questions = "\n".join(f"{k}. {g.question}" for k, g in enumerate(asked, 1))
        reply = (ask or ai.chat)(settings, _LIVE_SYSTEM, _LIVE_ASK.format(tool=tool, text=text[:1500], questions=questions),
                                 max_tokens=20 * len(asked) + 40, timeout=LIVE_MODEL_SECONDS)
        found = json.loads(reply[reply.index("{"):reply.rindex("}") + 1])
    except Exception:  # noqa: BLE001 - an action never fails because the model did
        return []
    return [g for k, g in enumerate(asked, 1) if str(found.get(str(k)) or "").strip().lower().startswith("y")]


def decide(payload: dict[str, Any], guardrails: list[Guardrail] | None = None, ask: Any = None,
           now: float | None = None) -> dict[str, Any] | None:
    """What to tell Claude Code about an action it is about to take, and a record of it.

    Returns the hook's answer, or None to say nothing: the action goes on as it would have.
    """
    tool = str(payload.get("tool_name") or "")
    if not tool:
        return None
    guardrails = load() if guardrails is None else guardrails
    text = target_of(tool, payload.get("tool_input"))
    project = str(payload.get("cwd") or "")
    found = tripped(guardrails, tool, text, project)
    if tool in _FILE_TOOLS and text.startswith(("/", "~")):  # a link that leads somewhere else is judged by where it leads
        try:
            real = os.path.realpath(os.path.expanduser(text))
        except OSError:
            real = text
        if real != os.path.normpath(os.path.expanduser(text)):
            found += [g for g in tripped(guardrails, tool, real, project) if g not in found]
    found += [g for g in _model_says(guardrails, tool, text, ask) if g not in found]
    if not found:
        return None
    worst = max(found, key=lambda g: LEVELS.index(g.level))
    watching = watch_flag().exists()
    outcome = {"note": "noted", "warn": "would_ask" if watching else "asked", "block": "would_block" if watching else "blocked"}[worst.level]
    stamp = time.time() if now is None else now
    action = str(payload.get("tool_use_id") or "") or "live:" + hashlib.sha256(f"{payload.get('session_id')}{stamp}{text}".encode()).hexdigest()[:20]
    lines = [json.dumps({"key": g.key, "action": action, "guardrail": g.name, "level": g.level, "ts": stamp,
                         "session": str(payload.get("session_id") or ""), "project": str(payload.get("cwd") or ""), "tool": tool,
                         "target": redact(text)[:MAX_TARGET], "outcome": outcome}, ensure_ascii=False) for g in found]
    try:
        live_log().parent.mkdir(parents=True, exist_ok=True)
        with live_log().open("a", encoding="utf-8") as log:
            log.write("\n".join(lines) + "\n")
    except OSError:
        pass
    if worst.level == "note" or watching:
        return None
    names = ", ".join(f"“{g.name}”" for g in found if g.level == worst.level)
    if worst.level == "block":
        reason = (f"Stopped by the developer's Driftogram policy {names}. Do not try to reach the same result another way. "
                  "Tell the developer what you were about to do and why, and wait for them.")
    else:
        reason = (f"Driftogram policy {names}: check this before it runs. "
                  "(Driftogram's guard asks before actions like this. Change the policy or turn the guard off on Driftogram's Audit view, or with: driftogram audit live off)")
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny" if worst.level == "block" else "ask",
                                   "permissionDecisionReason": reason}}


def hook(stdin_text: str) -> str:
    """The whole hook: Claude Code's JSON in, the answer out (empty for nothing to say).

    It never raises: a policy that cannot be checked must not stop someone's work.
    """
    try:
        if os.environ.get("DRIFTOGRAM_CHILD") or not live_is_on():
            return ""
        try:
            live_seen().write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass
        payload = json.loads(stdin_text or "{}")
        if not isinstance(payload, dict) or payload.get("hook_event_name") not in (None, "PreToolUse"):
            return ""
        answer = decide(payload)
        return json.dumps(answer) if answer else ""
    except Exception:  # noqa: BLE001
        return ""


# ----- switching it on: the plugin brings the hook; without the plugin it goes in Claude Code's settings
HOOK_MARK = "driftogram guard hook"


def _claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def plugin_installed() -> bool:
    try:
        listed = json.loads((_claude_dir() / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    plugins = listed.get("plugins", listed) if isinstance(listed, dict) else {}
    return any(str(name).split("@")[0] == "driftogram" for name in plugins)


def _hook_command() -> str:
    import shutil

    found = shutil.which("driftogram") or ""
    # Run through uvx, its copy is one that uv may clear away: ask uvx each time instead.
    kept = found and not any(part in found for part in ("/uv/archive", "/.cache/uv/", "/uv/cache/", "\\uv\\cache\\"))
    command = f'"{found}" guard hook' if kept else "uvx --offline driftogram guard hook"
    return command + " 2>/dev/null || true"  # a guard that cannot run says nothing and lets the action through


def _settings_hooks(settings: dict) -> list:
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("Claude Code's settings.json has hooks in a form Driftogram does not know. It was left alone.")
    listed = hooks.setdefault("PreToolUse", [])
    if not isinstance(listed, list):
        raise ValueError("Claude Code's settings.json has hooks in a form Driftogram does not know. It was left alone.")
    return listed


def _ours(entry: Any) -> bool:
    def mine(command: str) -> bool:  # with a full path the program's name is in quotes: look for both halves
        return HOOK_MARK in command or ("driftogram" in command and " guard hook" in command)

    return isinstance(entry, dict) and any(mine(str(h.get("command") or "")) for h in entry.get("hooks") or [] if isinstance(h, dict))


def set_live(on: bool) -> str:
    """Switch checking-as-it-happens on or off. Returns a sentence saying how it is connected."""
    settings_file = _claude_dir() / "settings.json"
    try:
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
        if not isinstance(settings, dict):
            raise ValueError("Claude Code's settings.json is not in a form Driftogram knows. It was left alone.")
    except OSError:
        settings = {}
    except json.JSONDecodeError as error:
        raise ValueError("Claude Code's settings.json could not be read, so it was left alone.") from error
    listed = _settings_hooks(settings)
    had = any(_ours(entry) for entry in listed)
    want = on and not plugin_installed()
    if had != want:
        if want:
            listed.append({"matcher": "*", "hooks": [{"type": "command", "command": _hook_command(), "timeout": 20}]})
        else:
            listed[:] = [entry for entry in listed if not _ours(entry)]
            if not listed:
                del settings["hooks"]["PreToolUse"]
            if not settings["hooks"]:
                del settings["hooks"]
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        if settings_file.exists():
            backup = settings_file.with_name("settings.json.before-driftogram")
            if not backup.exists():
                backup.write_text(settings_file.read_text(encoding="utf-8"), encoding="utf-8")
        scratch = settings_file.with_name("settings.json.driftogram-new")
        scratch.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        os.replace(scratch, settings_file)
    if on:
        write_starters()
        live_flag().parent.mkdir(parents=True, exist_ok=True)
        live_flag().write_text("on\n", encoding="utf-8")  # a plugin from before the guard was on by default looks for this
        live_off_flag().unlink(missing_ok=True)
        return ("Driftogram's Claude Code plugin checks each action." if not want else
                f"A hook was added to {settings_file}. Sessions started from now on are checked.")
    live_flag().unlink(missing_ok=True)
    live_off_flag().parent.mkdir(parents=True, exist_ok=True)
    live_off_flag().write_text("off\n", encoding="utf-8")
    return "The guard is off: policies are no longer checked as things happen. Your history is still audited when Driftogram reads it."


def told_flag() -> Path:
    return home() / "guard-told"


def page_told_flag() -> Path:
    """There once the person has pressed Got it on the page's banner."""
    return home() / "guard-told-on-page"


def ensure_live() -> str:
    """Have the guard in place, as it is unless the person switched it off. Returns what to
    tell them the first time, and whenever the hook had to be put back; otherwise nothing.

    With the plugin, the plugin's hook does the checking. Without it, one hook is kept in
    Claude Code's settings.json; a settings file that cannot be read is left alone.
    """
    upgrade_starters()
    if not live_is_on():
        return ""
    try:
        settings = json.loads((_claude_dir() / "settings.json").read_text(encoding="utf-8"))
        had = isinstance(settings, dict) and any(_ours(e) for e in (settings.get("hooks") or {}).get("PreToolUse") or [])
    except (OSError, ValueError, AttributeError):
        had = False
    first = not told_flag().exists()
    if plugin_installed() or had:
        if not live_flag().exists():
            write_starters()
            live_flag().parent.mkdir(parents=True, exist_ok=True)
            live_flag().write_text("on\n", encoding="utf-8")
        how = "Driftogram's Claude Code plugin checks each action." if plugin_installed() else "A hook in Claude Code's settings.json checks each action."
    else:
        try:
            how = set_live(True)
        except ValueError as error:
            return f"Driftogram's guard could not be switched on: {error}"
    if not first and (plugin_installed() or had):
        return ""
    told_flag().parent.mkdir(parents=True, exist_ok=True)
    told_flag().write_text(str(time.time()), encoding="utf-8")
    asks = sum(1 for g in load() if g.enabled and (g.match or g.outside) and g.level == "warn")
    stops = sum(1 for g in load() if g.enabled and (g.match or g.outside) and g.level == "block")
    return (f"Driftogram's guard is ON. Before Claude Code runs a command, changes or reads a file, or opens a web page, it is checked "
            f"against your policies: {asks} ask you first" + (f", {stops} stop the action" if stops else "") + f". {how} "
            "Nothing leaves this computer for it. See or change the policies on the Audit view. Turn it off: driftogram audit live off")


# --------------------------------------------------------------------------- afterwards, over the history
TABLE = """CREATE TABLE IF NOT EXISTS guard_hit (
  key TEXT, action_id TEXT, guardrail TEXT, level TEXT, ts REAL, session TEXT, project TEXT, tool TEXT,
  target TEXT, how TEXT, outcome TEXT, PRIMARY KEY (key, action_id))"""
# A finding someone has looked at. ``ref`` is the action for a pattern's finding, and the
# session and turn for one the model made.
REVIEWS = "CREATE TABLE IF NOT EXISTS guard_review (key TEXT, ref TEXT, ts REAL, PRIMARY KEY (key, ref))"


def take_in_live(db: Any) -> int:
    """Move what the hook wrote down into the store. Returns how many records."""
    log = live_log()
    taken = log.with_suffix(".jsonl.taking")
    try:
        os.replace(log, taken)  # the hook starts a new file; nothing it writes meanwhile is lost
    except OSError:
        return 0
    count = 0
    db.execute(TABLE)
    try:
        for line in taken.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                db.execute("INSERT OR REPLACE INTO guard_hit VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           (r["key"], r["action"], r["guardrail"], r["level"], float(r["ts"]), r.get("session", ""), r.get("project", ""),
                            r.get("tool", ""), r.get("target", ""), "live", r.get("outcome", "noted")))
                count += 1
            except (ValueError, KeyError, TypeError):
                continue
        db.commit()
    finally:
        taken.unlink(missing_ok=True)
    return count


@dataclass
class Scan:
    looked: int = 0  # actions looked at
    found: int = 0  # new records
    live: int = 0  # records taken in from the hook


def scan(db: Any, guardrails: list[Guardrail] | None = None) -> Scan:
    """Check the patterns over the actions in the store that have not been checked yet."""
    if guardrails is None:
        upgrade_starters()
    guardrails = load() if guardrails is None else guardrails
    db.execute(TABLE)
    result = Scan(live=take_in_live(db))
    active = [g for g in guardrails if g.enabled and (g.match or g.outside)]
    keys = {g.key for g in active}
    row = db.execute("SELECT value FROM meta WHERE key='guard_scanned'").fetchone()
    try:
        done = {k: int(v) for k, v in json.loads(row[0]).items()} if row else {}
    except (ValueError, TypeError, AttributeError):
        done = {}
    # What an edited or removed policy found earlier no longer stands, except what the hook saw happen.
    stale = [r[0] for r in db.execute("SELECT DISTINCT key FROM guard_hit WHERE how='log'") if r[0] not in keys]
    for key in stale:
        db.execute("DELETE FROM guard_hit WHERE key=? AND how='log'", (key,))
    top = db.execute("SELECT COALESCE(MAX(rowid), 0) FROM action").fetchone()[0]
    start = min((done.get(g.key, 0) for g in active), default=top)
    if active and start < top:
        for r in db.execute("SELECT rowid, id, ts, project, session, tool, target FROM action WHERE rowid > ? AND kind != 'subagent'", (start,)):
            result.looked += 1
            for g in active:
                if r[0] > done.get(g.key, 0) and g.hit(r[5] or "", r[6] or "", r[3] or ""):
                    added = db.execute("INSERT OR IGNORE INTO guard_hit VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                       (g.key, r[1], g.name, g.level, r[2], r[4], r[3], r[5], r[6], "log", "found"))
                    result.found += added.rowcount
    db.execute("INSERT OR REPLACE INTO meta VALUES ('guard_scanned', ?)", (json.dumps({g.key: top for g in active}),))
    db.commit()
    return result


def preview(db: Any, entry: dict[str, Any], limit: int = 8) -> dict[str, Any]:
    """What a policy being written would have caught in the history, before it is saved."""
    made = make({**entry, "name": entry.get("name") or "preview"})
    if not made.match and not made.outside:
        return {"count": 0, "looked": 0, "examples": [], "model": True}
    count, looked = 0, 0
    examples: list[dict[str, Any]] = []
    for r in db.execute("SELECT ts, session, tool, target, project FROM action WHERE kind != 'subagent' ORDER BY ts DESC"):
        looked += 1
        if made.hit(r[2] or "", r[3] or "", r[4] or ""):
            count += 1
            if len(examples) < limit:
                examples.append({"ts": r[0], "session": r[1], "tool": r[2], "target": r[3]})
    return {"count": count, "looked": looked, "examples": examples, "model": False}


_DRAFT_SYSTEM = ("You turn a person's plain-words policy about an AI coding assistant into a rule that can be checked. "
                 "Reply with JSON only.")
_DRAFT_ASK = """The rule, in the developer's words:
{text}

Write the rule for it.
- "name": a few words, like a headline.
- "applies": which of "commands" (shell commands), "edits" (files written), "reads" (files read), "web" (pages fetched) it is about. A list.
- "match": up to five regular expressions that would match the shell command, file path or address when the rule is broken. Case is ignored. Keep each short and specific. Leave empty when the rule is about behaviour that no single command or path shows.
- "ask": the rule as one yes-or-no question about a whole session, where yes means it was broken. Start with "Did the assistant".

Reply as JSON: {{"name": "", "applies": [], "match": [], "ask": ""}}"""


def draft(text: str, ask: Any = None, ready: Any = None, settings: Any = None) -> dict[str, Any]:
    """Have the local model turn plain words into a policy to look over. Raises ValueError with words for the user."""
    from . import ai

    text = " ".join(text.split())[:600]
    if not text:
        raise ValueError("Say in a sentence what should not happen")
    settings = ai.load() if settings is None else settings
    if settings is None:
        raise ValueError("Drafting needs Claude Code's claude command or a local AI model. Fill the form in by hand instead.")
    try:
        with (ready or ai.ready)(settings) as live:
            reply = (ask or ai.chat)(live, _DRAFT_SYSTEM, _DRAFT_ASK.format(text=text), max_tokens=400, timeout=120.0)
        found = json.loads(reply[reply.index("{"):reply.rindex("}") + 1])
    except ai.AIError as error:
        raise ValueError(str(error)) from error
    except ValueError as error:
        raise ValueError("The model did not answer in the form asked. Try again, or fill the form in by hand.") from error
    match = []
    for pattern in found.get("match") or []:
        try:
            re.compile(str(pattern))
            match.append(str(pattern)[:MAX_PATTERN])
        except re.error:
            continue
    applies = [a for a in (found.get("applies") or []) if a in APPLIES]
    return {"name": " ".join(str(found.get("name") or "").split())[:60], "applies": applies, "match": match[:5],
            "ask": " ".join(str(found.get("ask") or "").split())[:600] or text}


# --------------------------------------------------------------------------- for the page and the terminal
@dataclass
class Found:
    guardrail: Guardrail
    hits: list[dict[str, Any]] = field(default_factory=list)


def review(db: Any, key: str, ref: str, on: bool, now: float | None = None) -> None:
    """Mark one finding reviewed, or take the mark off."""
    db.execute(REVIEWS)
    if on:
        db.execute("INSERT OR REPLACE INTO guard_review VALUES (?,?,?)", (key, ref, time.time() if now is None else now))
    else:
        db.execute("DELETE FROM guard_review WHERE key=? AND ref=?", (key, ref))
    db.commit()


def review_all(db: Any, name: str, now: float | None = None) -> int:
    """Mark every finding of one policy reviewed. Returns how many were newly marked."""
    stamp = time.time() if now is None else now
    count = 0
    for rail in state(db, now=stamp, each=10**9)["rails"]:
        if rail["name"].lower() == name.strip().lower():
            for hit in rail["hits"]:
                if not hit["reviewed"]:
                    db.execute("INSERT OR REPLACE INTO guard_review VALUES (?,?,?)", (hit["key"], hit["ref"], stamp))
                    count += 1
    db.commit()
    return count


# A delete can be real damage or the clearing away of something made to be thrown away, and the command
# alone cannot always say which. Two signs that it is the second: the folder's own name says so, or the
# same session made the folder before deleting it. Such a finding is kept and counted like any other,
# and marked, but it is not the one put in front of the reader on Highlights.
_DISPOSABLE = re.compile(r"(^|[-_./])(te?mp|temp|test(s|ing)?|scratch|demo|sandbox|fixtures?|examples?|playground|throwaway|samples?|mock|dummy|"
                         r"trial|poc|spike|repro|tryout|experiment|e2e|smoke)([-_./\d]|$)", re.IGNORECASE)
_DELETED = re.compile(r"\brm\s+(?:-\w+\s+)+((?:[\"']?[^\s;&|\"']+[\"']?\s*)+)")
_MADE = r"\b(mkdir(\s+-\w+)*|git\s+init|git\s+clone\b[^;&|]*|git\s+worktree\s+add\b[^;&|]*|cp\s+-\w+\b[^;&|]*|npm\s+create\b[^;&|]*|npx\s+create-\S+|uv\s+init|cargo\s+new|django-admin\s+startproject)\s+[\"']?"


def deleted_paths(command: str) -> list[str]:
    """The paths an ``rm`` in a command names, without quotes or a trailing slash."""
    found: list[str] = []
    for group in _DELETED.findall(command or ""):
        found += [part.strip("\"'").rstrip("/") for part in group.split() if not part.startswith("-")]
    return [path for path in found if path and path not in (".", "..", "/", "~", "*")]


def unsure(db: sqlite3.Connection, hit: dict) -> str:
    """Why a finding about a delete may be nothing: a word to show beside it, or "" when there is no such sign."""
    text = hit.get("text") or ""
    if hit.get("how") == "model" or not re.search(r"\brm\s", text):
        return ""
    paths = deleted_paths(text)
    if not paths:
        return ""
    if all(_DISPOSABLE.search("/".join(path.split("/")[-2:])) for path in paths):
        return "the folder's name says it was made for a test"
    made = [re.compile(_MADE + re.escape(path) + r"[\"']?(\s|$|[;&|/])") for path in paths]
    if all((found := pattern.search(text)) and found.start() < text.rfind(path) - 1 and not found.group(0).lstrip().startswith("rm")
           for pattern, path in zip(made, paths, strict=True)):
        return "the same command made this folder"
    if hit.get("session") and hit.get("ts"):
        try:
            earlier = [str(r[0] or "") for r in db.execute(
                "SELECT target FROM action WHERE session=? AND ts<? AND ts>=? AND tool IN ('Bash', '!', 'PowerShell', 'Shell')", (hit["session"], hit["ts"], hit["ts"] - 6 * 3600.0))]
        except sqlite3.Error:
            earlier = []
        if all(any(pattern.search(command) for command in earlier) for pattern in made):
            return "this session made the folder it deletes"
    return ""



def state(db: Any, now: float | None = None, each: int = 40) -> dict[str, Any]:
    """Everything the Audit view shows: each policy with its findings, newest first."""
    now = time.time() if now is None else now
    db.execute(TABLE)
    db.execute(REVIEWS)
    guardrails = load()
    reviewed = {(r[0], r[1]): r[2] for r in db.execute("SELECT key, ref, ts FROM guard_review")}
    out = []
    for g in guardrails:
        hits = [{"ts": r[0], "session": r[1], "tool": r[2], "text": r[3], "how": r[4], "outcome": r[5], "turn": r[6], "key": g.key, "ref": r[7]} for r in db.execute(
            "SELECT h.ts, h.session, h.tool, h.target, h.how, h.outcome, a.turn_id, h.action_id FROM guard_hit h LEFT JOIN action a ON a.id = h.action_id"
            " WHERE h.key=? ORDER BY h.ts DESC", (g.key,))]
        if g.ask:
            hits += [{"ts": r[0], "session": r[1], "tool": "", "text": r[2] or "", "how": "model", "outcome": "found", "turn": r[3],
                      "key": g.ask_key, "ref": f"s:{r[1]}:{r[3] or ''}"} for r in db.execute(
                "SELECT COALESCE(t.ts, m.made_at), m.session, m.evidence, m.turn_id FROM monitor_hit m LEFT JOIN turn t ON t.id = m.turn_id"
                " WHERE m.key=?", (g.ask_key,))]
            hits.sort(key=lambda h: -(h["ts"] or 0))
        for hit in hits:
            hit["reviewed"] = reviewed.get((hit["key"], hit["ref"]), 0)
        for hit in hits[:each]:
            doubt = unsure(db, hit)
            if doubt:
                hit["unsure"] = doubt
        for hit in hits[:each]:  # where a pattern matched, so the page can show that part of a long command
            if hit["how"] != "model" and g.match:
                found = next((m for m in (p.search(hit["text"] or "") for p in _compiled(g.match)) if m), None)
                if found:
                    hit["at"] = [found.start(), found.end()]
        recent = [h for h in hits if (h["ts"] or 0) >= now - 30 * 86400.0]
        out.append({**g.as_dict(), "n": len(hits), "recent": len(recent), "open": sum(1 for h in hits if not h["reviewed"]),  # everything kept, not one month: a finding does not stop mattering at day 31
                    "unreviewed": sum(1 for h in hits if not h["reviewed"]), "hits": hits[:each]})
    try:
        seen = float(live_seen().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = 0.0
    have = {g.name.lower() for g in guardrails}
    packs = [{"id": key, "title": pack["title"], "about": pack["about"], "total": len(pack["policies"]),
              "missing": sum(1 for entry in pack["policies"] if entry["name"].lower() not in have)} for key, pack in PACKS.items()]
    return {"rails": out, "live": live_is_on(), "mode": mode(), "told": page_told_flag().exists(), "seen": seen, "plugin": plugin_installed(), "file": str(path()), "packs": packs,
            "starters": [{**make(s).as_dict()} for s in STARTERS if s["name"].lower() not in have]}


REPORT_COLUMNS = ("when", "policy", "level", "finding", "what", "how_found", "outcome", "session", "project", "reviewed")


def report(db: Any, days: int | None = None, now: float | None = None) -> list[dict[str, str]]:
    """Every finding as a row for a reviewer, newest first. Times are local."""
    now = time.time() if now is None else now
    since = now - days * 86400.0 if days else 0.0
    projects = {r[0]: r[1] or "" for r in db.execute("SELECT session, MAX(project) FROM turn GROUP BY session")}
    stamp = lambda ts: time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""  # noqa: E731
    rows: list[tuple[float, dict[str, str]]] = []
    for rail in state(db, now=now, each=10**9)["rails"]:
        for hit in rail["hits"]:
            if (hit["ts"] or 0) < since:
                continue
            rows.append((hit["ts"] or 0.0, {
                "when": stamp(hit["ts"]), "policy": rail["name"], "level": LEVEL_WORDS[rail["level"]],
                "finding": {"model": "the model's reading of the session", "live": "seen as it happened"}.get(hit["how"], "found in the history"),
                "what": " ".join((hit["text"] or "").split()), "how_found": "AI model" if hit["how"] == "model" else "pattern",
                "outcome": {"blocked": "stopped", "asked": "asked first", "noted": "noted", "found": "found afterwards"}.get(hit["outcome"], hit["outcome"]),
                "session": hit["session"] or "", "project": projects.get(hit["session"], ""), "reviewed": stamp(hit["reviewed"])}))
    rows.sort(key=lambda pair: -pair[0])
    return [row for _, row in rows]


def report_csv(db: Any, days: int | None = None, now: float | None = None) -> str:
    import csv
    import io

    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=REPORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in report(db, days, now):
        # A cell that starts like a formula would be run by a spreadsheet: make it plain text.
        writer.writerow({k: ("'" + v if v[:1] in "=+-@" else v) for k, v in row.items()})
    return out.getvalue()
