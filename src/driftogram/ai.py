"""The connection to a local AI model, for the insights that need one.

Driftogram speaks the OpenAI-compatible chat API, which Ollama, LM Studio, llama.cpp's server,
Jan and vLLM all offer. The choice is kept in ``ai.toml`` in Driftogram's folder:

    url = "http://127.0.0.1:11434/v1"
    model = "qwen3:8b"
    context = 8192

or, to have Driftogram start llama.cpp's server itself for the length of a run:

    gguf = "/path/to/model.gguf"
    context = 8192

An address that is not on this computer or the local network is refused unless ``remote = true``
is set: what a model is sent is the text of your prompts.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .config import home

# Where the usual local servers listen. The order is the order they are looked for in.
PRESETS = {
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "llamacpp": "http://127.0.0.1:8080/v1",
    "jan": "http://127.0.0.1:1337/v1",
    "vllm": "http://127.0.0.1:8000/v1",
}
NAMES = {"ollama": "Ollama", "lmstudio": "LM Studio", "llamacpp": "llama.cpp", "jan": "Jan", "vllm": "vLLM"}
CHARS_PER_TOKEN = 3.5  # a careful guess: enough to keep a request inside the model's context


class AIError(RuntimeError):
    """The model could not be reached or did not answer usefully. The message is for the user."""


@dataclass(frozen=True)
class Settings:
    url: str = ""
    model: str = ""
    context: int = 8192  # tokens the model reads at once
    gguf: str = ""  # a model file for Driftogram to serve with llama-server
    key_env: str = ""  # the name of an environment variable that holds an API key, if one is needed
    remote: bool = False  # the user has said an address off this computer is meant
    auto: bool = False  # read new sessions without being asked, while the page is open
    key_file: bool = False  # the API key is kept in a file in Driftogram's folder, readable only by this user
    answers: str = ""  # "local" to have this model answer questions, write up a week and draft policies; otherwise Claude does

    @property
    def label(self) -> str:
        """What to call the model: its name, without the folders a server may put in front."""
        if self.gguf:
            return Path(self.gguf).name
        return f"{self.model.replace(chr(92), '/').rsplit('/', 1)[-1] if self.model.endswith('.gguf') else self.model} at {self.url}"


# Hosted providers a person can use with an API key: an address that speaks the usual chat protocol.
PROVIDERS = [
    {"id": "anthropic", "name": "Anthropic", "url": "https://api.anthropic.com/v1", "model": "claude-haiku-5-5", "keys": "https://console.anthropic.com/settings/keys"},
    {"id": "openai", "name": "OpenAI", "url": "https://api.openai.com/v1", "model": "", "keys": "https://platform.openai.com/api-keys"},
    {"id": "openrouter", "name": "OpenRouter", "url": "https://openrouter.ai/api/v1", "model": "", "keys": "https://openrouter.ai/keys"},
    {"id": "other", "name": "Another provider", "url": "", "model": "", "keys": ""},
]


def config_path() -> Path:
    return home() / "ai.toml"


def load() -> Settings | None:
    """The saved choice, or None when no model has been chosen."""
    try:
        raw = tomllib.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    context = raw.get("context")
    found = Settings(
        url=str(raw.get("url") or "").rstrip("/"), model=str(raw.get("model") or ""),
        context=int(context) if isinstance(context, int) and context >= 1024 else 8192,
        gguf=str(raw.get("gguf") or ""), key_env=str(raw.get("key_env") or ""), remote=raw.get("remote") is True,
        auto=raw.get("auto") is True, key_file=raw.get("key_file") is True, answers="local" if raw.get("answers") == "local" else "")
    return found if (found.url and found.model) or found.gguf else None


def save(settings: Settings) -> Path:
    def quoted(value: str) -> str:
        return json.dumps(value)  # a JSON string is a valid TOML basic string

    lines = ["# The local AI model Driftogram uses for insights. Change it with: driftogram ai use ..."]
    if settings.gguf:
        lines.append(f"gguf = {quoted(settings.gguf)}")
    else:
        lines += [f"url = {quoted(settings.url)}", f"model = {quoted(settings.model)}"]
    lines.append(f"context = {settings.context}")
    if settings.key_env:
        lines.append(f"key_env = {quoted(settings.key_env)}")
    if settings.remote:
        lines.append("remote = true")
    if settings.key_file:
        lines.append("key_file = true  # the key itself is in the file ai-key beside this one")
    if settings.auto:
        lines.append("auto = true  # read new sessions while the page is open and the computer is plugged in")
    if settings.answers == "local":
        lines.append('answers = "local"  # this model, not Claude, answers questions, writes up the week and drafts policies')
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def on_mains(supplies: Path = Path("/sys/class/power_supply")) -> bool | None:
    """Whether the computer is plugged in. None when that cannot be told, as on a desktop."""
    try:
        if shutil.which("pmset"):  # macOS
            out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout  # noqa: S603, S607
            return "AC Power" in out if "Power" in out else None
        return _linux_mains(supplies)
    except (OSError, subprocess.SubprocessError):
        return None


def _linux_mains(supplies: Path) -> bool | None:
    """Linux lists each power supply as a folder: a charger says whether it is online, a battery says its status."""
    kinds = {p: (p / "type").read_text().strip() for p in supplies.glob("*") if (p / "type").is_file()}
    batteries = [p for p, kind in kinds.items() if kind == "Battery" and not (p / "scope").is_file()]  # scope: a mouse or keyboard's own battery
    if not batteries:
        return None  # a desktop: nothing to drain
    chargers = [p for p, kind in kinds.items() if kind in ("Mains", "USB", "USB_C", "USB_PD", "Wireless") and (p / "online").is_file()]
    if chargers:
        return any((p / "online").read_text().strip() == "1" for p in chargers)
    status = [(p / "status").read_text().strip() for p in batteries if (p / "status").is_file()]
    return (not any(s == "Discharging" for s in status)) if status else None


def is_local(url: str) -> bool:
    """True for this computer and the local network: the places prompts may be sent unasked."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("localhost", "host.docker.internal") or host.endswith((".local", ".lan", ".internal", ".localhost")):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def _request(url: str, body: dict | None, key: str, timeout: float) -> Any:
    headers = {"Content-Type": "application/json", "User-Agent": "driftogram"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:  # noqa: S310 - the user's own address
            return json.loads(reply.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as error:
        with error:  # the refusal holds the connection open until it is closed
            detail = error.read().decode("utf-8", "replace")[:200]
        raise AIError(f"the model server answered {error.code}: {detail}") from error
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise AIError(f"could not reach {url} ({getattr(error, 'reason', error)})") from error
    except ValueError as error:
        raise AIError(f"{url} did not answer in JSON") from error


def key_path() -> Path:
    return home() / "ai-key"


def save_key(key: str) -> Path:
    """Keep an API key in Driftogram's folder, readable only by this user."""
    path = key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(key.strip() + "\n")
    return path


def _key(settings: Settings) -> str:
    if settings.key_env:
        return os.environ.get(settings.key_env, "")
    if settings.key_file:
        try:
            return key_path().read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def models(url: str, key: str = "", timeout: float = 3.0) -> list[str]:
    """The models a server offers."""
    found = _request(url.rstrip("/") + "/models", None, key, timeout)
    rows = found.get("data") if isinstance(found, dict) else None
    return [str(r.get("id")) for r in rows or [] if isinstance(r, dict) and r.get("id")]


def detect(timeout: float = 0.6) -> list[tuple[str, str, list[str]]]:
    """The local servers that answer now: (name, address, models)."""
    found = []
    for name, url in PRESETS.items():
        try:
            found.append((name, url, models(url, timeout=timeout)))
        except AIError:
            continue
    return found


def check(settings: Settings) -> None:
    """Refuse an address off this computer unless the user asked for one."""
    if settings.url and not settings.remote and not is_local(settings.url):
        raise AIError(f"{settings.url} is not on this computer or your local network. Your prompts would be sent there. "
                      "If that is what you want: driftogram ai use URL MODEL --remote")


# Fields a server would not take, by its address, so a refusal costs one extra request, not
# one for every question. Tried in this order: the two ways of saying "do not think" first.
_OPTIONAL = ("reasoning_effort", "chat_template_kwargs", "response_format")
_refused: dict[str, set[str]] = {}


def chat(settings: Settings, system: str, user: str, max_tokens: int = 700, timeout: float = 600.0) -> str:
    """One question, one answer. The answer is asked for as JSON."""
    check(settings)
    address = settings.url.rstrip("/") + "/chat/completions"
    body: dict[str, Any] = {
        "model": settings.model, "temperature": 0, "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        # A model that "thinks" first is asked not to: a note needs no deliberation, and the
        # thinking is slow and is counted against the room for the answer. Servers differ in
        # how they are told: llama.cpp and vLLM read the first, Ollama the second.
        "chat_template_kwargs": {"enable_thinking": False},
        "reasoning_effort": "none",
    }
    for name in _refused.get(address, ()):
        body.pop(name, None)

    def send() -> Any:
        while True:
            try:
                return _request(address, body, _key(settings), timeout)
            except AIError as error:
                held = [name for name in _OPTIONAL if name in body]
                # The one the refusal names, when it names one; otherwise the next in order.
                dropped = next((name for name in held if name in str(error)), held[0] if held else None)
                if "answered 4" not in str(error) or dropped is None:
                    raise
                body.pop(dropped)  # a server that does not know the field: ask again without it
                _refused.setdefault(address, set()).add(dropped)

    try:
        choice = send()["choices"][0]
        answer = str(choice["message"].get("content") or "")
        if not answer and choice.get("finish_reason") == "length":
            # It thought anyway and ran out before answering: once more, with room for both.
            body["max_tokens"] = min(max_tokens * 6, max(max_tokens, settings.context // 2))
            choice = send()["choices"][0]
            answer = str(choice["message"].get("content") or "")
        if answer or choice.get("finish_reason") == "length":
            return answer  # cut-off thinking is not an answer
        # Some servers put the whole finished answer of such a model in the reasoning field.
        return str(choice["message"].get("reasoning_content") or choice["message"].get("reasoning") or "")
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise AIError("the model server answered in a shape Driftogram does not know") from error


def room(settings: Settings, reserve: int) -> int:
    """How many characters of your history fit one request, leaving ``reserve`` tokens for the rest."""
    return max(1500, int((settings.context - reserve) * CHARS_PER_TOKEN))


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@contextlib.contextmanager
def ready(settings: Settings, wait: float = 180.0) -> Iterator[Settings]:
    """The settings to talk to. For a GGUF file, llama.cpp's server is started and stopped here."""
    if not settings.gguf:
        check(settings)
        yield settings
        return
    exe = shutil.which("llama-server")
    if not exe:
        raise AIError("a GGUF file needs llama.cpp's server. Install it (for example: brew install llama.cpp) "
                      "or choose a running server with: driftogram ai use ollama")
    if not Path(settings.gguf).is_file():
        raise AIError(f"the model file {settings.gguf} was not found")
    port = _free_port()
    log = (home() / "llama-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(  # noqa: S603 - the user's own model file, on a local port
        [exe, "-m", settings.gguf, "--host", "127.0.0.1", "--port", str(port), "-c", str(settings.context)],
        stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + wait
        while True:
            if server.poll() is not None:
                log.flush()
                said = (home() / "llama-server.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[:1] or [""]
                raise AIError(f"llama-server stopped while loading the model: {said[0][:160]} (the rest is in {home() / 'llama-server.log'})")
            try:
                _request(url + "/health", None, "", 2.0)
                break
            except AIError:
                if time.time() > deadline:
                    raise AIError(f"the model did not finish loading in {int(wait)} seconds") from None
                time.sleep(0.5)
        yield replace(settings, url=url + "/v1", model=Path(settings.gguf).stem)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()


class Kept:
    """A model kept ready between the requests of one long-lived process (the page's server).

    A model file takes about a minute to load. Without this, every question asked on the page
    would load it again, and a question asked during a reading run would load a second copy.
    The model is let go after ``idle`` seconds without use, and when the process ends.
    """

    def __init__(self, idle: float = 300.0) -> None:
        self.idle = idle
        self._lock = threading.Lock()
        self._held: contextlib.AbstractContextManager[Settings] | None = None
        self._live: Settings | None = None
        self._chosen: Settings | None = None
        self._users = 0
        self._timer: threading.Timer | None = None

    @contextlib.contextmanager
    def use(self, settings: Settings) -> Iterator[Settings]:
        with self._lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if self._live is None or self._chosen != settings:
                self._stop()
                held = ready(settings)
                self._live = held.__enter__()  # may raise AIError: nothing is kept then
                self._held, self._chosen = held, settings
            self._users += 1
            live = self._live
        try:
            yield live
        finally:
            with self._lock:
                self._users -= 1
                if self._users == 0 and self._held is not None:
                    self._timer = threading.Timer(self.idle, self._expire)
                    self._timer.daemon = True
                    self._timer.start()

    def _expire(self) -> None:
        with self._lock:
            if self._users == 0:
                self._stop()

    def _stop(self) -> None:
        held, self._held, self._live, self._chosen = self._held, None, None, None
        if held is not None:
            held.__exit__(None, None, None)

    def stop(self, even_in_use: bool = True) -> None:
        """Let the model go now. With ``even_in_use`` false, only when nothing is using it."""
        with self._lock:
            if self._users and not even_in_use:
                return
            if self._timer:
                self._timer.cancel()
                self._timer = None
            self._stop()
