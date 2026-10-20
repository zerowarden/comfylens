"""Segment every distinct prompt, in-process or in a pool, and assemble prompt frames."""

from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor

import polars as pl

from comfylens.analytics.prompts import PromptFrames, frames_from, prompt_texts, segment_prompts
from comfylens.config import PromptsConfig
from comfylens.shell.text import load_stopwords

_POOL_THRESHOLD = 5000  # distinct prompts; fewer are segmented in-process


def build_prompt_frames(
    rows: Sequence[tuple[int, str | None, str | None]],
    config: PromptsConfig,
    workers: int = 1,
) -> PromptFrames:
    """`rows` are (file_id, positive_prompt, negative_prompt); `workers` for the pool path."""
    file_keys, texts = prompt_texts(rows)
    items = list(texts.items())
    stopwords = load_stopwords(config.stopwords_file)
    args = (stopwords, config.max_phrase_words, config.max_ngram)
    if len(items) < _POOL_THRESHOLD:
        parts = [segment_prompts(items, *args)]
    else:
        workers = max(1, workers)
        size = max(500, len(items) // (workers * 4))
        chunks = [items[i : i + size] for i in range(0, len(items), size)]
        with ProcessPoolExecutor(workers) as pool:
            parts = list(
                pool.map(
                    _segment_chunk,
                    chunks,
                    *([a] * len(chunks) for a in args),
                )
            )
    return frames_from(file_keys, texts, parts)


def _segment_chunk(
    items: Sequence[tuple[int, str]],
    stopwords: frozenset[str],
    max_phrase_words: int,
    max_ngram: int,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    return segment_prompts(items, stopwords, max_phrase_words, max_ngram)
