"""Per-file work for the process pool. Pure: picklable input and output.

Each function also runs in-process when the indexer uses a single worker.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter
from types import MappingProxyType
from typing import Any, Literal

from comfylens.config import Config
from comfylens.extract import (
    Extraction,
    ExtractionError,
    ExtractionResult,
    describe,
    extract_prompt,
)
from comfylens.graph import GraphCycle
from comfylens.metadata import Format, MetadataError, Status, hash_content, read_metadata
from comfylens.paths import thumb_path
from comfylens.thumbs import make_thumbnail
from comfylens.warn import Code, Warn


@dataclass(frozen=True, slots=True)
class Settings:
    """What every worker needs; sent once per process by the pool initializer."""

    root: Path
    thumbs: Path
    config: Config


@dataclass(frozen=True, slots=True)
class Job:
    rel_path: str
    size: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class ThumbJob:
    """An unchanged file whose thumbnail is missing from the cache."""

    rel_path: str
    content_hash: str


# What restore_thumbnail did: "exists" when an identical file's thumbnail got there first.
ThumbOutcome = Literal["written", "exists", "failed"]


@dataclass(frozen=True, slots=True)
class Extracted:
    """The extraction-derived part of a file, shared by full processing and re-extraction."""

    status: Status
    error: str | None = None
    extraction: Extraction | None = None
    nodes: tuple[tuple[str, str, bool], ...] = ()  # id, class, reachable
    warnings: tuple[Warn, ...] = ()  # extraction stage only


@dataclass(frozen=True, slots=True)
class ParsedFile:
    job: Job
    content_hash: str  # "" when the file could not be read
    format: Format
    width: int | None
    height: int | None
    extracted: Extracted
    texts: Mapping[str, str] = MappingProxyType({})
    sources: Mapping[str, str] = MappingProxyType({})
    prompt_key: str | None = None
    workflow_key: str | None = None
    tags: tuple[str, ...] = ()
    read_warnings: tuple[Warn, ...] = ()  # reading and thumbnail stages
    seconds_metadata: float = 0.0
    seconds_thumbnail: float = 0.0
    thumbnail_written: bool = False


@dataclass(frozen=True, slots=True)
class Reextracted:
    file_id: int
    extracted: Extracted
    seconds: float


def process_file(job: Job, settings: Settings) -> ParsedFile:
    """Read the whole file once: hash, metadata, extraction, then the thumbnail."""
    start = perf_counter()
    fallback: Format = "png" if job.rel_path.lower().endswith(".png") else "jpeg"
    try:
        data = (settings.root / job.rel_path).read_bytes()
    except OSError as e:
        return ParsedFile(job, "", fallback, None, None, Extracted("error", describe(e)))
    content_hash = hash_content(data)

    try:
        raw = read_metadata(data)
    except MetadataError as e:
        parsed = ParsedFile(
            job, content_hash, fallback, None, None, Extracted("error", describe(e))
        )
    else:
        extracted = (
            Extracted(raw.status)
            if raw.api_prompt is None
            else _extracted_or_error(raw.api_prompt, settings.config)
        )
        parsed = ParsedFile(
            job,
            content_hash,
            raw.format,
            raw.width,
            raw.height,
            extracted,
            texts=raw.texts,
            sources=raw.sources,
            prompt_key=raw.api_prompt_key,
            workflow_key=raw.workflow_key,
            tags=raw.tags,
            read_warnings=raw.warnings,
        )
    parsed = replace(parsed, seconds_metadata=perf_counter() - start)

    start = perf_counter()
    try:
        thumbnail_written = _thumbnail(data, content_hash, settings)
        read_warnings = parsed.read_warnings
    except (OSError, ValueError) as e:
        thumbnail_written = False
        read_warnings = (*parsed.read_warnings, Warn(Code.THUMBNAIL_FAILED, None, describe(e)))
    return replace(
        parsed,
        thumbnail_written=thumbnail_written,
        read_warnings=read_warnings,
        seconds_thumbnail=perf_counter() - start,
    )


def restore_thumbnail(job: ThumbJob, settings: Settings) -> ThumbOutcome:
    """Write the missing thumbnail of an unchanged file. Nothing is recorded in the catalog,
    so a failure is retried on the next run. Content that no longer matches the indexed hash
    fails: its thumbnail would be filed under another image's key."""
    try:
        data = (settings.root / job.rel_path).read_bytes()
        if hash_content(data) != job.content_hash:
            return "failed"
        return "written" if _thumbnail(data, job.content_hash, settings) else "exists"
    except OSError, ValueError:
        return "failed"


def _thumbnail(data: bytes, content_hash: str, settings: Settings) -> bool:
    thumbs = settings.config.thumbs
    target = thumb_path(settings.thumbs, content_hash)
    return make_thumbnail(data, target, thumbs.long_edge, thumbs.quality)


def reextract(file_id: int, prompt_json: str, settings: Settings) -> Reextracted:
    """Re-run extraction from the stored API prompt; the image is never opened."""
    start = perf_counter()
    try:
        prompt = json.loads(prompt_json)
    except ValueError as e:
        extracted = Extracted("error", describe(e))
    else:
        extracted = (
            _extracted_or_error(prompt, settings.config)
            if isinstance(prompt, dict)
            else Extracted("error", "ExtractionError: prompt is not a JSON object")
        )
    return Reextracted(file_id, extracted, perf_counter() - start)


def _extracted_or_error(prompt: Mapping[str, Any], config: Config) -> Extracted:
    try:
        return _extracted(extract_prompt(prompt, config))
    except GraphCycle as e:
        return Extracted(
            "error",
            describe(e),
            warnings=(Warn(Code.GRAPH_CYCLE, None, str(e)),),
        )
    except ExtractionError as e:
        return Extracted("error", describe(e))


def _extracted(out: ExtractionResult) -> Extracted:
    nodes = tuple(
        (n.id, n.class_type, n.id in out.reach.reachable) for n in out.graph.nodes.values()
    )
    return Extracted("ok", None, out.extraction, nodes, out.warnings)


# Pool plumbing: settings arrive once per worker process via the initializer.
_settings: Settings | None = None


def init_pool(settings: Settings) -> None:
    global _settings
    _settings = settings


def pool_process_file(job: Job) -> ParsedFile:
    assert _settings is not None, "init_pool was not called"
    return process_file(job, _settings)


def pool_reextract(item: tuple[int, str]) -> Reextracted:
    assert _settings is not None, "init_pool was not called"
    return reextract(item[0], item[1], _settings)


def pool_restore_thumbnail(job: ThumbJob) -> ThumbOutcome:
    assert _settings is not None, "init_pool was not called"
    return restore_thumbnail(job, _settings)
