# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Protocol

import duckdb


class Extractor(Protocol):
    def build_relation(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None: ...


@dataclass(frozen=True)
class RegexExtractor:
    pattern: str
    ts_format: str = "%Y%m%d%H%M%S"

    def __post_init__(self) -> None:
        groupindex = re.compile(self.pattern).groupindex
        if "start" not in groupindex:
            raise ValueError("pattern must define a named group (?P<start>...)")
        object.__setattr__(self, "_groupindex", groupindex)

    def build_relation(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None:
        group_exprs = [
            f"regexp_extract(file, '{self.pattern}', {idx}) AS {name}"
            for name, idx in self._groupindex.items()
            if name not in ("start", "end")
        ]
        start_expr = f"strptime(regexp_extract(file, '{self.pattern}', {self._groupindex['start']}), '{self.ts_format}')"
        end_idx = self._groupindex.get("end")
        end_expr = (
            "CAST(NULL AS TIMESTAMP)"
            if end_idx is None
            else f"strptime(regexp_extract(file, '{self.pattern}', {end_idx}), '{self.ts_format}')"
        )
        select_cols = ", ".join([
            "file",
            *group_exprs,
            f"{start_expr} AS start_ts",
            f"{end_expr} AS end_ts",
        ])
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE items AS
            SELECT {select_cols}
            FROM glob('{base_dir}/{glob}')
        """)


@dataclass(frozen=True)
class PythonExtractor:
    fn: Callable[[str], dict]
    fields: dict[str, str]
    cache_path: str | None = None

    def build_relation(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None:
        if self.cache_path is None:
            self._build_uncached(con, base_dir, glob)
        else:
            self._build_cached(con, base_dir, glob)

    def _build_uncached(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None:
        ret_type = duckdb.struct_type(self.fields)
        con.create_function("extract_meta", self.fn, [str], ret_type, side_effects=True)
        struct_cols = ", ".join(f"(m.meta).{name} AS {name}" for name in self.fields)
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE items AS
            SELECT file, {struct_cols}
            FROM (
                SELECT file, extract_meta(file) AS meta
                FROM glob('{base_dir}/{glob}')
            ) m
        """)

    def _build_cached(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None:
        field_ddl = ", ".join(f"{name} {ty}" for name, ty in self.fields.items())
        con.execute(f"ATTACH '{self.cache_path}' AS ducat_cache")
        con.execute(f"CREATE TABLE IF NOT EXISTS ducat_cache.extracted (file VARCHAR PRIMARY KEY, {field_ddl})")
        con.execute(f"CREATE OR REPLACE TEMP TABLE _globbed AS SELECT file FROM glob('{base_dir}/{glob}')")

        ret_type = duckdb.struct_type(self.fields)
        con.create_function("extract_meta", self.fn, [str], ret_type, side_effects=True)
        struct_cols = ", ".join(f"(m.meta).{name} AS {name}" for name in self.fields)
        con.execute(f"""
            INSERT INTO ducat_cache.extracted
            SELECT file, {struct_cols}
            FROM (
                SELECT file, extract_meta(file) AS meta
                FROM _globbed
                WHERE file NOT IN (SELECT file FROM ducat_cache.extracted)
            ) m
        """)

        con.execute("""
            CREATE OR REPLACE TEMP TABLE items AS
            SELECT e.* FROM ducat_cache.extracted e
            JOIN _globbed g USING (file)
        """)
