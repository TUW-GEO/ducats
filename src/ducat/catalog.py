"""Maintain a durable, queryable catalog of file coverage.

This is the core job of the package: keep a DuckDB table per product, in
sync with what's actually on disk, so temporal questions ("which file
covers this timestamp", "which METOP-B files fall in any January", "where
are the gaps") are answered with plain SQL against a table that's cheap to
query — not by this package implementing each question as a function.

    con = open_catalog("/data/catalog.duckdb")
    sync_product(con, PRODUCTS["resample"])
    con.sql("SELECT file FROM resample WHERE sat = 'B' AND start_ts <= ? AND end_ts >= ?", ...)

Point ``open_catalog`` at a real path and the table persists across
processes — open it later from another Python process, a notebook, or the
plain ``duckdb`` CLI, and query it with no dependency on this package at
all. Pass no path (or ``None``) for a throwaway in-memory catalog, useful
for one-off scripts or tests.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

import duckdb

from .registry import ProductConfig


def open_catalog(db_path: str | None = None) -> duckdb.DuckDBPyConnection:
    """Open (creating if needed) a catalog database. ``db_path=None`` gives
    an in-memory connection — nothing persists past this process."""
    return duckdb.connect(db_path) if db_path else duckdb.connect()


def sync_product(con: duckdb.DuckDBPyConnection, product: ProductConfig) -> int:
    """(Re)build the ``product.name`` table in ``con`` to match what's on
    disk right now. Returns the row count.

    Whether this is cheap or does real incremental work depends on the
    product's extractor: ``RegexExtractor`` always does a full (fast,
    file-I/O-free) rebuild; ``PythonExtractor`` only opens files it hasn't
    already cached (see its ``cache_path``). Either way, the *catalog*
    table for this product always ends up reflecting the current glob —
    files that disappeared from disk are dropped from the table.
    """
    product.extractor.build_relation(con, product.base_dir, product.glob)
    con.execute(f"CREATE OR REPLACE TABLE {product.name} AS SELECT * FROM items")
    count = con.execute(f"SELECT count(*) FROM {product.name}").fetchone()[0]
    _record_sync(con, product.name, count)
    return count


def sync_products(con: duckdb.DuckDBPyConnection, products: Iterable[ProductConfig]) -> dict[str, int]:
    """Sync several products in one call. Returns ``{name: row_count}``."""
    return {p.name: sync_product(con, p) for p in products}


def _record_sync(con: duckdb.DuckDBPyConnection, product_name: str, count: int) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS _ducat_sync_log (
            product VARCHAR PRIMARY KEY,
            synced_at TIMESTAMP,
            row_count BIGINT
        )
    """)
    con.execute(
        """
        INSERT INTO _ducat_sync_log VALUES (?, ?, ?)
        ON CONFLICT (product) DO UPDATE SET synced_at = excluded.synced_at, row_count = excluded.row_count
        """,
        [product_name, datetime.now(timezone.utc).replace(tzinfo=None), count],
    )


def sync_status(con: duckdb.DuckDBPyConnection) -> list[tuple]:
    """Return ``(product, synced_at, row_count)`` rows for every product
    that has ever been synced against this connection."""
    exists = con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = '_ducat_sync_log'"
    ).fetchone()[0]
    if not exists:
        return []
    return con.execute("SELECT product, synced_at, row_count FROM _ducat_sync_log ORDER BY product").fetchall()
