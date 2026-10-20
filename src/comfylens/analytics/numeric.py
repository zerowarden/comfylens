from dataclasses import dataclass
from typing import Literal

import polars as pl

MAX_TIED_MODES = 3


@dataclass(frozen=True, slots=True)
class HistogramSpec:
    discrete_max_distinct: int  # this many distinct values or fewer: one bar per value
    bins: int  # otherwise equal-width bins over [min, max]


@dataclass(frozen=True, slots=True)
class Bar:
    x0: float
    x1: float
    count: int


@dataclass(frozen=True, slots=True)
class Histogram:
    kind: Literal["discrete", "bins"]
    bars: tuple[Bar, ...]


@dataclass(frozen=True, slots=True)
class NumericStats:
    n: int
    n_missing: int
    # Most frequent value(s) after rounding: up to 3 ascending when tied, () when no value
    # repeats (with mode_note) or n == 0.
    mode: tuple[float, ...] = ()
    mode_tied: bool = False
    mode_note: str | None = None
    mode_share: float | None = None
    median: float | None = None  # interpolated, on unrounded values
    mean: float | None = None
    std: float | None = None  # sample standard deviation, n >= 2
    min: float | None = None
    p25: float | None = None
    p75: float | None = None
    max: float | None = None
    histogram: Histogram | None = None


def numeric_stats(
    values: pl.Series, round_decimals: int, histogram: HistogramSpec | None = None
) -> NumericStats:
    s = values.cast(pl.Float64).fill_nan(None)
    n_missing = s.null_count()
    s = s.drop_nulls()
    n = s.len()
    if n == 0:
        return NumericStats(0, n_missing)

    # Polars groups -0.0 with 0.0 but may report -0.0; `+ 0.0` below fixes that.
    rounded = s.round(round_decimals).alias("value")
    counts = rounded.value_counts(sort=True)
    top = int(counts["count"][0])
    mode: tuple[float, ...] = ()
    mode_tied = False
    mode_note: str | None = None
    mode_share: float | None = None
    if top == 1 and n > 1:
        mode_note = "no repeated value"
    else:
        tied = tuple(sorted(v + 0.0 for v in counts.filter(pl.col("count") == top)["value"]))
        mode, mode_tied, mode_share = tied[:MAX_TIED_MODES], len(tied) > 1, top / n

    minimum, maximum = _float(s.min()), _float(s.max())
    return NumericStats(
        n=n,
        n_missing=n_missing,
        mode=mode,
        mode_tied=mode_tied,
        mode_note=mode_note,
        mode_share=mode_share,
        median=_float(s.median()),
        mean=_float(s.mean()),
        std=_float(s.std(ddof=1)) if n >= 2 else None,
        min=minimum,
        p25=_float(s.quantile(0.25, interpolation="linear")),
        p75=_float(s.quantile(0.75, interpolation="linear")),
        max=maximum,
        histogram=(
            _histogram(counts, minimum or 0.0, maximum or 0.0, histogram)
            if histogram is not None
            else None
        ),
    )


def _histogram(counts: pl.DataFrame, low: float, high: float, spec: HistogramSpec) -> Histogram:
    """`counts` are value counts of the rounded values."""
    if counts.height <= spec.discrete_max_distinct:
        bars = tuple(
            Bar(v + 0.0, v + 0.0, c)
            for v, c in counts.sort("value").select("value", "count").iter_rows()
        )
        return Histogram("discrete", bars)
    width = (high - low) / spec.bins
    index = ((pl.col("value") - low) / width).floor().cast(pl.Int64).clip(0, spec.bins - 1)
    per_bin = dict(
        counts.group_by(index.alias("bin"))
        .agg(pl.col("count").sum())
        .select("bin", "count")
        .iter_rows()
    )
    bars = tuple(
        Bar(low + i * width, low + (i + 1) * width, per_bin.get(i, 0)) for i in range(spec.bins)
    )
    return Histogram("bins", bars)


def _float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)
