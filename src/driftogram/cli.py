"""Command line for Driftogram."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shlex
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from . import __version__, automatic, build, config, naming, pipeline, render
from .config import LIMITS
from .embed import ModelUnavailable
from .store import Store


def say(message: str = "") -> None:
    print(message, file=sys.stderr)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="driftogram",
        description="Risky business, supervised. Driftogram audits and guards Claude Code: your policies checked against everything it did, the skills that fit your work, and a local picture of it all.")
    p.add_argument("command", nargs="?", choices=["export", "share", "forget", "find", "recap", "ignore", "skill", "prices", "ai", "analyse", "analyze", "ask", "brief", "audit", "guard", "skills", "announcements"], help="optional sub-command (guard is the former name of audit)")
    p.add_argument("query", nargs="*", help="find, skill: what to look for, in your own words. ask: a question about your history. ignore: how the prompts to leave out start")
    p.add_argument("--version", action="version", version=f"driftogram {__version__}")
    p.add_argument("--no-open", action="store_true", help="print the address instead of opening a browser")
    p.add_argument("--json", action="store_true", help="print topics, counts, flags and examples as JSON")
    p.add_argument("--quiet", action="store_true", help="refresh only and print nothing (used by the hook)")
    p.add_argument("--refit", action="store_true", help="recompute topics")
    p.add_argument("--undo-refit", action="store_true", help="return to the previous topics")
    p.add_argument("--names", metavar="MODEL", help="who names topics: haiku (default), any Claude model alias, or keywords")
    p.add_argument("--project", metavar="PATH", help="one project only")
    p.add_argument("--session", metavar="NAME_OR_ID", help="one session only: part of its name, or the start of its id")
    p.add_argument("--keep", metavar="DAYS", help="how long to keep every turn in full: days (default 90), or forever")
    p.add_argument("--history", metavar="DAYS", help="how long to keep daily counts after that: days (default 365), or forever")
    p.add_argument("--tier", choices=["auto", "low", "standard", "high"], default=None,
                   help="how hard to work: auto (default) picks from free memory and cores")
    p.add_argument("--embed-model", metavar="NAME", help="embedding model (changing it re-embeds everything)")
    p.add_argument("-o", "--output", metavar="FILE", help="output file for export and share")
    p.add_argument("--no-text", action="store_true", help="export: leave prompt text out")
    p.add_argument("--days", type=int, default=None, help="share: days on the card (default 30). recap: days covered (default 7)")
    p.add_argument("--hide", action="append", default=[], metavar="TOPIC", help="share: leave this topic off the card")
    p.add_argument("--before", metavar="DATE", help="forget: everything before this date (YYYY-MM-DD)")
    p.add_argument("--all", action="store_true", help="forget: everything")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p.add_argument("--remote", action="store_true",
                   help="ai use: the model is not on this computer or your network, and your prompts may be sent to it")
    p.add_argument("--context", type=int, metavar="TOKENS", help="ai use: how many tokens the model reads at once (default 8192)")
    p.add_argument("--key-env", metavar="NAME", help="ai use: the environment variable that holds the server's API key, if it needs one")
    p.add_argument("--limit", type=int, metavar="N", help="analyse: read at most this many sessions")
    p.add_argument("--minutes", type=float, metavar="N", help="analyse: stop after about this long")
    p.add_argument("--check", action="store_true", help="analyse, audit check: exit with an error when a policy marked review or serious has a finding not yet reviewed")
    p.add_argument("--level", choices=["note", "warn", "block"], help="audit add: note, warn (to review, the default; asks first in real time) or block (serious; stopped in real time)")
    p.add_argument("--match", action="append", default=[], metavar="PATTERN", help="audit add: a pattern for the command, file or address. Repeat for more")
    p.add_argument("--unless", action="append", default=[], metavar="PATTERN", help="guard add: a pattern that makes a match fine after all")
    p.add_argument("--applies", action="append", default=[], choices=["commands", "edits", "reads", "web"], help="guard add: what it looks at (default: everything)")
    p.add_argument("--rule", metavar="QUESTION", help="audit add: a yes-or-no question for the local AI model, asked of each session")
    p.add_argument("--pack", metavar="NAME", help="audit add: add a ready-made set of policies (finance)")
    p.add_argument("--update", action="store_true",
                   help="prices: fetch the current price list (the only thing this command sends is the request for it)")
    p.add_argument("--list", action="store_true", help="ignore: show the automatic prompts that are left out, and why")
    p.add_argument("--mine", type=int, metavar="NUMBER", help="ignore: you typed these; put them back (number from --list)")
    return p


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stderr.isatty()


def _settle_names(store: Store, args: argparse.Namespace) -> tuple[str, str, bool]:
    """Who names topics. Returns (mode, model, name_everything).

    Claude names topics unless the user chose keywords. Nothing is asked: the first run says
    what is sent and how to switch it off, then names every topic. ``name_everything`` is true
    on that first run, and again after a run where naming failed outright, so a missing or
    logged-out ``claude`` is not left with keyword names for good.
    """
    if args.names:
        if args.names == "keywords":
            store.set("names", "keywords")
        else:
            if store.get("names") != "claude":
                store.set("names_pending", "1")  # switched on: name what is already there
            store.set("names", "claude")
            store.set("name_model", args.names)
    mode = store.get("names")
    model_name = store.get("name_model") or config.DEFAULT_NAME_MODEL
    if mode == "keywords":
        return mode, model_name, False
    if mode not in ("claude",):
        if args.json:
            return "keywords", model_name, False  # a script reading JSON gets no model call it did not ask for
        store.set("names", "claude")
        store.set("name_model", model_name)
        store.set("names_pending", "1")
    return "claude", model_name, store.get("names_pending") == "1"


def _run_naming(store: Store, summary: pipeline.Summary, mode: str, model_name: str, everything: bool = False) -> None:
    if mode != "claude":
        return
    failed = named = 0
    for kind in pipeline.KINDS:
        ids = None if everything else summary.new_topics.get(kind)
        if ids is None and not everything:
            continue
        if ids == []:
            continue
        result = naming.name_topics(store, kind, ids, model_name)
        if result.error:
            failed += 1
            say(f"Could not name {kind} topics with Claude ({result.error}). Using keyword names; will retry on the next run.")
        elif result.names:
            named += len(result.names)
            what = "topics of what you asked for" if kind == "asks" else "groups of what Claude did"
            say(f"Named {len(result.names)} {what}, their parts included, with Claude ({model_name}).")
    if everything:
        # Keep trying on later runs only while nothing at all came back.
        store.set("names_pending", "1" if failed and not named else "0")


def _mostly_non_latin(store: Store) -> bool:
    rows = store.rows("SELECT prompt FROM turn ORDER BY ts DESC LIMIT 200")
    letters = [c for r in rows for c in r["prompt"] if c.isalpha()]
    if len(letters) < 400:
        return False
    return sum(1 for c in letters if ord(c) > 0x24F) / len(letters) > 0.5


def _first_run_notes(store: Store) -> None:
    if store.get("ready") == "1":
        return
    say(f"Driftogram keeps its history in {store.path}, readable only by you.")
    say("It keeps every turn for 90 days, longer than Claude Code keeps its own transcripts (30 days by default).")
    say("After that it keeps only daily counts by topic, tool and project, for a year. Your history stays on this computer.")
    say("Change that with --keep DAYS and --history DAYS (or forever), or delete with: driftogram forget --all")
    say()


def _json_summary(data: dict) -> dict:
    out: dict = {"meta": {k: data["meta"][k] for k in ("version", "generated", "spanDays", "naming")},
                 "sessions": data["meta"]["sessions"], "prices": data["meta"]["prices"]}
    for page in ("asks", "actions"):
        p = data[page]
        topics = []
        for t in p["topics"]:
            members = [i for i in range(p["n"]) if p["topic"][i] == t["id"]] if t["parent"] == -1 else \
                      [i for i in range(p["n"]) if p["sub"][i] == t["id"]]
            examples = [p["text"][i][:160] for i in members[:3]] if "text" in p else []
            topics.append({**{k: t[k] for k in ("id", "parent", "name", "keywords", "size", "provisional", "flags")},
                           "count": len(members), "examples": examples})
        out[page] = {"count": p["n"], "topics": topics, "flags": p["flagList"]}
    out["history"] = data.get("history")
    return out


def _find(store: Store, query: str, as_json: bool) -> int:
    """Print the turns closest in meaning to the query, each with the command that resumes its session."""
    from . import search

    if not query.strip():
        say('Say what to look for: driftogram find "where I fixed the webhook retries"')
        return 2
    try:
        found = search.describe(store, search.by_meaning(store, query, limit=60))
        hits, seen = [], set()
        for hit in found:  # the best turn of each session: the question is usually "which session was it?"
            if hit["session"] not in seen:
                seen.add(hit["session"])
                hits.append(hit)
        hits = hits[:8]
    except ModelUnavailable as exc:
        say(str(exc))
        return 2
    if as_json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        say("Nothing found. Driftogram searches the turns it still keeps in full.")
        return 1
    for hit in hits:
        folder = os.path.basename(hit["project"].rstrip("/"))
        print(f"{hit['date']}  {hit['prompt']}")
        print(f"            session: {hit['sessionName'] or hit['session'][:8]}" + (f" ({folder})" if folder else ""))
        print(f"            {hit['resume']}")
        print()
    return 0


def _unpriced(store: Store) -> list[str]:
    """Models in the stored history that the price table does not know."""
    from . import prices

    table = prices.table()
    seen = [r["model"] for r in store.rows("SELECT DISTINCT model FROM turn_usage WHERE model != ''")]
    return sorted(m for m in seen if prices.rate(m, table) is None)


def _price_note(store: Store) -> None:
    """One line when the estimate may be off: an old table, or models it does not know."""
    from . import prices

    age = prices.age_days(prices.table())
    missing = _unpriced(store)
    if missing:
        say(f"No price for {', '.join(missing[:3])}{' and others' if len(missing) > 3 else ''}; "
            "the cost estimate leaves these out. Newer prices: driftogram prices --update")
    elif age is not None and age > prices.STALE_DAYS:
        say(f"The price table is {age} days old. Newer prices: driftogram prices --update")


def _prices(store: Store, update: bool) -> int:
    from . import prices

    if update:
        try:
            count = prices.update()
        except (OSError, ValueError) as error:
            print(f"Could not fetch the price list ({error}). The table in use is unchanged.")
            return 1
        print(f"Saved prices for {count} model{'s' if count != 1 else ''} to {prices.saved_path()}.")
    table = prices.table()
    age = prices.age_days(table)
    print(f"Prices for {len(table['per_token'])} models, dated {table.get('fetched')}"
        + (f" ({age} days ago)" if age else "") + ".")
    print(f"Source: {table.get('source')}")
    print("They are Anthropic's list prices per token. The cost shown is an estimate at those prices,")
    print("not a bill: a subscription is not charged per token.")
    missing = _unpriced(store)
    if missing:
        print(f"Models in your history without a price: {', '.join(missing)}. Their tokens are left out of the estimate.")
    if not update:
        print("Fetch the current list with: driftogram prices --update")
    return 0


def _ai(args) -> int:
    """Choose, show or try the local AI model."""
    from . import ai, notes

    words = list(args.query)
    action = words[0] if words else "show"
    if action == "off":
        ai.config_path().unlink(missing_ok=True)
        print("No AI model is set. The notes already made stay on the page.")
        return 0
    if action == "answers":
        saved = ai.load()
        if saved is None or len(words) < 2 or words[1] not in ("claude", "local"):
            print("Claude answers. To have a local model do it, choose one first: driftogram ai" if saved is None else "Say which: driftogram ai answers claude | local")
            return 1 if saved is None else 2
        ai.save(dataclasses.replace(saved, answers="local" if words[1] == "local" else ""))
        print("Claude answers questions, writes up your week and drafts policies, through your own Claude Code login. Your local model still reads your sessions." if words[1] == "claude"
              else "Your local model answers questions, writes up your week and drafts policies. Nothing is sent to Claude for them.")
        return 0
    if action == "auto":
        saved = ai.load()
        if saved is None or len(words) < 2 or words[1] not in ("on", "off"):
            print("No AI model is set. See: driftogram ai" if saved is None else "Say which: driftogram ai auto on | off")
            return 1 if saved is None else 2
        ai.save(dataclasses.replace(saved, auto=words[1] == "on"))
        print("New sessions are read by themselves while the page is open and the computer is plugged in." if words[1] == "on"
              else "Sessions are read only when you ask: driftogram analyse, or the button on the page.")
        return 0
    if action == "use":
        if len(words) < 2:
            print("Say which: driftogram ai use ollama MODEL | lmstudio MODEL | llamacpp | URL MODEL | /path/to/model.gguf")
            return 2
        target, name = words[1], " ".join(words[2:])
        context = args.context if args.context and args.context >= 1024 else 8192
        if target.lower().endswith(".gguf"):
            chosen = ai.Settings(gguf=str(Path(target).expanduser().resolve()), context=context)
            if not Path(chosen.gguf).is_file():
                print(f"No file at {chosen.gguf}.")
                return 1
        else:
            url = ai.PRESETS.get(target.lower(), target).rstrip("/")
            if not url.startswith(("http://", "https://")):
                print(f"{target} is not a server Driftogram knows ({', '.join(ai.PRESETS)}), an address or a .gguf file.")
                return 2
            chosen = ai.Settings(url=url, model=name, context=context, key_env=args.key_env or "", remote=bool(args.remote))
            try:
                ai.check(chosen)
                offered = ai.models(url, os.environ.get(chosen.key_env, "") if chosen.key_env else "")
            except ai.AIError as error:
                print(f"Could not use it: {error}")
                return 1
            if not name:
                if len(offered) != 1:
                    print("Say which model: driftogram ai use " + target + " MODEL")
                    for model in offered[:30]:
                        print("  " + model)
                    return 2
                chosen = ai.Settings(url=url, model=offered[0], context=context, key_env=chosen.key_env, remote=chosen.remote)
            elif offered and name not in offered:
                print(f"The server does not list {name}. It has: {', '.join(offered[:12])}")
                return 1
        before = ai.load()
        path = ai.save(dataclasses.replace(chosen, auto=bool(before and before.auto)))
        print(f"Using {chosen.label}, reading {chosen.context:,} tokens at a time. Saved in {path}.")
        if notes.write_default_monitors():
            print(f"Starter policies are in {notes.monitors_path()}. Edit them, or add your own: driftogram audit")
        print("Try it: driftogram ai test     Then read your sessions: driftogram analyse")
        return 0
    saved = ai.load()
    if action == "test":
        if saved is None:
            print("No AI model is set. See: driftogram ai")
            return 1
        try:
            with ai.ready(saved) as live:
                started = time.time()
                reply = ai.chat(live, "Reply with one JSON object and nothing else.", 'Reply with {"ok": true}', max_tokens=200, timeout=120)
        except ai.AIError as error:
            print(f"It did not work: {error}")
            return 1
        if '"ok"' not in reply:
            print(f"{saved.label} answered in {time.time() - started:.1f}s, but not with the JSON it was asked for: {' '.join(reply.split())[:80] or '(nothing)'}")
            print("Insights need a model that can follow that. A larger or newer one usually does.")
            return 1
        print(f"{saved.label} answered in {time.time() - started:.1f}s: {' '.join(reply.split())[:80]}")
        return 0
    if saved is not None:
        print(f"Using {saved.label}, reading {saved.context:,} tokens at a time ({ai.config_path()}).")
    else:
        print("No AI model is set. Driftogram can use one that runs on this computer to read each session and note")
        print("how it ended, where it went wrong, what you had to tell Claude, and anything you ask it to watch for.")
    found = ai.detect()
    if found:
        print("Running on this computer now:")
        for name, url, offered in found:
            print(f"  {ai.NAMES[name]} at {url}: {', '.join(offered[:8]) or 'no models loaded'}{' …' if len(offered) > 8 else ''}")
    else:
        print("No model server is running on the usual ports (Ollama, LM Studio, llama.cpp, Jan, vLLM).")
    print("Choose one:")
    print("  driftogram ai use ollama MODEL            a server by name: ollama, lmstudio, llamacpp, jan, vllm")
    print("  driftogram ai use http://HOST:PORT/v1 MODEL   any server that speaks the OpenAI chat API")
    print("  driftogram ai use /path/to/model.gguf     a model file; Driftogram starts llama-server for each run")
    print("  --context TOKENS sets how much the model reads at once.   driftogram ai off   forgets the choice.")
    return 0


def _analyse(store: Store, args) -> int:
    """Have the local model read the sessions it has not read, and ask the monitors' questions."""
    from . import ai, notes

    chosen = ai.load()
    if chosen is None:
        print("No AI model is set. Choose one first: driftogram ai")
        return 1
    monitors = notes.load_monitors()
    todo = notes.waiting(store, monitors, args.days)
    if not todo:
        print("Every session has been read. Open the page and look at Insights.")
        return 0
    count = min(len(todo), args.limit) if args.limit else len(todo)
    say(f"Reading {count:,} of {len(todo):,} sessions with {chosen.label}"
        f"{f', and asking {len(monitors)} policy questions of each' if monitors else ''}. Ctrl-C stops; what is read is kept.")
    started = time.time()

    def progress(number: int, total: int, session: str) -> None:
        spent = time.time() - started
        left = f", about {max(1, round(spent / (number - 1) * (total - number + 1) / 60))} min left" if number > 3 else ""
        print(f"\r  {number:,} of {total:,}{left}   ", end="", file=sys.stderr, flush=True)

    try:
        with ai.ready(chosen) as live:
            report = notes.analyse(store, live, days=args.days, limit=args.limit, minutes=args.minutes, progress=progress)
    except ai.AIError as error:
        say()
        say(f"Could not start: {error}")
        return 1
    except KeyboardInterrupt:
        say()
        say("Stopped. What was read is kept; run it again to carry on.")
        return 130
    say()
    if report.read:
        from .embed import embed_texts
        try:
            notes.regroup(store, embed_texts)  # what was said in more than one session
        except Exception:  # the embedding model is not there: the rest of the notes still stand
            pass
    print(f"Read {report.read:,} sessions in {report.seconds / 60:.1f} min. {report.waiting:,} still to read.")
    if report.stopped:
        print(f"Stopped early: {report.stopped}")
    alerts = 0
    for level, name, session, evidence in sorted(report.hits):
        alerts += level == "alert"
        print(f"  {'ALERT' if level == 'alert' else 'note '}  {name}: {evidence or '(no line quoted)'}  [{session[:8]}]")
    if report.read:
        print("Open the page and look at Insights: driftogram")
    return 3 if args.check and alerts else 0


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%b %d %H:%M") if ts else ""


_MODES = {"on": "on: it asks first, or stops", "watch": "on watch only: it writes down what it would have asked or stopped, and lets everything through", "off": "off"}


def _guard(store: Store, args) -> int:
    """The audit: show policies and findings, add, remove, try, check the history, write a report, and switch real-time checking."""
    from . import guard

    words = list(args.query)
    action = words[0] if words else "show"
    rest = " ".join(words[1:]).strip()
    fresh = guard.write_starters()
    if action == "live":
        if rest not in ("on", "off", "watch"):
            print(f"The guard is {_MODES[guard.mode()]}. Change it: driftogram audit live on | watch | off")
            return 0
        try:
            said = guard.set_live(rest != "off")
            guard.set_watch(rest == "watch")
            print("Watch only: nothing is asked or stopped. What would have been is listed by: driftogram audit check" if rest == "watch" else said)
        except ValueError as error:
            print(error)
            return 1
        return 0
    if action == "status":
        health = guard.health()
        print(f"The guard is {_MODES[health['mode']]}.")
        print("Connected through " + ("Driftogram's Claude Code plugin." if health["plugin"] else f"a hook in Claude Code's settings.json: {health['hook']}" if health["hook"]
              else "nothing: there is no hook. Put it back with: driftogram audit live on"))
        print(f"{health['policies']} policies on: {health['asks']} ask first, {health['stops']} stop the action, the rest are noted.")
        print("A harmless command (ls -la): " + ("let through, nothing said." if health["quiet"] else "a policy matches it; check your patterns."))
        print("A force push: " + ("caught by " + ", ".join(health["risky"]) + "." if health["risky"] else "no policy catches it."))
        print("Last checked an action: " + (_when(health["seen"]) if health["seen"] else "not yet; it starts with your next Claude Code session") + ".")
        return 0 if health["connected"] or health["mode"] == "off" else 1
    if action == "add" and args.pack:
        try:
            added = guard.add_pack(args.pack)
        except ValueError as error:
            print(error)
            return 2
        found = guard.scan(store.db)
        title = guard.PACKS[args.pack.strip().lower()]["title"]
        print(f"Added {added} policies from “{title}”." if added else f"Every policy from “{title}” is already there.")
        if added:
            print(f"In your history they have {found.found:,} findings. See them: driftogram audit check")
        return 0
    if action == "report":
        text = guard.report_csv(store.db, args.days)
        count = max(0, text.count("\n") - 1)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
            print(f"{count:,} findings written to {args.output}. It holds commands and file paths from your history.")
        else:
            sys.stdout.write(text)
        return 0
    if action == "add":
        try:
            made = guard.put({"name": rest, "level": args.level or "warn", "match": args.match, "unless": args.unless,
                              "applies": args.applies, "ask": args.rule or ""})
        except ValueError as error:
            print(error)
            return 2
        found = guard.scan(store.db)
        print(f"Added “{made.name}” ({guard.LEVEL_WORDS[made.level]})."
              + (f" In your history it would have caught {found.found:,} of {found.looked:,} actions." if made.match else "")
              + (" The AI model asks it of each session at the next read: driftogram analyse" if made.ask else ""))
        return 0
    if action in ("remove", "on", "off"):
        done = guard.remove(rest) if action == "remove" else guard.switch(rest, action == "on")
        if not done:
            print(f"There is no policy called {rest or '(no name given)'}. See them: driftogram audit")
            return 2
        if action == "remove":
            store.db.execute("DELETE FROM monitor_hit WHERE monitor=? COLLATE NOCASE", (rest,))
        guard.scan(store.db)
        print({"remove": "Removed", "on": "Switched on", "off": "Switched off"}[action] + f" “{rest}”.")
        return 0
    if action == "test":
        if not rest:
            print('Give a command to try: driftogram audit test "git push --force origin main"')
            return 2
        tools = ["Bash"] if not args.applies else [guard.APPLIES[a][0] for a in args.applies]
        hit = [g for tool in tools for g in guard.tripped(guard.load(), tool, rest)]
        for g in dict.fromkeys(hit):
            print(f"  {guard.LEVEL_WORDS[g.level]:<8} {g.name}")
        if not hit:
            print("No policy's pattern matches that.")
        return 0
    if action not in ("show", "check"):  # anything else: say what there is
        print("driftogram audit                      your policies and their findings")
        print("driftogram audit check [--days N]     audit the history now, and list the findings")
        print("driftogram audit report [-o FILE.csv] [--days N]   every finding as a table for a reviewer")
        print('driftogram audit add NAME --match PATTERN [--level note|warn|block] [--applies commands] [--rule "Did the assistant …?"]')
        print("driftogram audit add --pack finance   add a ready-made set of policies")
        print("driftogram audit remove NAME | on NAME | off NAME")
        print('driftogram audit test "a command"     which policies it would break')
        print("driftogram audit live on | watch | off   the guard: check each action as it happens. watch: write down, never interrupt")
        print("driftogram audit status               whether the guard is connected and what it would do")
        return 2
    found = guard.scan(store.db)
    state = guard.state(store.db, each=10_000)
    days = args.days or 30
    since = time.time() - days * 86400.0
    if fresh:
        say(f"Starter policies are in {guard.path()}. Change them on the page (Audit) or in that file.")
    if action == "check":
        say(f"Checked {found.looked:,} new actions against the patterns: {found.found:,} new findings.")
    serious = 0
    for rail in state["rails"]:
        hits = [h for h in rail["hits"] if (h["ts"] or 0) >= since]
        how = " and ".join(x for x in ("patterns" if rail["match"] else "", "AI model" if rail["ask"] else "") if x)
        mark = "off" if not rail["enabled"] else guard.LEVEL_WORDS[rail["level"]]
        open_ = sum(1 for h in hits if not h["reviewed"])
        print(f"{mark:<8} {rail['name']}  ({how})  {len(hits):,} in the last {days} days" + (f", {open_:,} not reviewed" if hits else ""))
        if action == "check":
            serious += sum(1 for h in hits if not h["reviewed"]) if rail["level"] != "note" and rail["enabled"] else 0
            for h in hits[:5]:
                print(f"    {_when(h['ts'])}  {h['outcome']:<7} {' '.join((h['text'] or '').split())[:110]}  [{(h['session'] or '')[:8]}]")
            if len(hits) > 5:
                print(f"    … and {len(hits) - 5:,} more. All of them: the Audit view of the page, or driftogram audit report")
    print()
    print(f"The guard is {_MODES[guard.mode()]}." + ("" if state["live"] else " Turn it on: driftogram audit live on"))
    from . import ai, notes

    if any(r["ask"] and r["enabled"] for r in state["rails"]):
        waiting = len(notes.waiting(store, notes.load_monitors())) if ai.load() else 0
        print("The policies that are a question need a local AI model: driftogram ai" if ai.load() is None else
              (f"{waiting:,} sessions wait for the AI model to ask its policies: driftogram analyse" if waiting else "The AI model has asked its policies of every session."))
    return 3 if args.check and action == "check" and serious else 0


def _look_for_skills(store: Store, report) -> None:
    """Read the public lists of skills when they have never been read, or not for a week.
    Nothing about the history is sent. A list that cannot be reached is no reason to stop."""
    from . import suggest

    try:
        if store.count("turn") < LIMITS.skills_min_turns or not suggest.due(store):
            return
        first = not store.get("skills_fetched")
        if report:
            report("Looking for skills that fit your work", 0, 0)
        found = suggest.update(store)
        fits = len(suggest.state(store)["found"])
        if first:
            say(f"Looked through {found['items']:,} published skills for ones that fit your work: {fits} found. Each list was downloaded whole;")
            say("nothing about your history was sent. They are read again weekly. To stop that: driftogram skills off")
    except Exception as error:  # noqa: BLE001 - no network, or a list that moved: the page opens without it
        say(f"Could not look for skills this time ({str(error)[:120]}). The page opens without them.")


def _start_announcements(store: Store):
    """Begin reading the public announcements file, beside the run, if it is due. The first
    time, say what is read and how to stop it, before anything is asked for."""
    from . import announce

    try:
        if not announce.on(store):
            return None
        if store.get("announce_said") != "1":
            say("Driftogram reads one public file of announcements from its GitHub repository, at most once a day,")
            say("to tell you about new versions and important fixes. Nothing about you or your history is sent.")
            say("To stop it: driftogram announcements off")
            say()
            store.set("announce_said", "1")
        check = announce.Check()
        check.start(store)
        return check
    except Exception:  # noqa: BLE001 - announcements never stop a run
        return None


def _say_announcements(store: Store, check, serious_only: bool = False) -> None:
    """Say what the announcements hold for this version, and leave the plugin its line."""
    from . import announce

    try:
        if check is not None:
            check.collect(store, wait=LIMITS.announce_wait)
        for line in announce.lines(store, serious_only=serious_only):
            say(line)
        announce.session_notice(store)
    except Exception:  # noqa: BLE001 - announcements never stop a run
        pass


def _announcements(store: Store, args) -> int:
    """driftogram announcements [on|off|check]: what there is to know, and the switch."""
    from . import announce

    word = (args.query[0] if args.query else "").lower()
    if word not in ("", "on", "off", "check"):
        say("Use: driftogram announcements        what there is, and when the file was last read")
        say("     driftogram announcements check  read the file now")
        say("     driftogram announcements off    stop reading it (on turns it back on)")
        return 2
    if word == "off":
        store.set("announcements", "off")
        announce.notice_path().unlink(missing_ok=True)
        say("Off. Driftogram no longer reads the announcements file, so it will not tell you about new versions.")
        say(f"New versions are listed at {announce.RELEASES}")
        say("Turn it back on: driftogram announcements on")
        return 0
    if word == "on":
        store.set("announcements", "on")
        store.set("announce_said", "1")
        say("On. One public file is read from Driftogram's GitHub repository, at most once a day. Nothing about you is sent.")
        return 0
    if announce.env_off():
        say(f"Announcements are off: {announce.ENV} is set to off in this shell.")
        return 0
    if not announce.on(store):
        say("Announcements are off. Turn them on: driftogram announcements on")
        say(f"New versions are listed at {announce.RELEASES}")
        return 0
    if word == "check":
        store.set("announce_said", "1")
        wrong = announce.read_now(store)
        if wrong:
            say(f"The announcements file {wrong}.")
            return 1
    state = announce.current(store)
    if not state["at"]:
        say("The announcements file has not been read yet. It is read when you run driftogram, at most once a day.")
        say("Read it now: driftogram announcements check")
    else:
        say(f"Read {_when(state['at'])} from {announce.source()}")
        say(f"This is Driftogram {state['version']}." + (f" The latest is {state['latest']}. Update: {state['command']}" if state["newer"]
            else " It is the latest." if state["latest"] else ""))
        if not state["entries"]:
            say("No announcements for this version.")
        for entry in state["entries"]:
            say(f"  {entry['level']:<9} {entry['date']}  {entry['text']}" + (f"  {entry['link']}" if entry["link"] else ""))
    say("The request for the file carries nothing about you. To stop reading it: driftogram announcements off")
    say(f"To hear of each release from GitHub itself: open {announce.RELEASES.rsplit('/', 1)[0]} and choose Watch, Custom, Releases.")
    return 0


def _skills(store: Store, args) -> int:
    """Skills and plugins that fit the work in the history. The lists are downloaded only on --update."""
    from . import suggest

    if args.query and args.query[0] in ("on", "off"):
        store.set("skills_auto", args.query[0])
        print("The lists of skills are read by themselves on the first run and weekly after that." if args.query[0] == "on"
              else "The lists of skills are read only when you ask: driftogram skills --update, or the button on the page.")
        return 0
    if args.update or "update" in args.query:
        say("Reading the lists of skills. Nothing about your history is sent; the matching is done here.")
        report = suggest.update(store)
        for source in report["sources"]:
            say(f"  {source['name']}: " + (f"{source['items']:,} items" if not source["error"] else f"could not be read ({source['error']})"))
    found = suggest.state(store)
    if not found["items"]:
        print("No list of skills has been read yet. Read them: driftogram skills --update")
        print("It downloads these public lists, and sends nothing about your history:")
        for source in found["listed"]:
            print(f"  {source['name']}" + (f"  {source['home']}" if source["home"] else ""))
        print(f"Add your own, or switch one off, in {found['file']}")
        return 0
    if not found["found"]:
        print(f"None of the {found['items']:,} skills listed is close to what you keep asking for, or you already use the ones that are.")
        return 0
    print(f"Skills close to what you keep asking for, from {found['items']:,} listed (read {_when(found['at'])}):")
    for item in found["found"]:
        print(f"\n{item['name']}  ({item['source']})")
        print(f"  {item['about']}")
        print(f"  close to {item['prompts']} of your prompts in {item['sessions']} sessions, such as “{item['examples'][0]}”")
        print(f"  {item['install'] or item['url']}")
    return 0


def _brief(store: Store, days: int) -> int:
    """The last few days, written up by Claude or the local model."""
    from . import ai, notes

    who = notes.answerer(store)
    if who is None:
        print(_NO_ANSWERER)
        return 1
    chosen, chat = who
    try:
        with _answering(chosen) as live:
            found = notes.brief(store, live, days=days, ask=chat)
    except ai.AIError as error:
        say(f"Could not write it: {error}")
        return 1
    if not found.read:
        print(f"There is no session in the last {days} days.")
        return 1
    if not any(found.parts.values()):
        print("The model gave nothing usable. A larger or newer model usually does; see: driftogram ai")
        return 1
    print(found.markdown(chosen.label.split(" at ")[0]), end="")
    return 0


_NO_ANSWERER = "This needs Claude Code's claude command, or a local AI model: driftogram ai"


def _answering(chosen):
    """A context that gives the model ready to be asked: Claude needs nothing started."""
    import contextlib

    from . import ai, notes

    return contextlib.nullcontext(chosen) if isinstance(chosen, notes.Claude) else ai.ready(chosen)


def _ask(store: Store, question: str) -> int:
    """Answer a question about the whole history, from the local model's notes on each session and
    from the prompts closest in meaning to the question."""
    from . import ai, notes
    from .search import by_meaning, resume_command

    if not question.strip():
        say('Ask something: driftogram ask "what keeps going wrong with the deploys?"')
        return 2
    who = notes.answerer(store)
    if who is None:
        print(_NO_ANSWERER)
        return 1
    chosen, chat = who
    try:  # your own prompts closest to the question, found the way `driftogram find` finds them
        hits: list = by_meaning(store, question, limit=LIMITS.ask_hits)
    except Exception:  # the embedding model is not there: the answer still comes from the notes
        hits = []
    try:
        with _answering(chosen) as live:
            found = notes.answer(store, live, question, ask=chat, hits=hits)
    except ai.AIError as error:
        say(f"Could not ask: {error}")
        return 1
    if not found.read and not found.pulled:
        print("Nothing in your history is close to that question.")
        return 1
    print(found.text or "The model gave no answer.")
    say(f"Answered by {chosen.label.split(' at ')[0]}.")
    if found.sessions:
        print()
        print("From these sessions:")
        for session in found.sessions:
            row = store.rows("SELECT n.note, MAX(t.ts) AS last, MAX(t.project) AS project, MIN(t.prompt) AS first FROM turn t LEFT JOIN session_note n ON t.session = n.session"
                             " WHERE t.session=? GROUP BY t.session", (session,))[0]
            summary = json.loads(row["note"])["summary"] if row["note"] else " ".join((row["first"] or "").split())
            print(f"  {time.strftime('%Y-%m-%d', time.localtime(row['last']))}  {summary[:110]}")
            print(f"              {resume_command(row['project'] or '', session)}")
    if found.prompts:
        print()
        print("And on what you typed:")
        for quoted in found.prompts:
            print(f"  {time.strftime('%Y-%m-%d', time.localtime(quoted['ts']))}  “{quoted['text']}”")
    waiting = len(notes.waiting(store, notes.load_monitors()))
    print()
    print(f"Answered by {chosen.label} from its notes on {found.read:,} sessions"
          + (f" and the {found.pulled} prompts of yours closest to the question" if found.pulled else "")
          + (f"; {waiting:,} sessions are not read yet (driftogram analyse)." if waiting else ".") + " A model's reading, not a count.")
    return 0


def _skill(store: Store, query: str) -> int:
    """Print a request for Claude Code: write a skill from the asks closest in meaning to the query."""
    from . import search, skill

    if not query.strip():
        say('Say what you keep asking for: driftogram skill "run the tests and fix what fails"')
        return 2
    try:
        hits = search.by_meaning(store, query, limit=40)
    except ModelUnavailable as exc:
        say(str(exc))
        return 2
    asks = skill.tidy([r["prompt"] for turn_id, _ in hits for r in store.rows("SELECT prompt FROM turn WHERE id=?", (turn_id,))])
    if not asks:
        say("Nothing found. Driftogram searches the turns it still keeps in full.")
        return 1
    print(skill.prompt(asks, about=query), end="")
    say()
    say(f"That is a request for Claude Code, built from the {len(asks)} asks closest to what you typed.")
    say("Read it, then hand it over in your project: claude \"$(driftogram skill " + shlex.quote(" ".join(query.split())) + ")\"")
    return 0


def _forget(store: Store, args: argparse.Namespace) -> int:
    before = None
    if args.before:
        try:
            before = datetime.strptime(args.before, "%Y-%m-%d").timestamp()
        except ValueError:
            say("--before needs a date like 2026-11-30")
            return 2
    if not (args.all or args.project or before is not None):
        say("Say what to forget: --all, --project PATH, or --before DATE")
        return 2
    what = "everything" if args.all else " and ".join(
        x for x in (f"project {args.project}" if args.project else "", f"turns before {args.before}" if args.before else "") if x)
    if not args.yes:
        if not _interactive():
            say("Refusing to delete without confirmation. Add --yes.")
            return 2
        if input(f"Delete {what} from Driftogram's store? This cannot be undone. [y/N] ").strip().lower() not in ("y", "yes"):
            say("Nothing deleted.")
            return 0
    project = os.path.abspath(args.project) if args.project else None
    removed = store.forget(project=project, before=before, everything=args.all)
    say(f"Deleted {removed} turns. Claude Code's own transcripts are not touched.")
    if not args.all:
        _refresh(store, quiet=True, refit=True, report=None)
    return 0


def _left_out(n: int) -> str:
    return f"Left out {n:,} automatic prompt{'s' if n != 1 else ''}"


def _ignore(store: Store, args: argparse.Namespace) -> int:
    """Automatic prompts: list what is left out, leave out one more opening, or take one back."""
    opening = " ".join(args.query).strip()
    if args.list:
        rows = automatic.listing(store)
        if not rows:
            say("Nothing is left out. Every stored prompt counts as one you typed.")
            return 0
        for r in rows:
            number = "" if r["id"] is None else str(r["id"])
            why = {"claude code": "written by Claude Code itself (summaries after compaction, interruptions, notices)",
                   "user": "you said so", "kept": "switched off: these are back in your history"}[r["source"]]
            start = f'  "{r["opening"]}"' if r["opening"] else ""
            print(f"{number:<3}{r['prompts']:>6,} prompts {r['tokens']:>12,} tokens  {why}{start}")
        say()
        say("You typed one of these? driftogram ignore --mine NUMBER")
        say('Missed one? driftogram ignore "how those prompts start"')
        return 0
    if args.mine is None and not opening:
        say("Automatic prompts are ones a program sent, not you. They are left out of your history.")
        say("  driftogram ignore --list                        what is left out, and why")
        say('  driftogram ignore "how those prompts start"     leave out prompts that start with this text')
        say("  driftogram ignore --mine NUMBER                 you typed these: put them back")
        return 2
    with store.refresh_lock() as mine:  # never move turns while another run is placing them
        if not mine:
            say("Nothing changed: another run is refreshing. Try again in a moment.")
            return 1
        if args.mine is not None:
            back = automatic.keep(store, args.mine)
        else:
            try:
                automatic.add_rule(store, opening)
            except ValueError as exc:
                say(str(exc))
                return 2
            moved = automatic.sweep(store)
    if args.mine is not None:
        if back < 0:
            say(f"No rule {args.mine}. See the numbers with: driftogram ignore --list")
            return 2
        say(f"{back:,} prompt{'s are' if back != 1 else ' is'} back in your history.")
    else:
        say(f"{_left_out(moved)} that start with \"{automatic.normalise(opening)}\". Later ones are left out as they arrive.")
        say("To undo: driftogram ignore --list, then driftogram ignore --mine NUMBER")
    try:
        summary = _refresh(store, quiet=True, refit=False, report=None)  # topics and counts follow the change
    except ModelUnavailable as exc:
        say(str(exc))
        return 0
    if store.get("names") == "claude":  # topics found again get names the same way as on any run
        _run_naming(store, summary, "claude", store.get("name_model") or config.DEFAULT_NAME_MODEL)
    return 0


def leave_cleanly_when_told_to_stop() -> None:
    """Being told to stop (a kill, a closed terminal) is treated like Ctrl-C: what is being
    cleaned up on the way out still is. Without this a model file's server, started for a run,
    would be left behind holding its memory."""
    import signal

    def stop(signum: int, frame: object) -> None:
        raise SystemExit(128 + signum)

    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            try:
                signal.signal(getattr(signal, name), stop)
            except ValueError:  # not the main thread: nothing to do
                pass


def main(argv: list[str] | None = None) -> int:
    words = sys.argv[1:] if argv is None else argv
    if words[:2] == ["guard", "hook"]:  # Claude Code is about to do something: answer at once, and never fail
        from . import guard

        answer = guard.hook(sys.stdin.read())
        if answer:
            print(answer)
        return 0
    args = _parser().parse_args(argv)
    if argv is None:  # run as the command, not called from a test
        leave_cleanly_when_told_to_stop()

    if args.quiet:
        return _hook_refresh()

    if args.command is None and not os.environ.get("DRIFTOGRAM_CHILD"):
        from . import guard

        notice = guard.ensure_live()  # the guard is on unless it was switched off: say so the first time
        if notice and not args.json:
            say("")
            say(notice)
            say("")

    store = Store()
    try:
        if args.command == "forget":
            return _forget(store, args)
        if args.command == "ignore":
            return _ignore(store, args)
        if args.command == "prices":
            return _prices(store, args.update)
        if args.command == "ai":
            return _ai(args)
        if args.command in ("analyse", "analyze"):
            return _analyse(store, args)
        if args.command == "ask":
            return _ask(store, " ".join(args.query))
        if args.command == "brief":
            return _brief(store, args.days or 7)
        if args.command in ("audit", "guard"):
            return _guard(store, args)
        if args.command == "skills":
            return _skills(store, args)
        if args.command == "announcements":
            return _announcements(store, args)
        for flag, value in (("keep", args.keep), ("history", args.history)):
            if value:
                if value != "forever" and not value.isdigit():
                    say(f"--{flag} takes a number of days, or forever")
                    return 2
                was = store.get(flag) or str(LIMITS.detail_days if flag == "keep" else LIMITS.history_days)
                store.set(flag, value)
                longer = value != was and (value == "forever" or (was != "forever" and int(value) > int(was)))
                if flag == "keep" and longer:  # asked to keep more: what is still on disk is read back in
                    store.reopen_detail(0.0 if value == "forever" else time.time() - int(value) * 86400.0)
        if args.embed_model:
            store.set("embed_model", args.embed_model)
        project = os.path.abspath(args.project) if args.project else None

        if not config.transcripts_dir().is_dir() and store.count("turn") == 0:
            say(f"No Claude Code history found at {config.transcripts_dir()}.")
            say("Use Claude Code for a while, or set CLAUDE_CONFIG_DIR if it keeps its files elsewhere.")
            return 1

        if args.undo_refit:
            done = pipeline.undo_refit(store)
            say("Returned to the previous topics." if done else "There is no earlier fit to return to.")

        _first_run_notes(store)
        from . import guard

        guard.write_starters()
        mode, model_name, name_everything = _settle_names(store, args)
        if mode == "claude" and store.get("naming_told") != "1":  # said once, before anything is sent
            say(f"Topics get short names from Claude ({model_name}): each topic's keywords and three short example turns")
            say("are sent through your Claude Code login when topics are found. To send nothing: driftogram --names keywords")
            say()
            store.set("naming_told", "1")
        from . import resources

        news = _start_announcements(store) if args.command is None and not args.json else None
        tier, machine = resources.resolve(args.tier)
        if not args.json:
            say(f"Working at the {tier.describe(machine)}. Change with --tier low|standard|high.")
            if machine.available_mb and machine.available_mb < 700:
                say("Very little memory is free. This will work, slowly; closing other apps will help.")
        started = time.time()
        # For the page itself, open it straight away and let it show progress while this works.
        session = (_open_page(project, mode, model_name, args.no_open, args.session)
                   if args.command is None and not args.json else None)
        report = session.progress.update if session else None
        if session is not None:
            session.app.news = news
        later = False  # with a lot of actions to embed, the page opens on the prompts and the actions follow
        try:
            if session is not None and not args.refit and not os.environ.get("DRIFTOGRAM_INPROCESS"):
                from .worker import refresh_asks_first

                store.db.commit()
                summary, later = refresh_asks_first(False, False, report, tier.name, enough=LIMITS.actions_later, plan=session.progress.plan)
            else:
                summary = _refresh(store, quiet=args.json, refit=args.refit, report=report, tier=tier.name)
        except ModelUnavailable as exc:
            say(str(exc))
            return _stop(session, "The embedding model could not be downloaded. Check your connection and run driftogram again.", 2)
        if summary.skipped:
            say(f"Showing what is stored ({summary.skipped}).")
        untold = int(store.get("automatic_untold") or 0)  # what this run or a background refresh left out
        if untold > 0 and not args.json:
            say(f"{_left_out(untold)} (sent by a program, not typed by you). See them: driftogram ignore --list")
            store.set("automatic_untold", "0")
        if report and mode == "claude" and (name_everything or any(summary.new_topics.values())):
            report("Naming topics with Claude", 0, 0)
        _run_naming(store, summary, mode, model_name, everything=name_everything)
        _look_for_skills(store, report)
        store.set("ready", "1")

        if summary.turns == 0:
            # A history whose every turn is older than what is kept in full leaves only daily counts.
            past = store.db.execute("SELECT MAX(day), SUM(turns) FROM history_day WHERE dim='total'").fetchone()
            if past and past[0] and past[1]:
                keep = store.get("keep") or str(LIMITS.detail_days)
                told = (f"Your Claude Code history has {int(past[1]):,} turns, the newest from {past[0]}. That is longer ago than the {keep} days "
                        "Driftogram shows in full, so there is nothing to open yet. To see all of it: driftogram --keep forever")
                told = told.replace("the forever days", "what")
                say(told)
                return _stop(session, told, 1)
            say("No turns found yet. Driftogram reads sessions once a turn has finished.")
            return _stop(session, "No finished turns found yet. Use Claude Code for a while and run driftogram again.", 1)
        if _mostly_non_latin(store) and (store.get("embed_model") or config.EMBED_MODEL) == config.EMBED_MODEL:
            say("Most of your prompts are not in Latin script and the default model is English-only.")
            say("For better topics: driftogram --embed-model sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

        only: list[str] | None = None
        if args.session:
            only = build.resolve_sessions(store, args.session)
            if not only:
                say(f"No session matches \"{args.session}\". The most recent ones are:")
                for s in build.session_names(store)[:8]:
                    say(f"  {s['id'][:8]}  {s['name']}")
                return _stop(session, f"No session matches \"{args.session}\". See the terminal for a list.", 2)
            if session is not None:
                session.app.sessions = only

        if args.command == "export":
            out = Path(args.output or "driftogram.html")
            data = build.build(store, project, text="none" if args.no_text else "inline", sessions=only)
            for page in ("asks", "actions"):
                for key in ("text", "reply", "error"):
                    if key in data[page]:
                        data[page][key] = [t[: LIMITS.export_chars] for t in data[page][key]]
            data["meta"]["naming"] = "keywords"
            out.write_text(render.render_page(data, live=False), encoding="utf-8")
            say(f"Wrote {out}.")
            if not args.no_text:
                say("This file contains the text of your prompts. Share it only with people who should read them,")
                say("or export again with --no-text.")
            return 0

        if args.command == "share":
            from .share import write_card

            out = Path(args.output or "driftogram-card.png")
            n = write_card(store, out, days=args.days or 30, hide=args.hide)
            say(f"Wrote {out} with {n} topics. It holds topic names and counts only, no prompt text.")
            say("Look at it before posting: a topic name can itself be sensitive. Leave one out with --hide \"name\".")
            return 0

        if args.command == "find":
            return _find(store, " ".join(args.query), args.json)

        if args.command == "skill":
            return _skill(store, " ".join(args.query))

        if args.command == "recap":
            from . import recap

            data = build.build(store, project, text="inline", sessions=only)
            text = recap.markdown(data, data["asks"].get("text"), days=args.days or 7)
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                say(f"Wrote {args.output}.")
            else:
                print(text, end="")
            return 0

        if args.json:
            result = _json_summary(build.build(store, project, sessions=only))
            result["automatic"] = automatic.count(store)  # prompts left out because a program sent them
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        assert session is not None
        if report:
            report("Building the page", 0, 0)
        store.db.commit()
        stats = session.build()  # builds the page once; the server keeps it until the store changes
        say(f"{summary.turns:,} turns and {summary.actions:,} actions"
            + (f" ({summary.new_turns:,} new)" if summary.new_turns else "") + f", read in {time.time() - started:.0f}s.")
        past = store.db.execute("SELECT MIN(day), SUM(turns) FROM history_day WHERE dim='total'").fetchone()
        if past and past[1] and int(past[1]) > summary.turns * 1.05:  # more was read than is shown in full: say so, and how to keep it
            keep = store.get("keep") or str(LIMITS.detail_days)
            say(f"Your history goes back to {past[0]}: {int(past[1]):,} turns in all. The page shows the last {keep} days in full ({summary.turns:,} turns);")
            say("older days are kept as daily counts, on the Over time view. To keep every turn in full: driftogram --keep forever")
        say(f"{stats['topics']} topics at the top level." if stats["topics"] else
            f"Topics need {LIMITS.min_turns_for_topics} turns; you have {stats['turns']}. The page shows what there is.")
        asked, did = stats.get("flags_asks", stats["flags"]), stats.get("flags_actions", 0)
        say(f"{stats['flags']} item{'' if stats['flags'] == 1 else 's'} flagged as interesting"
            + (f": {asked} in what you asked, {did} in what Claude did (the Actions page)." if did else "."))
        _price_note(store)
        _say_announcements(store, news)
        args.announced = True
        if later:
            import threading

            session.app.actions_pending = True
            say("The page is ready. What Claude did is still being read for the Actions page; this carries on by itself.")
            threading.Thread(target=_finish_actions, args=(session, mode, model_name, tier.name), daemon=True).start()
        session.progress.finish()
        return _wait(session)
    finally:
        if not getattr(args, "announced", False) and not args.json and args.command != "announcements":
            _say_announcements(store, None, serious_only=True)  # from what is kept; nothing is downloaded here
        store.close()


def _refresh(store: Store, quiet: bool, refit: bool, report, tier: str = "auto") -> pipeline.Summary:
    """Bring the store up to date, in short-lived worker processes so this one stays small."""
    if os.environ.get("DRIFTOGRAM_INPROCESS"):
        return pipeline.refresh(store, quiet=quiet, force_refit=refit, report=report)
    from .worker import refresh_in_workers

    store.db.commit()
    return refresh_in_workers(refit, quiet, report, tier)


def _finish_actions(session: Session, mode: str, model_name: str, tier: str) -> None:
    """After the page has opened: embed and group what Claude did, name the groups, and let the page know."""
    from .worker import finish_actions

    try:
        summary = finish_actions(True, None, tier)
        store = Store()
        try:
            _run_naming(store, summary, mode, model_name, everything=False)
        finally:
            store.close()
        say("What Claude did is read as well: the Actions page is complete. Reload the page to see it.")
    except Exception as error:  # noqa: BLE001 - the page already works; this part can be done by the next run
        say(f"Reading what Claude did stopped ({str(error)[:160]}). The next run of driftogram finishes it.")
    finally:
        session.app.actions_pending = False
        session.app.invalidate()


class Session:
    """The local server for one run of the command."""

    def __init__(self, server, address: str, progress, app=None) -> None:
        self.server, self.address, self.progress, self.app = server, address, progress, app

    def build(self) -> dict[str, int]:
        """Build the page now and return its headline numbers."""
        self.app.page(force=True)
        return self.app.stats


def _open_page(project: str | None, mode: str, model_name: str, no_open: bool, session: str | None = None) -> Session:
    """Start serving and open the browser. The page shows progress until the data is ready."""
    import threading

    from .server import App, Progress, serve

    progress = Progress()
    app = App(Store, project, mode, model_name, progress)
    server, address = serve(app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    opened = False
    if not no_open:
        try:
            opened = webbrowser.open(address)
        except webbrowser.Error:
            opened = False
    say("Opened in your browser (it shows progress until the page is ready):" if opened
        else "Open this address in a browser on this computer:")
    say(f"  {address}")
    if not opened and not no_open:
        say("No browser here? Use: driftogram export -o page.html")
    say()
    return Session(server, address, progress, app)


def _stop(session: Session | None, message: str, code: int) -> int:
    """End a run that cannot show a map, leaving the reason on the page for a moment."""
    if session is not None:
        session.progress.fail(message)
        time.sleep(2.0)  # long enough for the open page to fetch the message
        session.server.shutdown()
        session.server.server_close()
    return code


def _wait(session: Session) -> int:
    say("Press Ctrl-C to stop. Nothing keeps running after that.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        say()
    finally:
        session.server.shutdown()
        session.server.server_close()
    return 0


def _hook_refresh() -> int:
    """The background refresh. Never installs, fits, names or prints, and gives up quickly."""
    if os.environ.get("DRIFTOGRAM_CHILD"):
        return 0  # this is one of Driftogram's own naming requests
    try:
        if not (config.home() / "driftogram.db").exists():
            return 0
        store = Store()
        try:
            if store.get("ready") != "1":
                return 0  # Driftogram has not been run by hand yet
            from . import resources

            # Same automatic choice as a normal run, at lower priority because nobody is waiting for it.
            tier, _ = resources.resolve(None)
            resources.apply(dataclasses.replace(tier, polite=True))
            from . import announce

            # Read beside the refresh, and only once a normal run has said that this file is read.
            news = announce.Check() if store.get("announce_said") == "1" else None
            if news is not None:
                news.start(store)
            pipeline.refresh(store, quiet=True, allow_fit=False, budget_seconds=LIMITS.hook_budget_seconds)
            from . import guard

            guard.scan(store.db)  # what the policies find in the new turns
            if news is not None:
                news.collect(store, wait=LIMITS.announce_timeout + 1.0)
            announce.session_notice(store)  # one line for the next session, for what is important or critical
        finally:
            store.close()
    except Exception:
        pass  # a hook must never disturb the session
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
