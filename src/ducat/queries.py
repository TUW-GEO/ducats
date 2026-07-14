"""Reusable computed queries against a synced catalog table.

Most temporal questions ("which file covers 2026-03-24 19:30", "which
METOP-B files fall in any January") are a one-line ``WHERE`` clause once
you have a synced table — just write the SQL (see the README's Querying
section for examples). This module only holds queries with enough actual
logic behind them (window functions, gap-filling a generated series) that
you'd rather not rederive by hand each time:

- ``find_grid_gaps``: fixed-size buckets expected at a regular cadence
  (e.g. one file per UTC hour). A gap is a bucket with zero files.
- ``find_contiguity_gaps``: variable-length intervals that should chain
  end-to-start (e.g. orbit swaths). A break is any adjacency where the
  next interval's start falls outside ``[min_gap, max_gap]`` of the
  previous interval's end — below ``min_gap`` is an overlap, above
  ``max_gap`` is a gap.

Both take a plain table name, not a product — they work against any table
shaped ``file, <group_cols...>, start_ts, end_ts``, whether that's a
catalog table from ``ducat.catalog`` or something you built yourself.
Pure computation: they return dataclasses, not text — see ``ducat.report``
for turning results into printable output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

import duckdb


def _group_by_clause(group_cols: list[str]) -> str:
    return ", ".join(group_cols) if group_cols else "1"


def _distinct_groups(con: duckdb.DuckDBPyConnection, table: str, group_cols: list[str]) -> list[tuple]:
    if not group_cols:
        return [()]
    cols = ", ".join(group_cols)
    return con.execute(f"SELECT DISTINCT {cols} FROM {table} ORDER BY {cols}").fetchall()


def _group_where(group_cols: list[str], values: tuple) -> tuple[str, list]:
    if not group_cols:
        return "", []
    clause = " AND ".join(f"{c} = ?" for c in group_cols)
    return f"WHERE {clause}", list(values)


@dataclass(frozen=True)
class GridGapReport:
    group: tuple
    range_start: datetime
    range_end: datetime
    present: int
    expected: int
    bucket: timedelta
    missing_ranges: list[tuple[datetime, datetime]] = field(default_factory=list)

    @property
    def missing_count(self) -> int:
        return sum(int((end - start) / self.bucket) + 1 for start, end in self.missing_ranges)


def find_grid_gaps(
    con: duckdb.DuckDBPyConnection,
    table: str,
    group_cols: list[str],
    bucket: timedelta,
) -> list[GridGapReport]:
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _buckets AS
        SELECT DISTINCT {_group_by_clause(group_cols)},
               time_bucket(INTERVAL '{int(bucket.total_seconds())} seconds', start_ts) AS bucket
        FROM {table}
    """)

    reports = []
    for values in _distinct_groups(con, table, group_cols):
        where, params = _group_where(group_cols, values)
        lo, hi, present = con.execute(
            f"SELECT min(bucket), max(bucket), count(*) FROM _buckets {where}", params
        ).fetchone()

        group_filter = (" AND " + " AND ".join(f"b.{c} = ?" for c in group_cols)) if group_cols else ""
        gap_rows = con.execute(
            f"""
            WITH expected AS (
                SELECT unnest(generate_series(?, ?, INTERVAL '{int(bucket.total_seconds())} seconds')) AS bucket
            )
            SELECT e.bucket
            FROM expected e
            LEFT JOIN _buckets b ON b.bucket = e.bucket {group_filter}
            WHERE b.bucket IS NULL
            ORDER BY e.bucket
            """,
            [lo, hi, *values],
        ).fetchall()
        gap_ts = [row[0] for row in gap_rows]

        expected_n = int((hi - lo) / bucket) + 1
        reports.append(GridGapReport(
            group=values,
            range_start=lo,
            range_end=hi,
            present=present,
            expected=expected_n,
            bucket=bucket,
            missing_ranges=_collapse_ranges(gap_ts, bucket),
        ))
    return reports


@dataclass(frozen=True)
class ContiguityBreak:
    group: tuple
    end_ts: datetime
    next_start_ts: datetime
    delta: timedelta
    kind: Literal["gap", "overlap"]
    file: str
    next_file: str


@dataclass(frozen=True)
class ContiguityReport:
    group: tuple
    item_count: int
    breaks: list[ContiguityBreak]


def find_contiguity_gaps(
    con: duckdb.DuckDBPyConnection,
    table: str,
    group_cols: list[str],
    min_gap: timedelta,
    max_gap: timedelta,
) -> list[ContiguityReport]:
    """Flag adjacent items whose delta (next.start - this.end) falls outside
    ``[min_gap, max_gap]``. delta < min_gap is an overlap, delta > max_gap
    is a gap.
    """
    reports = []
    for values in _distinct_groups(con, table, group_cols):
        where, params = _group_where(group_cols, values)
        rows = con.execute(
            f"""
            SELECT end_ts,
                   lead(start_ts) OVER (ORDER BY start_ts) AS next_start,
                   file, lead(file) OVER (ORDER BY start_ts) AS next_file
            FROM {table}
            {where}
            ORDER BY start_ts
            """,
            params,
        ).fetchall()

        breaks = []
        for end_ts, next_start, file, next_file in rows:
            if next_start is None:
                continue
            delta = next_start - end_ts
            if min_gap <= delta <= max_gap:
                continue
            kind = "overlap" if delta < min_gap else "gap"
            breaks.append(ContiguityBreak(values, end_ts, next_start, delta, kind, file, next_file))

        reports.append(ContiguityReport(group=values, item_count=len(rows), breaks=breaks))
    return reports


def _collapse_ranges(ts_list: list, step: timedelta) -> list[tuple]:
    if not ts_list:
        return []
    ranges = []
    start = prev = ts_list[0]
    for t in ts_list[1:]:
        if t - prev == step:
            prev = t
            continue
        ranges.append((start, prev))
        start = prev = t
    ranges.append((start, prev))
    return ranges
