"""Extractors: turn a directory of files into a DuckDB `items` relation.

Every extractor implements one method, ``build_relation(con, base_dir,
glob)``, which must leave a *temporary* table named ``items`` in ``con``
with columns:

    file, <group_cols...>, start_ts, end_ts

It's ``TEMP`` deliberately: ``con`` may be a persistent catalog connection
(see ``ducat.catalog``), and ``items`` is just scratch space for
``sync_product`` to copy into the product's durable table — it shouldn't
itself end up written to disk.

``ducat.queries`` operates purely against that ``file, ..., start_ts,
end_ts`` shape, so it doesn't care which extractor produced it. Two are
provided:

- ``RegexExtractor`` — the info is in the filename. Stays entirely inside
  SQL: DuckDB's ``regexp_extract`` runs vectorized over the ``glob()``
  result, no file I/O beyond the directory listing. Prefer this whenever
  it applies.

- ``PythonExtractor`` — the info is inside the file (a NetCDF/HDF5 header
  attribute, a sidecar JSON, an EXIF tag...). Registers a Python scalar
  UDF with DuckDB that opens one file and returns a ``STRUCT`` of the
  fields you need; DuckDB calls it once per row. Slower (one file open per
  row) but keeps the same relation shape, so ``ducat.core`` doesn't
  need a separate code path.

Writing your own extractor: implement a class with a
``build_relation(con, base_dir, glob)`` method that ends with an ``items``
table of that shape. Nothing else in the package needs to know about it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

import duckdb


class Extractor(Protocol):
    def build_relation(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None: ...


@dataclass(frozen=True)
class RegexExtractor:
    """Extract group columns + start/end timestamps from filenames via regex.

    ``group_cols`` maps output column name -> regex group index (1-based).
    ``start_group``/``end_group`` are regex group indices, parsed with
    ``ts_format`` (a ``strptime`` format string).

    Example — hourly files named ``SIG0-ASCAT-METOPB-12.5km_20260323190000_
    20260323195959_20260430041126.nc``::

        RegexExtractor(
            pattern=r"SIG0-ASCAT-METOP([ABC])-([\\d.]+)km_(\\d{14})_(\\d{14})_(\\d{14})\\.nc$",
            group_cols={"sat": 1, "res": 2},
            start_group=3,
            end_group=4,
        )
    """

    pattern: str
    group_cols: dict[str, int]
    start_group: int
    end_group: int
    ts_format: str = "%Y%m%d%H%M%S"

    def build_relation(self, con: duckdb.DuckDBPyConnection, base_dir: str, glob: str) -> None:
        group_exprs = [
            f"regexp_extract(file, '{self.pattern}', {idx}) AS {name}"
            for name, idx in self.group_cols.items()
        ]
        select_cols = ", ".join([
            "file",
            *group_exprs,
            f"strptime(regexp_extract(file, '{self.pattern}', {self.start_group}), '{self.ts_format}') AS start_ts",
            f"strptime(regexp_extract(file, '{self.pattern}', {self.end_group}), '{self.ts_format}') AS end_ts",
        ])
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE items AS
            SELECT {select_cols}
            FROM glob('{base_dir}/{glob}')
        """)


@dataclass(frozen=True)
class PythonExtractor:
    """Extract group columns + start/end timestamps by opening each file.

    ``fn(path) -> dict`` is called once per matched file and must return
    exactly the keys in ``fields`` (which must include ``"start_ts"`` and
    ``"end_ts"``) with DuckDB-compatible values. ``fields`` maps field name
    -> DuckDB type string.

    Example — timestamps live in a NetCDF global attribute rather than the
    filename::

        def _read_header(path: str) -> dict:
            import xarray as xr
            with xr.open_dataset(path) as ds:
                return {
                    "sat": ds.attrs["platform"],
                    "start_ts": ds.attrs["time_coverage_start"],
                    "end_ts": ds.attrs["time_coverage_end"],
                }

        PythonExtractor(
            fn=_read_header,
            fields={"sat": "VARCHAR", "start_ts": "TIMESTAMP", "end_ts": "TIMESTAMP"},
        )

    Set ``cache_path`` to persist extracted rows to a DuckDB file on disk and
    reuse them across runs — ``fn`` is then only called for files not
    already in the cache, so repeat runs over a mostly-unchanged archive
    skip almost all the file opens. This assumes ``fn``'s output for a given
    path and the ``fields`` schema don't change once cached; if either
    does, delete the cache file (or point ``cache_path`` elsewhere) to force
    a full rebuild — there's no staleness detection.

    This is a different concern from ``ducat.catalog``'s persistence:
    ``cache_path`` avoids re-*opening files* you've already read; the
    catalog avoids re-*running Python at all* by giving other
    processes/tools a durable table to query directly. Use both together
    when file-opens are expensive and you also want a catalog other tools
    can query without going through this package.
    """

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
