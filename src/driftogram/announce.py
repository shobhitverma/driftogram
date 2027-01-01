"""Announcements and the word that a newer version is out.

One public file, ``announcements.json`` at the top of Driftogram's GitHub repository, holds the
latest version and a short list of announcements. Driftogram downloads that file, whole, at
most once a day, and nothing about the person or their history is in the request: no version,
no identifier, no settings. Everything is decided here, on this computer: which entries are
for this version, which have expired, which were dismissed.

It must never get in the way: the download runs beside the work with a short time limit, and
no network, a file that is not what it should be, or the switch being off all mean silence.
What the file says is shown as plain text only.

The shape of the file (``schema`` 1)::

    {"schema": 1, "latest": "0.4.0", "announcements": [
      {"id": "2027-01-cost-fix", "date": "2027-01-09", "level": "important",
       "text": "One plain sentence.", "link": "https://github.com/shobhitverma/driftogram/releases/tag/v0.4.0",
       "versions": "<0.4.0", "expires": "2027-03-01"}]}

``level`` is info, important or critical. ``versions`` says which versions an entry is for:
comparisons joined by commas (``">=0.3.0,<0.4.0"``), or left out for every version.
``expires`` is the first day the entry is no longer shown.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .config import LIMITS, home
from .store import Store

SOURCE = "https://raw.githubusercontent.com/shobhitverma/driftogram/main/announcements.json"
RELEASES = "https://github.com/shobhitverma/driftogram/releases"
SCHEMA = 1
LEVELS = ("info", "important", "critical")
# A link may only lead to the project's own pages.
LINK_HOSTS = {"github.com": "/shobhitverma/driftogram", "driftogram.com": "/", "pypi.org": "/project/driftogram"}
ENV = "DRIFTOGRAM_ANNOUNCEMENTS"  # off, or for trying a file before it is published: a path or an https address
_OFF = ("off", "0", "no", "false")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PART = re.compile(r"^(<=|>=|==|!=|<|>)?\s*v?(\d+(?:\.\d+)*)")
# Control characters, and the marks that reorder text on screen: never shown.
_UNSEEN = re.compile("[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def number(version: str) -> tuple[int, ...] | None:
    """'0.3.1' as (0, 3, 1). Anything after the numbers (rc1, .dev0) is not looked at."""
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(version))
    return tuple(int(part) for part in found.group(1).split(".")) if found else None


def _compare(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    width = max(len(a), len(b))
    a, b = a + (0,) * (width - len(a)), b + (0,) * (width - len(b))
    return (a > b) - (a < b)


def newer(latest: str, than: str = __version__) -> bool:
    a, b = number(latest), number(than)
    return a is not None and b is not None and _compare(a, b) > 0


def applies(versions: str | None, to: str = __version__) -> bool:
    """Whether an entry's ``versions`` covers this version. One that cannot be read covers nothing."""
    if versions is None or str(versions).strip() in ("", "*"):
        return True
    mine = number(to)
    if mine is None:
        return False
    for part in str(versions).split(","):
        found = _PART.match(part.strip())
        if not found or found.end() != len(part.strip()):
            return False
        sign, theirs = found.group(1) or "==", number(found.group(2))
        assert theirs is not None
        order = _compare(mine, theirs)
        if not {"<": order < 0, "<=": order <= 0, ">": order > 0, ">=": order >= 0, "==": order == 0, "!=": order != 0}[sign]:
            return False
    return True


def plain(text: Any, limit: int | None = None) -> str:
    """One line of plain text: nothing that moves a terminal's cursor or reorders what is read."""
    return " ".join(_UNSEEN.sub(" ", str(text)).split())[: limit or LIMITS.announce_chars]


def _link(value: Any) -> str:
    """The link, when it is an https address on one of the project's own pages. Otherwise none."""
    try:
        url = urlparse(str(value))
    except ValueError:
        return ""
    host = (url.hostname or "").lower().removeprefix("www.")
    if url.scheme != "https" or url.username or url.port or host not in LINK_HOSTS:
        return ""
    return str(value) if url.path.startswith(LINK_HOSTS[host]) and not _UNSEEN.search(str(value)) and " " not in str(value) else ""


def parse(raw: bytes) -> dict[str, Any] | None:
    """What a downloaded file says, checked piece by piece. None when the file is not what it
    should be. An entry that is not what it should be is left out and the rest are kept."""
    if len(raw) > LIMITS.announce_bytes:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or isinstance(data.get("schema"), bool):
        return None
    listed = data.get("announcements", [])
    if not isinstance(listed, list):
        return None
    latest = data.get("latest", "")
    latest = latest if isinstance(latest, str) and number(latest) and len(latest) <= 32 and re.fullmatch(r"[0-9A-Za-z.]+", latest) else ""
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in listed:
        if not isinstance(item, dict):
            continue
        ident, level, text = item.get("id"), item.get("level"), item.get("text")
        if not isinstance(ident, str) or not _ID.match(ident) or ident in seen or level not in LEVELS or not isinstance(text, str) or not plain(text):
            continue
        day, expires, versions = item.get("date", ""), item.get("expires", ""), item.get("versions")
        if not isinstance(day, str) or (day and not _DAY.match(day)) or not isinstance(expires, str) or (expires and not _DAY.match(expires)):
            continue
        if versions is not None and not isinstance(versions, str):
            continue
        seen.add(ident)
        entries.append({"id": ident, "date": day, "level": level, "text": plain(text), "link": _link(item.get("link", "")),
                        "versions": (versions or "").strip(), "expires": expires})
        if len(entries) >= LIMITS.announce_entries:
            break
    return {"latest": latest, "entries": entries}


# ------------------------------------------------------------------ the switch and the download

def env_off() -> bool:
    return os.environ.get(ENV, "").strip().lower() in _OFF


def on(store: Store) -> bool:
    """On unless switched off: driftogram announcements off, or DRIFTOGRAM_ANNOUNCEMENTS=off."""
    return not env_off() and store.get("announcements") != "off"


def source() -> str:
    given = os.environ.get(ENV, "").strip()
    return given if given and given.lower() not in (*_OFF, "on", "1", "yes", "true") else SOURCE


def _download(where: str) -> bytes:
    """The file, whole. The request says nothing about who asks: no version and no identifier."""
    if not where.startswith("https://"):
        return Path(where).expanduser().read_bytes()[: LIMITS.announce_bytes + 1]  # a file being tried before it is published
    request = urllib.request.Request(where, headers={"User-Agent": "driftogram"})
    with urllib.request.urlopen(request, timeout=LIMITS.announce_timeout) as reply:  # noqa: S310 - https only, checked above
        return reply.read(LIMITS.announce_bytes + 1)


def due(store: Store, now: float | None = None) -> bool:
    """Whether the file may be read now: switched on, and not read in the last day."""
    if not on(store):
        return False
    now = time.time() if now is None else now
    try:
        read, tried = float(store.get("announce_at") or 0), float(store.get("announce_tried") or 0)
    except ValueError:
        read = tried = 0.0
    if 0 <= now - read < LIMITS.announce_hours * 3600.0:
        return False
    return not 0 <= now - tried < LIMITS.announce_retry_hours * 3600.0


def save(store: Store, raw: bytes, now: float | None = None) -> bool:
    """Keep what a reading gave. A file that is not what it should be changes nothing that is shown."""
    now = time.time() if now is None else now
    store.set("announce_at", str(now))
    found = parse(raw)
    if found is None:
        return False
    store.set("announce_data", json.dumps(found))
    return True


class Check:
    """One reading of the file, beside the run: started early, collected when there is a moment.
    The download runs in a thread of its own and only the caller's thread touches the store."""

    def __init__(self, download: Callable[[str], bytes] | None = None) -> None:
        self._download = download or _download
        self._thread: threading.Thread | None = None
        self._raw: bytes | None = None
        self._saved = False
        self._lock = threading.Lock()

    def start(self, store: Store, now: float | None = None) -> bool:
        if self._thread is not None or not due(store, now):
            return False
        store.set("announce_tried", str(time.time() if now is None else now))
        where = source()

        def work() -> None:
            try:
                self._raw = self._download(where)
            except Exception:  # noqa: BLE001 - offline, or the file moved: say nothing
                self._raw = None

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()
        return True

    def collect(self, store: Store, wait: float = 0.0, now: float | None = None) -> bool:
        """Keep what the download gave, if it has finished. True when something new was kept."""
        if self._thread is None:
            return False
        self._thread.join(wait)
        with self._lock:  # the page and the run may both come to collect
            if self._saved or self._thread.is_alive() or self._raw is None:
                return False
            self._saved = True
        return save(store, self._raw, now)


def read_now(store: Store, download: Callable[[str], bytes] | None = None, now: float | None = None) -> str:
    """Read the file at once, when asked to. Returns '' when it went well, or what went wrong."""
    store.set("announce_tried", str(time.time() if now is None else now))
    try:
        raw = (download or _download)(source())
    except Exception as error:  # noqa: BLE001
        return f"could not be reached ({str(error)[:120]})"
    return "" if save(store, raw, now) else "is not in the shape this version reads"


# ------------------------------------------------------------------ what is shown

def install() -> tuple[str, str]:
    """How this copy was installed, and the command that brings it up to date."""
    prefix = sys.prefix.replace("\\", "/").lower()
    here = Path(__file__).resolve()
    if (here.parents[2] / "pyproject.toml").is_file() and (here.parents[2] / ".git").exists():
        return "source", "git pull"
    if "/uv/tools/" in prefix:
        return "uv tool", "uv tool upgrade driftogram"
    if "/pipx/venvs/" in prefix:
        return "pipx", "pipx upgrade driftogram"
    if "/pipx/" in prefix:  # pipx run keeps its own copy for a while
        return "pipx run", "pipx run --no-cache driftogram"
    if "/uv/" in prefix or "/archive-v" in prefix:
        return "uvx", "uvx driftogram@latest"  # plain uvx keeps running the copy it has
    return "pip", "python -m pip install --upgrade driftogram"


def _list(store: Store, key: str) -> list[str]:
    try:
        value = json.loads(store.get(key) or "[]")
    except ValueError:
        value = []
    return [str(v) for v in value] if isinstance(value, list) else []


def _add(store: Store, key: str, ident: str) -> None:
    kept = [v for v in _list(store, key) if v != ident] + [ident]
    store.set(key, json.dumps(kept[-200:]))


def current(store: Store, now: float | None = None, version: str = __version__) -> dict[str, Any]:
    """What there is to show this version today: the entries that are for it and have not
    expired, most serious first, and whether a newer version is out."""
    empty = {"on": on(store), "version": version, "latest": "", "newer": False, "command": "", "install": "", "releases": RELEASES, "entries": [], "at": 0.0}
    if not on(store):
        return empty
    try:
        data = json.loads(store.get("announce_data") or "{}")
        at = float(store.get("announce_at") or 0)
    except ValueError:
        return empty
    if not isinstance(data, dict):
        return empty
    today = time.strftime("%Y-%m-%d", time.gmtime(time.time() if now is None else now))
    dismissed = set(_list(store, "announce_dismissed"))
    entries = []
    for entry in data.get("entries", []):
        if entry.get("level") not in LEVELS or (entry.get("expires") and today >= entry["expires"]) or not applies(entry.get("versions"), version):
            continue
        if entry["level"] == "info" and entry["id"] in dismissed:
            continue
        entries.append({k: entry.get(k, "") for k in ("id", "date", "level", "text", "link")})
    entries.sort(key=lambda e: -LEVELS.index(e["level"]))  # stable: the file's own order within a level
    latest = str(data.get("latest") or "")
    kind, command = install()
    is_newer = newer(latest, version)
    return {"on": True, "version": version, "latest": latest, "newer": is_newer, "command": command if is_newer else "", "install": kind,
            "releases": RELEASES, "entries": entries, "at": at, "hidden": is_newer and f"update:{latest}" in dismissed}


def dismiss(store: Store, ident: str) -> bool:
    """Put away an info entry, or the word about one newer version. Important and critical entries stay."""
    ident = str(ident)[:80]
    state = current(store)
    if ident == f"update:{state['latest']}" and state["newer"]:
        _add(store, "announce_dismissed", ident)
        return True
    if any(e["id"] == ident and e["level"] == "info" for e in state["entries"]):
        _add(store, "announce_dismissed", ident)
        return True
    return False


def lines(store: Store, now: float | None = None, version: str = __version__, serious_only: bool = False) -> list[str]:
    """What the terminal says at the end of a run. An info entry is said once; an important or
    critical one every run until this version is no longer one it is for, or it expires."""
    state = current(store, now, version)
    out: list[str] = []
    told = set(_list(store, "announce_told"))
    if serious_only:
        state = dict(state, entries=[e for e in state["entries"] if e["level"] != "info"])
        if not state["entries"]:
            return []
    for entry in state["entries"]:
        if entry["level"] == "info":
            if entry["id"] in told:
                continue
            _add(store, "announce_told", entry["id"])
            out.append(f"News: {entry['text']}" + (f" {entry['link']}" if entry["link"] else ""))
        else:
            out += ["", f"{entry['level'].upper()}: {entry['text']}"] + ([f"  {entry['link']}"] if entry["link"] else [])
    if state["newer"]:
        serious = any(e["level"] != "info" for e in state["entries"])
        out.append(("  " if serious else "") + f"Driftogram {state['latest']} is out (this is {version}). Update: {state['command']}")
    if out and out[0] == "" and any(e["level"] != "info" for e in state["entries"]):
        out.append("")
    return out


# ------------------------------------------------------------------ the Claude Code plugin

def notice_path() -> Path:
    return home() / "session-notice.json"


def session_notice(store: Store, now: float | None = None, version: str = __version__) -> str:
    """Leave one line for the plugin to show when the next Claude Code session starts: only
    for important and critical entries, and only once for each. The plugin's hook prints the
    file and removes it, so a session never waits for anything. Returns what was left."""
    path = notice_path()
    state = current(store, now, version)
    serious = [e for e in state["entries"] if e["level"] != "info"]
    waiting = _list(store, "announce_notice")  # what the file holds, if the hook has not shown it yet
    if not path.exists():
        waiting = []
    elif not any(e["id"] in waiting for e in serious):  # updated, expired or switched off since: nothing to say
        path.unlink(missing_ok=True)
        waiting = []
    told = set(_list(store, "announce_session_told"))
    fresh = [e for e in serious if e["id"] not in told]
    if not fresh:
        store.set("announce_notice", json.dumps(waiting))
        return ""
    show = [e for e in serious if e["id"] in waiting or e["id"] in {f["id"] for f in fresh}]
    said = []
    for entry in show:
        said.append(f"Driftogram, {entry['level']}: {entry['text']}" + (f" Update: {state['command']}" if state["newer"] else "")
                    + (f" {entry['link']}" if entry["link"] else ""))
    text = "\n".join(said)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"systemMessage": text}) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        return ""
    for entry in fresh:
        _add(store, "announce_session_told", entry["id"])
    store.set("announce_notice", json.dumps([e["id"] for e in show]))
    return text
