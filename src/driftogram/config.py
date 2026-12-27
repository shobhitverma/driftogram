"""Locations and tunable thresholds. Every threshold lives here."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

#: First line of every naming request, so the reader can skip Driftogram's own traffic.
NAMING_MARKER = "DRIFTOGRAM-NAMING-REQUEST v1"
#: The exact typed word that opens the page from the Claude Code prompt.
TRIGGER_WORD = "driftogram"

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_NAME_MODEL = "haiku"


def home() -> Path:
    """Driftogram's own folder. One place whether run from the plugin or a terminal."""
    return Path(os.environ.get("DRIFTOGRAM_HOME") or Path.home() / ".driftogram")


def claude_dir() -> Path:
    """Where Claude Code keeps its files."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def transcripts_dir() -> Path:
    return claude_dir() / "projects"


@dataclass(frozen=True)
class Limits:
    short_prompt_chars: int = 15
    prompt_chars: int = 1000  # of the prompt that is embedded and stored
    reply_chars: int = 400  # of the final reply that is embedded and stored
    display_chars: int = 500
    export_chars: int = 300
    example_chars: int = 200
    idle_seconds: int = 3600  # a turn with no reply is stored once its session is this idle

    min_turns_for_topics: int = 30
    tree_leaves: int = 256  # items are gathered into this many small groups before the tree is built
    min_topic_items: int = 8  # a topic is never smaller than this...
    tiny_share: float = 0.02  # ...or than this share of the history
    dominant_share: float = 0.5  # a topic holding more than this is divided further
    min_split_items: int = 24  # a topic needs this many items to get sub-topics
    sub_share: float = 0.05  # a sub-topic is at least this share of its topic
    max_colours: int = 8
    max_topics: int = 12  # the tree is divided into at most this many topics
    provisional_min: int = 8
    refit_growth: float = 2.0
    carry_over_overlap: float = 0.5

    now_days: int = 7
    surge_ratio: float = 2.0
    surge_min: int = 5
    surge_history_days: int = 28
    quiet_days: int = 14
    quiet_history_days: int = 42
    quiet_active_weeks: int = 3
    cost_min_items: int = 100
    expensive_floor_tokens: int = 20000
    expensive_topic_ratio: float = 2.0
    expensive_topic_min: int = 10
    circles_run: int = 5
    circles_similarity: float = 0.9
    rough_turn_failures: int = 3
    repeated_action: int = 3
    action_min_items: int = 200
    heavy_output_floor: int = 20000
    failure_cluster_ratio: float = 2.0
    failure_cluster_min: int = 10

    repeat_similarity: float = 0.9  # prompts this alike count as the same ask
    repeat_min: int = 3  # an ask is "repeated" when it comes back this many times...
    repeat_sessions: int = 3  # ...in this many different sessions
    repeat_min_chars: int = 25  # shorter prompts ("yes", "run the tests") are not asks worth a skill
    repeat_window: int = 20000  # only the most recent turns are compared
    repeat_listed: int = 8  # the largest repeated asks are listed; every one is still marked
    reread_min: int = 3  # a file read this many times in one session
    search_results: int = 30

    detail_days: int = 90  # every turn and action is kept this long; --keep changes it
    history_days: int = 365  # after that, daily counts only, kept this long; --history changes it

    inline_text_max: int = 20000  # turns; above this, text is fetched on demand and search is off
    name_timeout: int = 60
    hook_budget_seconds: int = 20
    map_sample: int = 3000  # the optional map's layout is learned on at most this many; the rest sit beside them
    fit_sample: int = 5000  # topics are fitted on at most this many items; the rest are placed into them
    chunk: int = 2000  # items handled at a time when placing, so memory does not grow with history


LIMITS = Limits()
