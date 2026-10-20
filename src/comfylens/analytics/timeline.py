"""Images per day, week or month, stacked by family."""

from collections.abc import Callable, Mapping
from datetime import date, timedelta
from types import MappingProxyType
from typing import Any, Literal

import polars as pl

from comfylens.analytics.snapshot import NO_METADATA

Bucket = Literal["day", "week", "month"]


def _week_start(d: pl.Expr) -> pl.Expr:
    return d - pl.duration(days=d.dt.weekday() - 1)  # Monday


def _month_start(d: pl.Expr) -> pl.Expr:
    return d.dt.truncate("1mo")


_BUCKET_START: Mapping[Bucket, Callable[[pl.Expr], pl.Expr]] = MappingProxyType(
    {
        "day": lambda d: d,
        "week": _week_start,
        "month": _month_start,
    }
)


def _next_day(d: date) -> date:
    return d + timedelta(days=1)


def _next_week(d: date) -> date:
    return d + timedelta(days=7)


def _next_month(d: date) -> date:
    return date(d.year + d.month // 12, d.month % 12 + 1, 1)


_BUCKET_NEXT: Mapping[Bucket, Callable[[date], date]] = MappingProxyType(
    {
        "day": _next_day,
        "week": _next_week,
        "month": _next_month,
    }
)


def _bucket_start(bucket: Bucket) -> pl.Expr:
    return _BUCKET_START[bucket](pl.col("date"))


def _all_buckets(first: date, last: date, bucket: Bucket) -> list[date]:
    step = _BUCKET_NEXT[bucket]
    out, current = [], first
    while current <= last:
        out.append(current)
        current = step(current)
    return out


def timeline(base: pl.DataFrame, selected: pl.DataFrame | None, bucket: Bucket) -> dict[str, Any]:
    """`base` is the filtered set with its date filter removed, so the brush can widen again.

    `selected` holds the selected files when a selection exists.
    """
    dated = base.filter(pl.col("date").is_not_null()).with_columns(
        _bucket_start(bucket).alias("bucket"),
        pl.col("model_family").fill_null(NO_METADATA).alias("family"),
    )
    if dated.height == 0:
        return {
            "bucket": bucket,
            "buckets": [],
            "series": {},
            "suspect": [],
            "selected": [] if selected is not None else None,
            "date_min": None,
            "date_max": None,
        }
    first, last = dated["bucket"].min(), dated["bucket"].max()
    if not isinstance(first, date) or not isinstance(last, date):
        return {
            "bucket": bucket,
            "buckets": [],
            "series": {},
            "suspect": [],
            "selected": [] if selected is not None else None,
            "date_min": None,
            "date_max": None,
        }
    buckets = _all_buckets(first, last, bucket)
    index = {b: i for i, b in enumerate(buckets)}

    def aligned(frame: pl.DataFrame) -> list[int]:
        counts = [0] * len(buckets)
        for b, n in frame.group_by("bucket").len().iter_rows():
            if b in index:
                counts[index[b]] = n
        return counts

    families = dated.group_by("family").len().sort("len", "family", descending=[True, False])
    series = {f: aligned(dated.filter(pl.col("family") == f)) for f in families["family"]}
    chosen = None
    if selected is not None:
        chosen = aligned(
            selected.filter(pl.col("date").is_not_null()).with_columns(
                _bucket_start(bucket).alias("bucket")
            )
        )
    return {
        "bucket": bucket,
        "buckets": buckets,
        "series": series,
        "suspect": aligned(dated.filter(pl.col("timestamp_suspect"))),
        "selected": chosen,
        "date_min": dated["date"].min(),
        "date_max": dated["date"].max(),
    }
