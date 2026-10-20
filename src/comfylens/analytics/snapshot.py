"""The immutable in-memory snapshot every statistic reads, and patches to it.

Building a snapshot from SQLite, scheduling prompt frames and swapping one snapshot for
another live in `comfylens.shell.snapshot`. This module holds only the data and pure
transformations.
"""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import date

import polars as pl

from comfylens.analytics.prompts import PromptFrames
from comfylens.extract import aspect, megapixels

NO_METADATA = "(no metadata)"  # the family of files without a generations row


@dataclass(frozen=True, slots=True)
class Snapshot:
    # One row per file: file columns, every scalar generations column (null without one), its
    # sorted tags, and derived columns megapixels, aspect, aspect_label, resolution and date.
    images: pl.DataFrame
    loras: pl.DataFrame  # reachable, enabled LoRA uses
    fts: bool
    built_at: float
    prompts: PromptFrames | None = None


def derive_images(
    files: pl.DataFrame,
    gens: pl.DataFrame,
    tags: pl.DataFrame,
    date_of: Callable[[int], date],
) -> pl.DataFrame:
    """Join catalog frames and add the columns every statistic expects."""
    joined = files.join(gens, left_on="id", right_on="file_id", how="left").join(
        tags, left_on="id", right_on="file_id", how="left"
    )
    sizes = joined.select("width", "height").unique().drop_nulls()
    labels = pl.DataFrame(
        [(w, h, *aspect(w, h), megapixels(w, h)) for w, h in sizes.iter_rows() if h],
        schema={
            "width": pl.Int64,
            "height": pl.Int64,
            "aspect": pl.Float64,
            "aspect_label": pl.String,
            "megapixels": pl.Float64,
        },
        orient="row",
    )
    stamps = joined["generated_at"].drop_nulls().unique()
    dates = pl.DataFrame(
        {
            "generated_at": stamps,
            "date": [date_of(t) for t in stamps.to_list()],
        },
        schema={"generated_at": pl.Int64, "date": pl.Date},
    )
    return (
        joined.with_columns(
            pl.col("model_family").is_not_null().alias("has_generation"),
            pl.col("seed").cast(pl.UInt64, strict=False),
            pl.format("{}x{}", "width", "height").alias("resolution"),
            pl.col("tags").fill_null([]),
        )
        .join(labels, on=["width", "height"], how="left")
        .join(dates, on="generated_at", how="left")
        .sort("id")
    )


def apply_rename(
    snap: Snapshot,
    file_id: int,
    rel_path: str,
    generated_at: int,
    day: date,
    *,
    built_at: float | None = None,
) -> Snapshot:
    """A snapshot with one file renamed; `day` is its generation date in local time."""
    hit = pl.col("id") == file_id
    values = {"rel_path": rel_path, "generated_at": generated_at, "date": day}
    images = snap.images.with_columns(
        pl.when(hit).then(pl.lit(value)).otherwise(pl.col(name)).alias(name)
        for name, value in values.items()
    )
    return replace(
        snap, images=images, built_at=built_at if built_at is not None else snap.built_at
    )


def apply_tags(
    snap: Snapshot, tags: Mapping[int, Collection[str]], *, built_at: float | None = None
) -> Snapshot:
    """A snapshot with the given files retagged."""
    changed = pl.DataFrame(
        {"id": list(tags), "tags": [list(values) for values in tags.values()]},
        schema={"id": pl.Int64, "tags": pl.List(pl.String)},
    )
    return replace(
        snap,
        images=snap.images.update(changed, on="id"),
        built_at=built_at if built_at is not None else snap.built_at,
    )


def apply_removal(
    snap: Snapshot, ids: Collection[int], *, built_at: float | None = None
) -> Snapshot:
    """A snapshot without the removed files.

    Prompt frames keep their rows: every prompt statistic joins them to the files in scope.
    """
    gone = pl.Series(list(ids), dtype=pl.Int64).implode()
    return replace(
        snap,
        images=snap.images.filter(~pl.col("id").is_in(gone)),
        loras=snap.loras.filter(~pl.col("file_id").is_in(gone)),
        built_at=built_at if built_at is not None else snap.built_at,
    )
