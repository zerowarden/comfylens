"""Data passed from the format readers to blob classification."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from comfylens.warn import Warn

Format = Literal["png", "jpeg"]
Status = Literal["ok", "partial", "no_metadata", "error"]
# How a text value was classified: see blobs.classify.
Kind = Literal["api_prompt", "workflow", "a1111", "json", "text", "oversized"]

# Metadata is untrusted: larger payloads are never inflated or parsed.
MAX_TEXT_BYTES = 50 * 1024 * 1024


class MetadataError(ValueError):
    """The bytes are not a readable PNG or JPEG, or their metadata is malformed."""


class Truncated(MetadataError):
    """The data ends, or stops making sense, inside a chunk or segment or before the image end."""


def until_truncated[T](items: Iterable[T]) -> tuple[tuple[T, ...], bool]:
    """The items read before a Truncated, and whether one was raised."""
    read: list[T] = []
    try:
        read.extend(items)  # appends one by one: what came before the error stays
    except Truncated:
        return tuple(read), True
    return tuple(read), False


def is_api_node(value: object) -> bool:
    """Whether a JSON object has the shape of a ComfyUI API prompt node."""
    return (
        isinstance(value, dict)
        and isinstance(value.get("class_type"), str)
        and isinstance(value.get("inputs"), dict)
    )


@dataclass(frozen=True, slots=True)
class TextHit:
    key: str  # "prompt", "workflow", "UserComment", "xmp", ...
    text: str
    source: str  # "png:tEXt", "jpeg:exif:UserComment", ...


@dataclass(frozen=True, slots=True)
class Scan:
    """What a format reader found, before any interpretation."""

    format: Format
    width: int
    height: int
    hits: tuple[TextHit, ...] = ()  # comfylens's own XMP packet excluded
    warnings: tuple[Warn, ...] = ()
    tags: tuple[str, ...] = ()  # from comfylens's own XMP packet


@dataclass(frozen=True, slots=True)
class RawMetadata:
    format: Format
    width: int
    height: int
    texts: Mapping[str, str]  # key -> decoded text
    sources: Mapping[str, str]  # key -> where it came from
    kinds: Mapping[str, Kind]  # key -> classification
    api_prompt_key: str | None  # the key whose text is the chosen API prompt
    api_prompt: Mapping[str, Any] | None
    workflow_key: str | None
    workflow: Mapping[str, Any] | None
    warnings: tuple[Warn, ...]
    tags: tuple[str, ...]
    status: Status  # derived once from the fields above


def status_of(
    api_prompt: Mapping[str, Any] | None,
    workflow: Mapping[str, Any] | None,
    kinds: Mapping[str, Kind],
) -> Status:
    """How much of a file's metadata is usable."""
    if api_prompt is not None:
        return "ok"
    if workflow is not None or "a1111" in kinds.values():
        return "partial"
    return "no_metadata"


def status(raw: RawMetadata) -> Status:
    """How much of the file's metadata was usable."""
    return raw.status
