"""Build, swap and patch the in-memory analytics snapshot."""

import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import polars as pl

from comfylens.analytics.prompts import empty_prompt_frames
from comfylens.analytics.snapshot import Snapshot, derive_images
from comfylens.config import Config
from comfylens.db import (
    FILES_SCHEMA,
    GENERATIONS_SCHEMA,
    LORAS_SCHEMA,
    TAGS_SCHEMA,
    CatalogMissing,
    connect_readonly,
    files_frame,
    generations_frame,
    has_fts,
    loras_frame,
    tags_frame,
)
from comfylens.shell.prompts import build_prompt_frames
from comfylens.shell.settings import resolve_workers


def _local_date(stamp: int):
    return datetime.fromtimestamp(stamp).date()


def empty_snapshot() -> Snapshot:
    images = derive_images(
        pl.DataFrame(schema=FILES_SCHEMA),
        pl.DataFrame(schema=GENERATIONS_SCHEMA),
        pl.DataFrame(schema=TAGS_SCHEMA),
        _local_date,
    )
    return Snapshot(
        images=images,
        loras=pl.DataFrame(schema=LORAS_SCHEMA),
        fts=False,
        built_at=time.time(),
        prompts=empty_prompt_frames(),
    )


def build_snapshot(catalog: Path) -> Snapshot:
    """Everything except prompt frames. Raises CatalogMissing without a usable catalog."""
    conn = connect_readonly(catalog)
    try:
        return snapshot_from_conn(conn)
    finally:
        conn.close()


def snapshot_from_conn(conn: sqlite3.Connection) -> Snapshot:
    """Everything except prompt frames, from one read transaction's consistent catalog view."""
    conn.execute("BEGIN")
    try:
        files = files_frame(conn)
        gens = generations_frame(conn)
        return Snapshot(
            images=derive_images(files, gens, tags_frame(conn), _local_date),
            loras=loras_frame(conn),
            fts=has_fts(conn),
            built_at=time.time(),
        )
    finally:
        conn.execute("ROLLBACK")  # read-only: autocommit connections ignore conn.rollback()


def prompt_rows(catalog: Path) -> list[tuple[int, str | None, str | None]]:
    conn = connect_readonly(catalog)
    try:
        return conn.execute(
            "SELECT file_id, positive_prompt, negative_prompt FROM generations"
        ).fetchall()
    finally:
        conn.close()


# An edit already committed to the catalog, applied to a snapshot.
Patch = Callable[[Snapshot], Snapshot]


class SnapshotStore:
    """Holds the current snapshot; rebuilds swap it in atomically, edits patch it.

    Neither waits for the other. A rebuild may read the catalog before or after an edit commits,
    so every patch made while it runs is applied again to its result just before the swap.
    """

    def __init__(self, catalog: Path, config: Config) -> None:
        self.catalog = catalog
        self.config = config
        self._current = empty_snapshot()
        self._building = threading.Lock()  # one rebuild at a time
        self._swap = threading.Lock()  # a patch or a swap: both take microseconds to milliseconds
        self._replay: list[Patch] | None = None  # patches made while a rebuild runs

    @property
    def current(self) -> Snapshot:
        return self._current

    def rebuild(self, *, prompts_in_background: bool = True) -> Snapshot:
        with self._building:
            with self._swap:
                self._replay = []
            try:
                try:
                    snap = build_snapshot(self.catalog)
                except CatalogMissing:
                    snap = empty_snapshot()
            except BaseException:
                with self._swap:
                    self._replay = None
                raise
            with self._swap:
                for patch in self._replay:
                    snap = patch(snap)
                self._replay = None
                self._current = snap
        if snap.prompts is None:
            if prompts_in_background:
                threading.Thread(
                    target=self._build_prompts, args=(snap,), name="prompt-frames", daemon=True
                ).start()
            else:
                self._build_prompts(snap)
        return snap

    def patch(self, patch: Patch) -> None:
        """Apply an edit committed to the catalog to the served snapshot, and to the one a
        running rebuild is about to swap in."""
        with self._swap:
            self._current = replace(patch(self._current), built_at=time.time())
            if self._replay is not None:
                self._replay.append(patch)

    def _build_prompts(self, snap: Snapshot) -> None:
        try:
            rows = prompt_rows(self.catalog)
        except CatalogMissing:
            rows = []
        frames = build_prompt_frames(
            rows, self.config.prompts, resolve_workers(self.config.index.workers)
        )
        with self._swap:
            if self._current is snap:
                self._current = replace(snap, prompts=frames, built_at=time.time())
