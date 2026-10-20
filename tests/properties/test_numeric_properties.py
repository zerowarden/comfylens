"""Property-style invariants over generated values, with a fixed seed."""

from random import Random

import polars as pl

from comfylens.analytics.numeric import HistogramSpec, numeric_stats


def test_histogram_counts_cover_every_present_value():
    rng = Random(7)
    for _ in range(25):
        values = [rng.uniform(-100, 100) for _ in range(rng.randrange(1, 200))]
        stats = numeric_stats(pl.Series(values), 4, HistogramSpec(10, 8))
        assert stats.n == len(values)
        assert stats.histogram is not None
        assert sum(bar.count for bar in stats.histogram.bars) == stats.n


def test_order_statistics_are_monotone():
    rng = Random(11)
    for _ in range(25):
        values = [rng.uniform(-1_000, 1_000) for _ in range(rng.randrange(1, 200))]
        stats = numeric_stats(pl.Series(values), 4)
        assert stats.min is not None
        assert stats.p25 is not None
        assert stats.median is not None
        assert stats.p75 is not None
        assert stats.max is not None
        assert stats.min <= stats.p25 <= stats.median <= stats.p75 <= stats.max


def test_discrete_histogram_counts_every_value():
    rng = Random(13)
    for _ in range(25):
        values = [float(rng.randrange(5)) for _ in range(rng.randrange(1, 200))]
        stats = numeric_stats(pl.Series(values), 4, HistogramSpec(10, 8))
        assert stats.histogram is not None
        assert stats.histogram.kind == "discrete"
        assert sum(bar.count for bar in stats.histogram.bars) == stats.n
