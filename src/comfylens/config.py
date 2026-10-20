"""Typed configuration records. Loading and validation live in comfylens.shell.settings."""

import re
from dataclasses import dataclass


class ConfigError(ValueError):
    """The configuration is invalid; the message names the offending key."""


@dataclass(frozen=True, slots=True)
class ServerConfig:
    host: str
    port: int
    open_browser: bool
    allowed_hosts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IndexConfig:
    extensions: tuple[str, ...]
    exclude_globs: tuple[str, ...]
    follow_symlinks: bool
    workers: int
    batch_size: int


@dataclass(frozen=True, slots=True)
class ThumbsConfig:
    long_edge: int
    quality: int


@dataclass(frozen=True, slots=True)
class AnalysisConfig:
    dedupe_identical_files: bool
    round_decimals: int
    config_round_decimals: int
    top_n: int
    histogram_bins: int
    discrete_max_distinct: int


@dataclass(frozen=True, slots=True)
class PromptsConfig:
    max_phrase_words: int
    max_ngram: int
    min_df: int
    template_threshold: float
    template_min_scope: int
    stopwords_file: str
    distinctive_alpha0: float
    cluster_similarity: float


@dataclass(frozen=True, slots=True)
class FilenamePattern:
    regex: re.Pattern[str]
    format: str


@dataclass(frozen=True, slots=True)
class TimestampsConfig:
    source: str
    filename_patterns: tuple[FilenamePattern, ...]
    burst_window_seconds: float
    burst_min_distinct: int


@dataclass(frozen=True, slots=True)
class LoraConfig:
    step_suffix_regex: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class GraphConfig:
    output_classes: frozenset[str]
    output_name_regex: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class FamilyCondition:
    """One entry of a rule's `any` list; every key it sets must match."""

    unet_regex: re.Pattern[str] | None = None
    ckpt_regex: re.Pattern[str] | None = None
    clip_type: str | None = None
    class_regex: re.Pattern[str] | None = None


@dataclass(frozen=True, slots=True)
class FamilyRule:
    name: str
    any: tuple[FamilyCondition, ...]


@dataclass(frozen=True, slots=True)
class Config:
    server: ServerConfig
    index: IndexConfig
    thumbs: ThumbsConfig
    analysis: AnalysisConfig
    prompts: PromptsConfig
    timestamps: TimestampsConfig
    lora: LoraConfig
    graph: GraphConfig
    families: tuple[FamilyRule, ...]
    # Hash of everything that changes stored extraction results; a change triggers re-extraction.
    config_hash: str
