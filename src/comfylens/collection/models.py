"""Models and constants shared by the API, the collection archive, the store and analytics."""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import Any, Literal

Role = Literal["reference", "attempt"]
OriginalFormat = Literal["png", "jpeg", "webp"]

# A content hash: xxh3-128 as 32 lowercase hex digits. Thumbnails and originals are named by it.
HASH_RE = r"[0-9a-f]{32}"
HASH_PATTERN = f"^{HASH_RE}$"
# Validation happens where values enter the API or archive; models stay plain records.
type Hash = str
EXTENSIONS: Mapping[str, str] = MappingProxyType({"png": "png", "jpeg": "jpg", "webp": "webp"})
MAX_TITLE = 200
MAX_TAG = 40


@dataclass(frozen=True, slots=True)
class SavedLora:
    name: str
    strength_model: float | None = None
    strength_clip: float | None = None


@dataclass(frozen=True, slots=True)
class PromptSettings:
    """Generation settings as far as they are known; every field may be missing."""

    base_model: str | None = None
    seed: str | None = None  # up to 2**64 - 1
    steps: int | None = None
    cfg: float | None = None
    sampler_name: str | None = None
    scheduler: str | None = None
    denoise: float | None = None
    guidance: float | None = None
    shift: float | None = None
    loras: tuple[SavedLora, ...] = ()


# The scalar keys of a settings mapping, in presentation order; `loras` is the list beside them.
PROMPT_SETTING_KEYS: tuple[str, ...] = tuple(f.name for f in fields(PromptSettings))
SAVED_LORA_KEYS: tuple[str, ...] = tuple(f.name for f in fields(SavedLora))


def saved_lora(
    name: str, strength_model: float | None, strength_clip: float | None
) -> dict[str, Any]:
    """A SavedLora as the plain dict drafts and archives carry."""
    return {"name": name, "strength_model": strength_model, "strength_clip": strength_clip}


@dataclass(frozen=True, slots=True)
class Links:
    """What ties a saved prompt to library files, as of one store revision."""

    revision: int
    hashes: frozenset[str]  # references and attempts
    key: int | None  # prompt_key of the positive prompt
