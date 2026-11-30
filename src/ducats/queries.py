# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

import duckdb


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


_EPOCH = datetime(1970, 1, 1)


@dataclass(frozen=True)
class CoverageReport:
    """Which buckets of one group are covered by its files.

    Buckets are ``[b, b + bucket)``, aligned to 1970-01-01, from the first file's
    bucket to the last one's. Ranges are inclusive pairs of bucket starts.
    """

    group: tuple
    range_start: datetime
    range_end: datetime
    bucket: timedelta
    covered_count: int
    expected: int
    missing_ranges: list[tuple[datetime, datetime]] = field(default_factory=list)
    partial_ranges: list[tuple[datetime, datetime]] = field(default_factory=list)

    @property
    def missing_count(self) -> int:
        return _count(self.missing_ranges, self.bucket)

    @property
    def partial_count(self) -> int:
        return _count(self.partial_ranges, self.bucket)

    def covered(self) -> list[datetime]:
        """The covered buckets' starts."""
        gaps = {b for r in (*self.missing_ranges, *self.partial_ranges) for b in _expand(r, self.bucket)}
        return [b for b in _expand((self.range_start, self.range_end), self.bucket) if b not in gaps]


def find_coverage_gaps(
    con: duckdb.DuckDBPyConnection,
    table: str,
    group_cols: list[str],
    bucket: timedelta,
    tolerance: timedelta = timedelta(0),
) -> list[CoverageReport]:
    """Buckets not fully covered by the union of each group's ``[start_ts, end_ts]``.

    A bucket is covered when one stretch of files spans it, missing when files
    overlap it by no more than ``tolerance``, and partial otherwise. Breaks between
    files and shortfalls at a bucket's edges of up to ``tolerance`` are ignored, e.g.
    1 s for files that end at 10:59:59 and the next starting at 11:00:00. A file
    without ``end_ts`` covers the bucket it starts in.
    """
    reports = []
    for values in _distinct_groups(con, table, group_cols):
        where, params = _group_where(group_cols, values)
        rows = con.execute(
            f"SELECT start_ts, end_ts FROM {table} {where} ORDER BY start_ts", params
        ).fetchall()
        intervals = []
        for start, end in rows:
            if start is None:
                continue
            if end is None:
                start = _floor(start, bucket)
                end = start + bucket
            intervals.append((start, max(start, end)))
        if not intervals:
            continue

        # merge into stretches whose breaks are at most `tolerance`
        stretches = [list(intervals[0])]
        for start, end in intervals[1:]:
            if start <= stretches[-1][1] + tolerance:
                stretches[-1][1] = max(stretches[-1][1], end)
            else:
                stretches.append([start, end])

        status: dict[datetime, str] = {}
        for start, end in stretches:
            b = _floor(start, bucket)
            while b < end:
                b_end = b + bucket
                if start <= b + tolerance and end >= b_end - tolerance:
                    status[b] = "covered"
                elif min(end, b_end) - max(start, b) > tolerance and status.get(b) != "covered":
                    status[b] = "partial"
                b = b_end

        if not status:
            continue
        lo, hi = min(status), max(status)
        everything = _expand((lo, hi), bucket)
        missing = [b for b in everything if b not in status]
        partial = [b for b in everything if status.get(b) == "partial"]
        reports.append(CoverageReport(
            group=values,
            range_start=lo,
            range_end=hi,
            bucket=bucket,
            covered_count=sum(1 for s in status.values() if s == "covered"),
            expected=len(everything),
            missing_ranges=_collapse_ranges(missing, bucket),
            partial_ranges=_collapse_ranges(partial, bucket),
        ))
    return reports


def _floor(t: datetime, bucket: timedelta) -> datetime:
    return _EPOCH + ((t - _EPOCH) // bucket) * bucket


def _expand(r: tuple[datetime, datetime], bucket: timedelta) -> list[datetime]:
    out, b = [], r[0]
    while b <= r[1]:
        out.append(b)
        b += bucket
    return out


def _count(ranges: list[tuple[datetime, datetime]], bucket: timedelta) -> int:
    return sum(int((end - start) / bucket) + 1 for start, end in ranges)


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
            if next_start is None or end_ts is None:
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
