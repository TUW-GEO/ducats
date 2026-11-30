# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from datetime import datetime, timedelta

import duckdb
import pytest

from ducats.queries import find_contiguity_gaps, find_coverage_gaps


@pytest.fixture
def con():
    return duckdb.connect()


H = timedelta(hours=1)


def _t(hhmmss: str) -> datetime:
    return datetime.fromisoformat(f"2026-01-01 {hhmmss}")


def _table(con, rows, groups=False):
    """rows: (file, [sat,] start 'HH:MM:SS', end 'HH:MM:SS' or None)"""
    con.execute(
        "CREATE TABLE t (file VARCHAR, sat VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP)"
    )
    for row in rows:
        file, sat, start, end = row if groups else (row[0], "s", *row[1:])
        con.execute(
            "INSERT INTO t VALUES (?, ?, ?, ?)",
            [file, sat, _t(start), _t(end) if end else None],
        )


def _one(con, **kwargs):
    reports = find_coverage_gaps(con, "t", group_cols=[], bucket=H, **kwargs)
    assert len(reports) == 1
    return reports[0]


def test_coverage_file_spanning_buckets_covers_them(con):
    # one file from 00:00 to 03:00: no file starts at 01:00 or 02:00, both are covered
    _table(con, [("a", "00:00:00", "03:00:00")])
    r = _one(con)
    assert (r.range_start, r.range_end) == (_t("00:00:00"), _t("02:00:00"))
    assert r.missing_ranges == [] and r.partial_ranges == []
    assert r.covered() == [_t("00:00:00"), _t("01:00:00"), _t("02:00:00")]


def test_coverage_file_ending_in_bucket_is_partial(con):
    # 00:00-01:20, then nothing until 03:00: 01:00 partial, 02:00 missing
    _table(con, [("a", "00:00:00", "01:20:00"), ("b", "03:00:00", "04:00:00")])
    r = _one(con)
    assert r.partial_ranges == [(_t("01:00:00"), _t("01:00:00"))]
    assert r.missing_ranges == [(_t("02:00:00"), _t("02:00:00"))]
    assert (r.covered_count, r.partial_count, r.missing_count, r.expected) == (2, 1, 1, 4)


def test_coverage_file_starting_in_bucket_is_partial(con):
    # 00:40-02:00: 00:00 is only partly covered, 01:00 fully
    _table(con, [("a", "00:40:00", "02:00:00")])
    r = _one(con)
    assert r.partial_ranges == [(_t("00:00:00"), _t("00:00:00"))]
    assert r.covered() == [_t("01:00:00")]


def test_coverage_chained_files_cover_together(con):
    _table(con, [("a", "00:00:00", "00:30:00"), ("b", "00:30:00", "01:00:00")])
    r = _one(con)
    assert r.covered() == [_t("00:00:00")]
    assert r.partial_ranges == [] and r.missing_ranges == []


def test_coverage_break_inside_bucket_is_partial(con):
    _table(con, [("a", "00:00:00", "00:20:00"), ("b", "00:30:00", "01:00:00")])
    assert _one(con).partial_ranges == [(_t("00:00:00"), _t("00:00:00"))]


def test_coverage_tolerance_for_inclusive_end_times(con):
    # hourly files stamped 00:00:00-00:59:59
    _table(con, [("a", "00:00:00", "00:59:59"), ("b", "01:00:00", "01:59:59")])
    assert _one(con).partial_count == 2
    r = _one(con, tolerance=timedelta(seconds=1))
    assert r.covered() == [_t("00:00:00"), _t("01:00:00")]
    assert r.partial_ranges == [] and r.missing_ranges == []


def test_coverage_overlap_within_tolerance_is_missing(con):
    # ends 0.5 s into 01:00, next file at 03:00: 01:00 and 02:00 missing, not partial
    con.execute("CREATE TABLE t (file VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP)")
    con.execute("INSERT INTO t VALUES ('a', '2026-01-01 00:00:00', '2026-01-01 01:00:00.5'),"
                " ('b', '2026-01-01 03:00:00', '2026-01-01 04:00:00')")
    r = _one(con, tolerance=timedelta(seconds=1))
    assert r.missing_ranges == [(_t("01:00:00"), _t("02:00:00"))]
    assert r.partial_ranges == []


def test_coverage_start_only_files_cover_their_bucket(con):
    _table(con, [("a", "00:00:00", None), ("b", "01:00:00", None), ("c", "03:00:00", None)])
    r = _one(con)
    assert r.missing_ranges == [(_t("02:00:00"), _t("02:00:00"))]
    assert (r.covered_count, r.expected) == (3, 4)


def test_coverage_collapses_consecutive_missing_buckets(con):
    _table(con, [("a", "00:00:00", None), ("b", "04:00:00", None)])
    r = _one(con)
    assert r.missing_ranges == [(_t("01:00:00"), _t("03:00:00"))]
    assert r.missing_count == 3


def test_coverage_groups_independently(con):
    _table(con, [
        ("a", "M01", "00:00:00", "02:00:00"),
        ("b", "M03", "00:00:00", "00:30:00"),
        ("c", "M03", "01:00:00", "02:00:00"),
    ], groups=True)
    reports = find_coverage_gaps(con, "t", group_cols=["sat"], bucket=H)
    by_sat = {r.group: r for r in reports}
    assert by_sat[("M01",)].partial_ranges == []
    assert by_sat[("M03",)].partial_ranges == [(_t("00:00:00"), _t("00:00:00"))]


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
