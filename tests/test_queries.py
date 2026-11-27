# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from datetime import datetime, timedelta

import duckdb
import pytest

from ducats.queries import find_contiguity_gaps, find_grid_gaps


@pytest.fixture
def con():
    return duckdb.connect()


def test_find_grid_gaps_detects_missing_hour(con):
    con.execute("""
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('a', 'sat1', TIMESTAMP '2026-01-01 00:00:00'),
            ('b', 'sat1', TIMESTAMP '2026-01-01 01:00:00'),
            -- 02:00 missing
            ('c', 'sat1', TIMESTAMP '2026-01-01 03:00:00')
        ) AS x(file, sat, start_ts)
    """)
    reports = find_grid_gaps(con, "t", group_cols=["sat"], bucket=timedelta(hours=1))
    assert len(reports) == 1
    r = reports[0]
    assert r.group == ("sat1",)
    assert r.present == 3
    assert r.expected == 4
    assert r.missing_count == 1
    assert r.missing_ranges == [(datetime(2026, 1, 1, 2, 0), datetime(2026, 1, 1, 2, 0))]


def test_find_grid_gaps_collapses_consecutive_missing_hours(con):
    con.execute("""
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('a', TIMESTAMP '2026-01-01 00:00:00'),
            -- 01:00, 02:00, 03:00 missing
            ('b', TIMESTAMP '2026-01-01 04:00:00')
        ) AS x(file, start_ts)
    """)
    reports = find_grid_gaps(con, "t", group_cols=[], bucket=timedelta(hours=1))
    assert len(reports) == 1
    r = reports[0]
    assert r.missing_count == 3
    assert len(r.missing_ranges) == 1
    start, end = r.missing_ranges[0]
    assert (end - start) == timedelta(hours=2)


def test_find_grid_gaps_no_gaps(con):
    con.execute("""
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('a', TIMESTAMP '2026-01-01 00:00:00'),
            ('b', TIMESTAMP '2026-01-01 01:00:00')
        ) AS x(file, start_ts)
    """)
    reports = find_grid_gaps(con, "t", group_cols=[], bucket=timedelta(hours=1))
    assert reports[0].missing_count == 0
    assert reports[0].missing_ranges == []


def test_find_contiguity_gaps_flags_gap_and_overlap(con):
    con.execute("""
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('a', TIMESTAMP '2026-01-01 00:00:00', TIMESTAMP '2026-01-01 00:14:59'),
            -- next starts exactly 1s after this ends: fine (within [0s, 1s])
            ('b', TIMESTAMP '2026-01-01 00:15:00', TIMESTAMP '2026-01-01 00:29:59'),
            -- overlap: next starts before this ends
            ('c', TIMESTAMP '2026-01-01 00:29:00', TIMESTAMP '2026-01-01 00:44:59'),
            -- real gap: 5 minute hole
            ('d', TIMESTAMP '2026-01-01 00:50:00', TIMESTAMP '2026-01-01 01:04:59')
        ) AS x(file, start_ts, end_ts)
    """)
    reports = find_contiguity_gaps(
        con, "t", group_cols=[], min_gap=timedelta(seconds=0), max_gap=timedelta(seconds=1)
    )
    assert len(reports) == 1
    breaks = reports[0].breaks
    assert reports[0].item_count == 4
    assert len(breaks) == 2
    assert breaks[0].kind == "overlap"
    assert breaks[0].file == "b"
    assert breaks[1].kind == "gap"
    assert breaks[1].file == "c"


def test_find_contiguity_gaps_groups_independently(con):
    con.execute("""
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('a1', 'sat1', TIMESTAMP '2026-01-01 00:00:00', TIMESTAMP '2026-01-01 00:14:59'),
            ('a2', 'sat1', TIMESTAMP '2026-01-01 00:15:00', TIMESTAMP '2026-01-01 00:29:59'),
            ('b1', 'sat2', TIMESTAMP '2026-01-01 00:00:00', TIMESTAMP '2026-01-01 00:14:59'),
            -- sat2 has a real gap; sat1 does not
            ('b2', 'sat2', TIMESTAMP '2026-01-01 01:00:00', TIMESTAMP '2026-01-01 01:14:59')
        ) AS x(file, sat, start_ts, end_ts)
    """)
    reports = find_contiguity_gaps(
        con, "t", group_cols=["sat"], min_gap=timedelta(seconds=0), max_gap=timedelta(seconds=1)
    )
    by_group = {r.group: r for r in reports}
    assert len(by_group[("sat1",)].breaks) == 0
    assert len(by_group[("sat2",)].breaks) == 1


def test_find_contiguity_gaps_skips_unknown_end(con):
    con.execute("""
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('a', TIMESTAMP '2026-01-01 00:00:00', CAST(NULL AS TIMESTAMP)),
            ('b', TIMESTAMP '2026-01-01 00:15:00', CAST(NULL AS TIMESTAMP))
        ) AS x(file, start_ts, end_ts)
    """)
    reports = find_contiguity_gaps(
        con, "t", group_cols=[], min_gap=timedelta(seconds=0), max_gap=timedelta(seconds=1)
    )
    assert len(reports) == 1
    assert reports[0].breaks == []
