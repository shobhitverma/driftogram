"""Run the heavy stages in a process of their own.

Embedding loads an ONNX model and fitting loads the clustering library. Run inside the command
itself, that memory would stay held for as long as the page is open. Run here, it is given
back the moment each stage ends, and the two stages never hold theirs at the same time.

The parent reads one JSON object per line from this process's standard output:
``{"p": [phase, done, total]}`` for progress, then ``{"summary": {...}}`` or ``{"error": ...}``.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import subprocess
import sys
from collections.abc import Callable

from . import pipeline, resources
from .config import LIMITS
from .embed import ModelUnavailable
from .store import Store

MODEL_UNAVAILABLE = 3


def _emit(value: dict) -> None:
    try:
        sys.stdout.write(json.dumps(value) + "\n")
        sys.stdout.flush()
    except BrokenPipeError:  # the command that started this was stopped: leave quietly, with no traceback
        import os

        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        raise SystemExit(0) from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="driftogram.worker")
    parser.add_argument("--stages", default="")
    parser.add_argument("--kinds", default="asks,actions", help="what to embed and fit: what was asked, what Claude did, or both")
    parser.add_argument("--page", metavar="FILE", help="build the page into this file instead of refreshing")
    parser.add_argument("--project", default="")
    parser.add_argument("--sessions", default="")
    parser.add_argument("--names", default="keywords")
    parser.add_argument("--name-model", default="")
    parser.add_argument("--refit", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--tier", default="auto")
    parser.add_argument("--search", action="store_true", help="find turns by meaning; the query is read from standard input")
    args = parser.parse_args(argv)
    if args.search:
        from . import search

        resources.apply(resources.resolve("low")[0])  # one sentence: no need for many threads
        store = Store()
        try:
            asked = sys.stdin.read()
            wide = asked.startswith("\x00wide\x00")  # for an answer, not a list on screen: many more, to choose distinct ones from
            _emit({"hits": search.by_meaning(store, asked[6:] if wide else asked, **({"limit": LIMITS.ask_hits} if wide else {}))})
        except ModelUnavailable as exc:
            _emit({"error": str(exc)})
            return MODEL_UNAVAILABLE
        finally:
            store.close()
        return 0
    if args.page:
        from .server import build_page

        store = Store()
        try:
            body, stats = build_page(store, args.project or None, args.names, args.name_model,
                                     [s for s in args.sessions.split(",") if s] or None)
        finally:
            store.close()
        with open(args.page, "wb") as handle:
            handle.write(body)
        _emit({"stats": stats})
        return 0
    resources.apply(resources.resolve(args.tier)[0])
    store = Store()
    try:
        summary = pipeline.refresh(
            store, quiet=args.quiet, force_refit=args.refit, stages=tuple(args.stages.split(",")), kinds=tuple(args.kinds.split(",")),
            report=lambda phase, done, total: _emit({"p": [phase, done, total]}))
    except ModelUnavailable as exc:
        _emit({"error": str(exc)})
        return MODEL_UNAVAILABLE
    finally:
        store.close()
    _emit({"summary": dataclasses.asdict(summary)})
    return 0


def run_stage(stages: tuple[str, ...], refit: bool, quiet: bool,
              report: Callable[[str, int, int], None] | None, tier: str = "auto",
              kinds: tuple[str, ...] = ("asks", "actions")) -> pipeline.Summary:
    """Run stages in a child process and return its summary."""
    command = [sys.executable, "-m", "driftogram.worker", "--stages", ",".join(stages), "--tier", tier, "--kinds", ",".join(kinds)]
    if refit:
        command.append("--refit")
    if quiet:
        command.append("--quiet")
    env = resources.worker_environment(resources.resolve(tier)[0])
    child = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=env)
    summary: pipeline.Summary | None = None
    error = ""
    assert child.stdout is not None
    for line in child.stdout:
        try:
            message = json.loads(line)
        except ValueError:
            continue  # a library printed something; it is not ours
        if not isinstance(message, dict):
            continue
        if "p" in message and report:
            report(*message["p"])
        elif "summary" in message:
            summary = pipeline.Summary(**message["summary"])
        elif "error" in message:
            error = str(message["error"])
    code = child.wait()
    child.stdout.close()  # read to its end above; closed here, not whenever it is collected
    if code == MODEL_UNAVAILABLE:
        raise ModelUnavailable(error or "The embedding model could not be loaded.")
    if code != 0 or summary is None:
        raise RuntimeError(f"Driftogram's worker stopped unexpectedly (exit {code}). {error}".strip())
    return summary


def build_page_in_worker(project: str | None, names: str, name_model: str,
                         sessions: list[str] | None = None) -> tuple[bytes, dict[str, int]]:
    """Build the page in a child process and return its bytes and headline numbers."""
    import os
    import tempfile

    from . import config

    folder = config.home() / "tmp"
    folder.mkdir(parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(dir=folder, suffix=".html")  # readable only by the user
    os.close(handle)
    try:
        command = [sys.executable, "-m", "driftogram.worker", "--page", path, "--project", project or "",
                   "--names", names, "--name-model", name_model, "--sessions", ",".join(sessions or [])]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        stats: dict[str, int] = {}
        for line in done.stdout.splitlines():
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and "stats" in message:
                stats = message["stats"]
        if done.returncode != 0 or not stats:
            raise RuntimeError(f"Driftogram could not build the page (exit {done.returncode}). {done.stderr.strip()[-300:]}")
        with open(path, "rb") as built:
            return built.read(), stats
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def search_in_worker(query: str, wide: bool = False) -> list[tuple[str, float]]:
    """Embed a query and find the closest turns in a child process, so the model is not kept."""
    done = subprocess.run([sys.executable, "-m", "driftogram.worker", "--search"], input=("\x00wide\x00" if wide else "") + query,
                          capture_output=True, text=True, check=False, timeout=180)
    for line in done.stdout.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and "hits" in message:
            return [(str(k), float(v)) for k, v in message["hits"]]
        if isinstance(message, dict) and "error" in message:
            raise ValueError(str(message["error"]))
    raise ValueError(f"Search stopped unexpectedly (exit {done.returncode}).")


def refresh_in_workers(refit: bool, quiet: bool, report: Callable[[str, int, int], None] | None,
                       tier: str = "auto") -> pipeline.Summary:
    """Read and embed in one process, fit in another, and combine what they report."""
    first = run_stage(("ingest", "embed"), False, quiet, report, tier)
    if first.skipped:
        return first
    second = run_stage(("fit",), refit, quiet, report, tier)
    second.new_turns, second.new_actions, second.files_found = first.new_turns, first.new_actions, first.files_found
    second.automatic = first.automatic
    return second


def refresh_asks_first(refit: bool, quiet: bool, report: Callable[[str, int, int], None] | None, tier: str = "auto",
                       enough: int = 0, plan: Callable[[int, int], None] | None = None) -> tuple[pipeline.Summary, bool]:
    """Read everything, then make what was asked ready, and leave what Claude did for afterwards
    when there is a lot of it: the page can open on the prompts while the actions are embedded.

    Returns the summary and whether the actions were left for ``finish_actions``.
    """
    first = run_stage(("ingest",), False, quiet, report, tier)
    if first.skipped:
        return first, False
    store = Store()
    try:
        waiting, turns = pipeline.pending_actions(store), pipeline.pending_turns(store)
    finally:
        store.close()
    later = enough > 0 and waiting >= enough and not refit
    if plan:
        plan(turns, 0 if later else waiting)
    kinds: tuple[str, ...] = ("asks",) if later else ("asks", "actions")
    run_stage(("embed",), False, quiet, report, tier, kinds)
    second = run_stage(("fit",), refit, quiet, report, tier, kinds)
    second.new_turns, second.new_actions, second.files_found = first.new_turns, first.new_actions, first.files_found
    second.automatic = first.automatic
    return second, later


def finish_actions(quiet: bool, report: Callable[[str, int, int], None] | None, tier: str = "auto") -> pipeline.Summary:
    """Embed and group what Claude did, after the page has opened on what was asked."""
    run_stage(("embed",), False, quiet, report, tier, ("actions",))
    return run_stage(("fit",), False, quiet, report, tier, ("actions",))


if __name__ == "__main__":
    raise SystemExit(main())
