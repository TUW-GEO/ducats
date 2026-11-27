# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from pathlib import Path

import duckdb

from ducats.extract import PythonExtractor


def test_python_extractor_cache_skips_seen_files(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("a")
    (data_dir / "b.txt").write_text("b")

    calls: list[str] = []

    def fn(path: str) -> dict:
        calls.append(path)
        return {"start_ts": "2026-01-01 00:00:00", "end_ts": "2026-01-01 01:00:00"}

    cache_path = str(tmp_path / "cache.duckdb")
    extractor = PythonExtractor(
        fn=fn,
        fields={"start_ts": "TIMESTAMP", "end_ts": "TIMESTAMP"},
        cache_path=cache_path,
    )

    con1 = duckdb.connect()
    extractor.build_relation(con1, str(data_dir), "*.txt")
    assert len(calls) == 2
    assert con1.execute("SELECT count(*) FROM items").fetchone()[0] == 2
    con1.close()

    # Second "session": fresh connection, same cache file, no new files —
    # fn should not be called again.
    calls.clear()
    con2 = duckdb.connect()
    extractor.build_relation(con2, str(data_dir), "*.txt")
    assert calls == []
    assert con2.execute("SELECT count(*) FROM items").fetchone()[0] == 2
    con2.close()

    # Third "session": one new file added — fn called only for that one.
    (data_dir / "c.txt").write_text("c")
    calls.clear()
    con3 = duckdb.connect()
    extractor.build_relation(con3, str(data_dir), "*.txt")
    assert calls == [str(data_dir / "c.txt")]
    assert con3.execute("SELECT count(*) FROM items").fetchone()[0] == 3
    con3.close()
