"""Local embeddings. Nothing here talks to a network after the model is downloaded."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable

import numpy as np

from . import config

_model = None
#: Set from the resource tier (see resources.py).
BATCH = 16
THREADS = 0


class ModelUnavailable(RuntimeError):
    """The embedding model could not be loaded (usually: first run while offline)."""


def _load(name: str):
    global _model
    if _model is None:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")  # the page shows the progress; a raw bar in the terminal is noise
        import warnings

        warnings.filterwarnings("ignore", message="Cannot enable progress bars", module="huggingface_hub")
        try:  # fastembed logs its own errors; ours says the same thing in plain words
            from loguru import logger

            logger.disable("fastembed")
        except ImportError:
            pass
        try:
            from fastembed import TextEmbedding

            _model = TextEmbedding(model_name=name, cache_dir=str(config.home() / "models"), threads=THREADS or None)
        except Exception as exc:  # fastembed raises several unrelated types here
            raise ModelUnavailable(
                f"Could not load the embedding model {name}. The first run needs a network "
                f"connection to download it once. ({type(exc).__name__}: {exc})"
            ) from exc
    return _model


def embed_texts(
    texts: list[str],
    model_name: str = config.EMBED_MODEL,
    progress: Callable[[int, int], None] | None = None,
    batch: int | None = None,
) -> np.ndarray:
    """Embed texts into unit-length float32 vectors."""
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)
    model = _load(model_name)
    batch = batch or BATCH
    out: list[np.ndarray] = []
    for start in range(0, len(texts), batch):
        chunk = [t if t.strip() else "(empty)" for t in texts[start : start + batch]]
        out.extend(np.asarray(v, dtype=np.float32) for v in model.embed(chunk, batch_size=batch))
        if progress:
            progress(min(start + batch, len(texts)), len(texts))
    matrix = np.vstack(out)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.maximum(norms, 1e-9)


def terminal_progress(label: str) -> Callable[[int, int], None]:
    def show(done: int, total: int) -> None:
        if sys.stderr.isatty():
            sys.stderr.write(f"\r{label}: {done}/{total}")
            if done >= total:
                sys.stderr.write("\n")
            sys.stderr.flush()

    return show
