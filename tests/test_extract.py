# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from datetime import datetime
from pathlib import Path

import duckdb
import pytest

from ducats.extract import PythonExtractor, RegexExtractor


def _assert_items_shape(con: duckdb.DuckDBPyConnection, expected_cols: list[str]) -> None:
    described = con.execute("DESCRIBE items").fetchall()
    assert [c[0] for c in described] == expected_cols
    types = {c[0]: c[1] for c in described}
    assert types["file"] == "VARCHAR"
    assert types["start_ts"] == "TIMESTAMP"
    assert types["end_ts"] == "TIMESTAMP"


def test_regex_extractor_items_shape_with_group_cols(tmp_path: Path):
    (tmp_path / "product_M02_12.5km_20260323190000_20260323195959.nc").write_text("x")
    con = duckdb.connect()
    RegexExtractor(
        pattern=r"product_(?P<sat>M\d{2})_(?P<res>[\d.]+)km_(?P<start>\d{14})_(?P<end>\d{14})\.nc$",
    ).build_relation(con, str(tmp_path), "*.nc")

    _assert_items_shape(con, ["file", "sat", "res", "start_ts", "end_ts"])
    row = con.execute("SELECT sat, res, start_ts, end_ts FROM items").fetchone()
    assert row == ("M02", "12.5", datetime(2026, 3, 23, 19, 0, 0), datetime(2026, 3, 23, 19, 59, 59))


def test_regex_extractor_items_shape_without_group_cols(tmp_path: Path):
    (tmp_path / "widget_20260101000000_20260101005959.dat").write_text("x")
    con = duckdb.connect()
    RegexExtractor(
        pattern=r"widget_(?P<start>\d{14})_(?P<end>\d{14})\.dat$",
    ).build_relation(con, str(tmp_path), "*.dat")

    _assert_items_shape(con, ["file", "start_ts", "end_ts"])


def test_regex_extractor_end_optional_is_null(tmp_path: Path):
    (tmp_path / "scene_20260101095743.dat").write_text("x")
    con = duckdb.connect()
    RegexExtractor(
        pattern=r"scene_(?P<start>\d{14})\.dat$",
    ).build_relation(con, str(tmp_path), "*.dat")

    _assert_items_shape(con, ["file", "start_ts", "end_ts"])
    row = con.execute("SELECT start_ts, end_ts FROM items").fetchone()
    assert row == (datetime(2026, 1, 1, 9, 57, 43), None)


def test_regex_extractor_requires_start_group(tmp_path: Path):
    with pytest.raises(ValueError, match="start"):
        RegexExtractor(pattern=r"widget_(?P<end>\d{14})\.dat$")


def test_python_extractor_items_shape(tmp_path: Path):
    (tmp_path / "a.txt").write_text("a")

    def fn(path: str) -> dict:
        return {"sat": "M02", "start_ts": "2026-01-01 00:00:00", "end_ts": "2026-01-01 01:00:00"}

    con = duckdb.connect()
    PythonExtractor(
        fn=fn,
        fields={"sat": "VARCHAR", "start_ts": "TIMESTAMP", "end_ts": "TIMESTAMP"},
    ).build_relation(con, str(tmp_path), "*.txt")

    _assert_items_shape(con, ["file", "sat", "start_ts", "end_ts"])
    row = con.execute("SELECT sat, start_ts, end_ts FROM items").fetchone()
    assert row == ("M02", datetime(2026, 1, 1), datetime(2026, 1, 1, 1))
