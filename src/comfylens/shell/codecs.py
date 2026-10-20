"""Boundary codecs: API request/response models and collection archive manifests.

The frontend mirrors the API types in frontend/src/types.ts.
"""

from datetime import date
from types import MappingProxyType
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, Field, StringConstraints, ValidationError

from comfylens.analytics import (
    Bucket,
    By,
    LoraKey,
    Side,
)
from comfylens.analytics import (
    Filters as FiltersRecord,
)
from comfylens.analytics import (
    Scope as ScopeRecord,
)
from comfylens.analytics.scope import (
    LoraFilter as LoraFilterRecord,
)
from comfylens.analytics.scope import (
    NumericFilterField,
    SentenceKey,
)
from comfylens.collection import MAX_TITLE, Role
from comfylens.collection import PromptSettings as PromptSettings  # mirrored too
from comfylens.collection import SavedLora as SavedLora
from comfylens.collection.drafts import MAX_UPLOAD_BYTES
from comfylens.collection.models import HASH_PATTERN, OriginalFormat
from comfylens.metadata import MAX_TAG_LENGTH, MAX_TAGS, Status

SortKey = Literal["generated_at", "rel_path", "family", "steps", "cfg"]
Section = Literal["numeric", "categorical", "seeds", "loras", "configs"]
ALL_SECTIONS: tuple[Section, ...] = tuple(get_args(Section))


Hash = Annotated[str, StringConstraints(pattern=HASH_PATTERN)]


class LoraFilter(BaseModel):
    names: list[str] = []
    mode: Literal["any", "all"] = "any"


class Filters(BaseModel):
    tags: list[str] = []  # files holding any of them
    families: list[str] = []  # "(no metadata)" matches files without a generations row
    base_models: list[str] = []
    samplers: list[str] = []
    schedulers: list[str] = []
    loras: LoraFilter = LoraFilter()
    date_from: date | None = None  # inclusive, local dates of generated_at
    date_to: date | None = None
    statuses: list[Status] = []
    text: str = ""  # prompt search, both sides
    numeric: dict[NumericFilterField, tuple[float, float]] = {}  # inclusive ranges
    saved: bool | None = None  # content hash linked to any saved prompt (or to none)
    saved_prompt: int | None = None  # one saved prompt's files: linked, or the same prompt
    sentences: list[SentenceKey] = []  # similar-sentence cluster: member hashes


class Scope(BaseModel):
    selection: list[int] = []  # non-empty: the scope as-is, filters ignored
    filters: Filters = Filters()


def filters_record(filters: Filters) -> FiltersRecord:
    """Validate a request's filters into the analytics record."""
    return FiltersRecord(
        tags=tuple(filters.tags),
        families=tuple(filters.families),
        base_models=tuple(filters.base_models),
        samplers=tuple(filters.samplers),
        schedulers=tuple(filters.schedulers),
        loras=LoraFilterRecord(names=tuple(filters.loras.names), mode=filters.loras.mode),
        date_from=filters.date_from,
        date_to=filters.date_to,
        statuses=tuple(filters.statuses),
        text=filters.text,
        numeric=MappingProxyType(dict(filters.numeric)),
        saved=filters.saved,
        saved_prompt=filters.saved_prompt,
        sentences=tuple(filters.sentences),
    )


def scope_record(scope: Scope) -> ScopeRecord:
    """Validate a request's scope into the analytics record."""
    return ScopeRecord(selection=tuple(scope.selection), filters=filters_record(scope.filters))


class ScopeInfo(BaseModel):
    scope_kind: Literal["selection", "filtered", "all"]
    scope_size: int  # files in scope
    excluded_no_metadata: int  # files in scope without a generations row
    duplicates_removed: int  # identical files counted once (dedupe_identical_files)
    analyzed: int  # files the statistics cover


class FixSummary(BaseModel):
    fixed: int  # files rewritten
    first_failure: str | None  # "path: reason"
    failed: int
    error: str | None  # the run itself failed: nothing more was fixed
    finished_at: float


class IndexStatusModel(BaseModel):
    state: Literal["idle", "fixing", "scanning", "processing", "finalizing"]
    total: int
    done: int
    errors: int
    started_at: float | None
    last_error: str | None = None  # message of the last failed run, e.g. another indexer
    last_finished_at: float | None = None
    last_fix: FixSummary | None = None  # the last Fix run since the server started


class Versions(BaseModel):
    app: str
    schema_version: int
    extractor_version: int


class LibraryInfo(BaseModel):
    root: str
    total: int
    counts_by_status: dict[str, int]
    counts_by_family: dict[str, int]
    timestamp_suspect: int
    fts_available: bool
    last_index_at: int | None
    index: IndexStatusModel
    versions: Versions
    snapshot_built_at: float | None
    prompts_ready: bool
    watching: bool  # serve --watch: new and changed files are indexed automatically


class FacetValue(BaseModel):
    value: str
    count: int


class Range(BaseModel):
    min: float | None
    max: float | None


class DateRange(BaseModel):
    min: date | None
    max: date | None


class Facets(BaseModel):
    tags: list[FacetValue]
    families: list[FacetValue]
    base_models: list[FacetValue]
    samplers: list[FacetValue]
    schedulers: list[FacetValue]
    loras: list[FacetValue]
    statuses: list[FacetValue]
    date_range: DateRange
    numeric_ranges: dict[str, Range]  # steps, cfg, denoise, guidance, shift


class Sort(BaseModel):
    key: SortKey = "generated_at"
    descending: bool = True


class ImagesQuery(BaseModel):
    filters: Filters = Filters()
    sort: Sort = Sort()
    offset: int = Field(0, ge=0)
    limit: int = Field(500, ge=1, le=2000)


class ImageItem(BaseModel):
    id: int
    content_hash: str
    rel_path: str
    width: int | None
    height: int | None
    generated_at: int | None
    status: Status
    timestamp_suspect: bool
    saved: bool  # linked to a saved prompt in the collection
    tags: list[str]


class ImagesPage(BaseModel):
    total: int
    offset: int
    items: list[ImageItem]


class IdsQuery(BaseModel):
    filters: Filters = Filters()
    sort: Sort = Sort()


class IdsResponse(BaseModel):
    ids: list[int]


TRASH_BATCH = 500  # ids per trash or tag request; the frontend splits larger selections


class RenameRequest(BaseModel):
    name: str  # the new base name, extension included; the directory stays


class RenameResponse(BaseModel):
    id: int
    rel_path: str
    generated_at: int


class TrashRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=TRASH_BATCH)


class FileFailure(BaseModel):
    id: int
    message: str


class TrashResponse(BaseModel):
    trashed: list[int]  # moved to the system trash, or already gone; no longer in the catalog
    failed: list[FileFailure]


Tag = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_TAG_LENGTH,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]


class TagRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=TRASH_BATCH)
    add: list[Tag] = Field([], max_length=MAX_TAGS)
    remove: list[str] = Field([], max_length=MAX_TAGS)  # any tag a file holds, even a long one


class TaggedImage(BaseModel):
    id: int
    tags: list[str]  # after the edit, sorted


class TagResponse(BaseModel):
    tagged: list[TaggedImage]  # every file that did not fail, changed or not
    failed: list[FileFailure]


class DetailFile(BaseModel):
    id: int
    rel_path: str
    format: str
    size: int
    width: int | None
    height: int | None
    megapixels: float | None
    aspect: float | None
    aspect_label: str | None
    content_hash: str
    generated_at: int | None
    timestamp_suspect: bool
    status: Status
    error: str | None
    tags: list[str]


class DetailGeneration(BaseModel):
    model_family: str
    base_model: str | None
    text_encoder: str | None
    clip_type: str | None
    vae: str | None
    seed: str | None
    steps: int | None
    cfg: float | None
    sampler_name: str | None
    scheduler: str | None
    denoise: float | None
    guidance: float | None
    shift: float | None
    stage_count: int
    latent_source: str | None
    batch_size: int | None
    positive_prompt: str | None
    negative_prompt: str | None
    lora_stack_key: str
    config_key: str | None
    generation_key: str | None


class DetailStage(BaseModel):
    index: int
    node_id: str
    class_type: str
    seed: str | None
    steps: int | None
    cfg: float | None
    sampler_name: str | None
    scheduler: str | None
    denoise: float | None
    start_step: int | None
    end_step: int | None
    model_family: str
    base_model: str | None
    text_encoder: str | None
    clip_type: str | None
    lora_stack_key: str
    positive_prompt: str | None
    negative_prompt: str | None
    guidance: float | None
    shift: float | None
    latent_source: str | None


class DetailLora(BaseModel):
    position: int | None  # in its stage's chain
    stage_index: int | None  # None when on no stage's chain
    node_id: str
    entry: str
    class_type: str
    name_raw: str
    name: str
    base_name: str
    step: int | None
    strength_model: float | None
    strength_clip: float | None
    enabled: bool
    reachable: bool


class DetailInputImage(BaseModel):
    node_id: str
    filename: str | None
    sha256: str | None


class DetailNode(BaseModel):
    id: str
    class_type: str
    title: str | None
    reachable: bool
    inputs: dict[str, Any]  # literals as-is; links as [source id, slot]


class DetailWarning(BaseModel):
    code: str
    node_id: str | None
    message: str | None


class ImageDetail(BaseModel):
    file: DetailFile
    generation: DetailGeneration | None
    stages: list[DetailStage]
    loras: list[DetailLora]
    input_images: list[DetailInputImage]
    nodes: list[DetailNode]
    warnings: list[DetailWarning]


class RawResponse(BaseModel):
    sources: dict[str, str]
    prompt: Any | None  # parsed API prompt
    workflow: Any | None  # parsed UI workflow
    other: dict[str, Any]  # other text keys: parsed JSON where possible, else text


class HistogramBar(BaseModel):
    x0: float  # discrete histograms: x0 == x1 == the value
    x1: float
    count: int


class Histogram(BaseModel):
    kind: Literal["discrete", "bins"]
    bars: list[HistogramBar]


class NumericStats(BaseModel):
    n: int
    n_missing: int
    mode: list[float]  # up to 3 ascending when tied; [] when no value repeats
    mode_tied: bool
    mode_note: str | None
    mode_share: float | None
    median: float | None
    mean: float | None
    std: float | None
    min: float | None
    p25: float | None
    p75: float | None
    max: float | None
    histogram: Histogram | None


class CategoryValue(BaseModel):
    value: str
    count: int
    share: float


class Categorical(BaseModel):
    n: int  # files with a value
    values: list[CategoryValue]  # top_n by count
    other: int  # files with a value outside the top_n
    missing: int  # files without a value


class RepeatedSeed(BaseModel):
    seed: str
    count: int


class SeedStats(BaseModel):
    n: int
    n_unique: int
    repeated: list[RepeatedSeed]  # up to 10 seeds used two or more times


class IntCount(BaseModel):
    value: int | None
    count: int


class LoraRow(BaseModel):
    name: str  # LoRA name or base name, by lora_key
    images: int
    share: float
    strength_model: NumericStats  # over files that use the LoRA only
    strength_clip: NumericStats | None
    positions: list[IntCount]
    steps: list[IntCount] | None  # base_name grouping only


class ConfigRow(BaseModel):
    key: str
    count: int
    share: float
    fields: dict[str, Any]  # model_family, base_model, lora_stack_key, sampler_name, ...
    examples: list[int]
    example_hashes: list[str]


class FamilyStats(BaseModel):
    family: str
    images: int
    numeric: dict[str, NumericStats] | None = None
    categorical: dict[str, Categorical] | None = None
    seeds: SeedStats | None = None
    loras: list[LoraRow] | None = None
    configs: list[ConfigRow] | None = None


class StatsRequest(Scope):
    sections: tuple[Section, ...] = ALL_SECTIONS
    lora_key: LoraKey = "name"


class StatsResponse(BaseModel):
    scope: ScopeInfo
    groups: list[FamilyStats]  # largest first


class TimelineRequest(Scope):
    bucket: Bucket = "day"


class TimelineResponse(BaseModel):
    bucket: Bucket
    buckets: list[date]  # first day of each bucket, ascending, contiguous
    series: dict[str, list[int]]  # family -> counts aligned with buckets
    suspect: list[int]
    selected: list[int] | None  # when the scope has a selection
    date_min: date | None  # of the filtered set without its date filter
    date_max: date | None


class PromptsRequest(Scope):
    side: Side = "positive"
    include_template: bool = False
    by: By = "image"


class TermRow(BaseModel):
    term: str
    df: int
    share: float


class TemplateSentence(BaseModel):
    text: str
    df: int
    share: float


class DistinctPrompt(BaseModel):
    key: str
    text: str
    count: int
    share: float
    first: int | None  # generated_at
    last: int | None
    examples: list[int]
    example_hashes: list[str]


class ClusterSentence(BaseModel):
    key: str  # sentence hash (16 hex digits), for the similar-sentence filter
    text: str
    df: int
    share: float


class PromptCluster(BaseModel):
    key: str  # representative sentence hash (16 hex digits)
    text: str  # representative sentence
    images: int
    prompts: int  # distinct prompts whose text holds a member sentence
    members: list[ClusterSentence]  # every member, most frequent first
    examples: list[int]  # up to 6 file ids, most recent first
    example_hashes: list[str]  # their content hashes, for /thumbs


class PromptGroup(BaseModel):
    family: str
    images: int  # in scope, with a non-empty prompt on this side
    distinct_total: int
    all_template: bool  # every sentence in scope is template text
    templates: list[TemplateSentence]
    phrases: list[TermRow]
    unigrams: list[TermRow]
    bigrams: list[TermRow]
    trigrams: list[TermRow]
    distinct: list[DistinctPrompt]  # top 50 by count
    clusters: list[PromptCluster]  # near-duplicate sentences, most images first


class PromptsResponse(BaseModel):
    scope: ScopeInfo
    side: Side
    groups: list[PromptGroup]


class DistinctiveRequest(Scope):
    """The selection is compared with the rest of the filtered set (filters without dates are
    applied as usual). A non-empty selection is required."""

    side: Side = "positive"
    by: By = "image"


class DistinctiveTerm(BaseModel):
    term: str
    z: float  # z-scored log-odds ratio, informative Dirichlet prior; |z| >= 1.96 is notable
    selection_df: int
    selection_share: float
    rest_df: int
    rest_share: float


class DistinctiveList(BaseModel):
    selection: list[DistinctiveTerm]  # characteristic of the selection: highest z first
    rest: list[DistinctiveTerm]  # characteristic of the rest: lowest z first


class DistinctiveGroup(BaseModel):
    family: str
    selection_images: int  # with a non-empty prompt on this side
    rest_images: int
    phrases: DistinctiveList
    unigrams: DistinctiveList
    bigrams: DistinctiveList
    trigrams: DistinctiveList


class DistinctiveResponse(BaseModel):
    scope: ScopeInfo  # of the selection
    side: Side
    groups: list[DistinctiveGroup]  # families present in the selection, largest first


ImageRole = Role
DraftMetadata = Literal["comfyui", "a1111", "none"]


# PromptSettings and SavedLora live in collection.models: the archive reads them too.


class PromptInput(BaseModel):
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    positive: str = Field(max_length=100_000)
    negative: str = Field("", max_length=100_000)
    notes: str = Field("", max_length=100_000)
    source_url: str | None = Field(None, max_length=2000)
    model_family: str | None = Field(None, max_length=200)
    tags: list[str] = Field([], max_length=50)
    settings: PromptSettings = PromptSettings()
    references: list[Hash] = Field([], max_length=100)
    attempts: list[Hash] = Field([], max_length=TRASH_BATCH)


class CollectionImage(BaseModel):
    content_hash: str
    role: ImageRole
    format: str | None  # png, jpeg or webp; None when the collection holds no copy
    width: int | None
    height: int | None
    has_workflow: bool  # the original holds a ComfyUI prompt or workflow
    library_ids: list[int]  # files with this content hash in the served library


class PromptSummary(BaseModel):
    id: int
    title: str
    positive: str
    model_family: str | None
    tags: list[str]
    cover_hash: str | None  # the first reference, else the first attempt
    reference_count: int
    attempt_count: int
    library_count: int | None  # files in the served library; None while prompts warm up
    updated_at: int


class CollectionList(BaseModel):
    items: list[PromptSummary]  # most recently changed first
    tags: list[FacetValue]
    families: list[FacetValue]


class SavedPrompt(BaseModel):
    id: int
    uid: str
    title: str
    positive: str
    negative: str
    notes: str
    source_url: str | None
    model_family: str | None
    tags: list[str]
    settings: PromptSettings
    references: list[CollectionImage]
    attempts: list[CollectionImage]
    library_count: int | None
    created_at: int
    updated_at: int


class Draft(BaseModel):
    """A prompt read from an image (or typed in), not saved until the user confirms it."""

    original: CollectionImage | None
    title: str
    positive: str
    negative: str
    model_family: str | None
    settings: PromptSettings
    metadata: DraftMetadata


class TextDraftRequest(BaseModel):
    positive: str = Field(max_length=100_000)
    negative: str = Field("", max_length=100_000)


class LinkRequest(BaseModel):
    file_ids: list[int] = Field(min_length=1, max_length=TRASH_BATCH)


class LinkResponse(BaseModel):
    added: int
    skipped: list[int]  # no such file, or a file without a content hash


class UnlinkRequest(BaseModel):
    hashes: list[Hash] = Field(min_length=1, max_length=TRASH_BATCH)


class DeleteResponse(BaseModel):
    deleted: bool


class PromptRef(BaseModel):
    id: int
    title: str
    role: ImageRole | None  # None for a prompt that only shares the text


class ImageCollection(BaseModel):
    linked: list[PromptRef]  # saved prompts this image is linked to
    matching: list[PromptRef]  # other saved prompts with the same positive prompt


class ImportResponse(BaseModel):
    added: int  # prompts new to this collection
    skipped: int  # prompts it already had
    images: int  # reference images in the archive


class RawOriginal(BaseModel):
    prompt: Any | None
    workflow: Any | None


class ArchiveImage(BaseModel):
    content_hash: Hash
    role: Literal["reference", "attempt"]
    position: int = Field(ge=0)


class ArchivePrompt(BaseModel):
    uid: Hash
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    positive: str
    negative: str
    notes: str
    source_url: str | None
    model_family: str | None
    settings: PromptSettings
    tags: list[str]
    images: list[ArchiveImage]
    created_at: int
    updated_at: int


class ArchiveOriginal(BaseModel):
    content_hash: Hash
    format: OriginalFormat
    width: int = Field(ge=0)
    height: int = Field(ge=0)
    size: int = Field(ge=0, le=MAX_UPLOAD_BYTES)
    api_prompt: str | None
    workflow: str | None


class Manifest(BaseModel):
    format: Literal["comfylens-collection"]
    version: int
    exported_at: int
    prompts: list[ArchivePrompt]
    originals: list[ArchiveOriginal]


class ManifestError(ValueError):
    """The manifest does not match the archive schema."""


def parse_manifest(raw: dict[str, Any]) -> Manifest:
    """Validate a decoded manifest, raising ManifestError with its first problem."""
    try:
        return Manifest.model_validate(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ManifestError(f"the manifest is invalid at {where}: {first['msg']}") from e


__all__ = [
    "ALL_SECTIONS",
    "TRASH_BATCH",
    "Bucket",
    "By",
    "Categorical",
    "CategoryValue",
    "ClusterSentence",
    "CollectionImage",
    "CollectionList",
    "ConfigRow",
    "DateRange",
    "DeleteResponse",
    "DetailFile",
    "DetailGeneration",
    "DetailInputImage",
    "DetailLora",
    "DetailNode",
    "DetailStage",
    "DetailWarning",
    "DistinctPrompt",
    "DistinctiveGroup",
    "DistinctiveList",
    "DistinctiveRequest",
    "DistinctiveResponse",
    "DistinctiveTerm",
    "Draft",
    "DraftMetadata",
    "FacetValue",
    "Facets",
    "FamilyStats",
    "FileFailure",
    "Filters",
    "FixSummary",
    "Hash",
    "Histogram",
    "HistogramBar",
    "IdsQuery",
    "IdsResponse",
    "ImageCollection",
    "ImageDetail",
    "ImageItem",
    "ImageRole",
    "ImagesPage",
    "ImagesQuery",
    "ImportResponse",
    "IndexStatusModel",
    "IntCount",
    "LibraryInfo",
    "LinkRequest",
    "LinkResponse",
    "LoraFilter",
    "LoraKey",
    "LoraRow",
    "NumericFilterField",
    "NumericStats",
    "PromptCluster",
    "PromptGroup",
    "PromptInput",
    "PromptRef",
    "PromptSummary",
    "PromptsRequest",
    "PromptsResponse",
    "Range",
    "RawOriginal",
    "RawResponse",
    "RenameRequest",
    "RenameResponse",
    "RepeatedSeed",
    "SavedPrompt",
    "Scope",
    "ScopeInfo",
    "Section",
    "SeedStats",
    "Side",
    "Sort",
    "SortKey",
    "StatsRequest",
    "StatsResponse",
    "Status",
    "TagRequest",
    "TagResponse",
    "TaggedImage",
    "TemplateSentence",
    "TermRow",
    "TextDraftRequest",
    "TimelineRequest",
    "TimelineResponse",
    "TrashRequest",
    "TrashResponse",
    "UnlinkRequest",
    "Versions",
    "filters_record",
    "scope_record",
]
