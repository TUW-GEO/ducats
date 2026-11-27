# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

import duckdb

from .registry import ProductConfig


def open_catalog(db_path: str | None = None) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(db_path) if db_path else duckdb.connect()


def sync_product(con: duckdb.DuckDBPyConnection, product: ProductConfig) -> int:
    product.extractor.build_relation(con, product.base_dir, product.glob)
    con.execute(f"CREATE OR REPLACE TABLE {product.name} AS SELECT * FROM items")
    count = con.execute(f"SELECT count(*) FROM {product.name}").fetchone()[0]
    _record_sync(con, product.name, count)
    return count


def sync_products(con: duckdb.DuckDBPyConnection, products: Iterable[ProductConfig]) -> dict[str, int]:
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
    exists = con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = '_ducat_sync_log'"
    ).fetchone()[0]
    if not exists:
        return []
    return con.execute("SELECT product, synced_at, row_count FROM _ducat_sync_log ORDER BY product").fetchall()
