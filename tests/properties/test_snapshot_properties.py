"""Snapshot patches change only their target and keep every other row and field."""

from datetime import date

import polars as pl

from comfylens.analytics.snapshot import Snapshot, apply_removal, apply_rename, apply_tags


def _snapshot() -> Snapshot:
    return Snapshot(
        images=pl.DataFrame(
            {
                "id": [1, 2, 3],
                "rel_path": ["a.png", "b.png", "c.png"],
                "generated_at": [10, 20, 30],
                "date": [date(1970, 1, 1), date(1970, 1, 2), date(1970, 1, 3)],
                "tags": pl.Series([[], [], []], dtype=pl.List(pl.String)),
            },
            schema={
                "id": pl.Int64,
                "rel_path": pl.String,
                "generated_at": pl.Int64,
                "date": pl.Date,
                "tags": pl.List(pl.String),
            },
        ),
        loras=pl.DataFrame({"file_id": [1, 3]}, schema={"file_id": pl.Int64}),
        fts=False,
        built_at=5.0,
    )


def test_rename_changes_one_row_only():
    before = _snapshot()
    after = apply_rename(before, 2, "renamed.png", 99, date(1970, 1, 1))
    changed = after.images.filter(pl.col("id") == 2).row(0, named=True)
    assert changed["rel_path"] == "renamed.png"
    assert changed["generated_at"] == 99
    assert changed["date"] == date(1970, 1, 1)
    assert after.images.filter(pl.col("id") != 2).equals(before.images.filter(pl.col("id") != 2))
    assert after.built_at == before.built_at


def test_tags_change_one_row_only():
    before = _snapshot()
    after = apply_tags(before, {2: ["fox", "red"]})
    assert after.images.filter(pl.col("id") == 2)["tags"].to_list() == [["fox", "red"]]
    assert after.images.filter(pl.col("id") != 2).equals(before.images.filter(pl.col("id") != 2))


def test_removal_drops_the_file_and_its_loras():
    before = _snapshot()
    after = apply_removal(before, [2])
    assert after.images["id"].to_list() == [1, 3]
    assert after.loras["file_id"].to_list() == [1, 3]
    assert after.images.equals(before.images.filter(pl.col("id") != 2))
