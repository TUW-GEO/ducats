# ducats

A DuckDB catalog of the files in a directory or bucket: one row per file, with
its group columns and start/end time, synced from a glob.

```bash
pip install ducats
```

## Usage

Register a product in a module:

```python
from ducats import ProductConfig, RegexExtractor, register_product

register_product(ProductConfig(
    name="my_files",
    base_dir="/data/my_product",
    glob="**/*.nc",
    extractor=RegexExtractor(r"my_product_(?P<start>\d{14})_(?P<end>\d{14})\.nc$"),
))
```

Each registered product becomes a table in the catalog with columns `file`,
the extractor's group columns (here none), `start_ts` and `end_ts`.

### sync

```bash
ducats sync --products-module myproject.products --catalog-path catalog.duckdb
```

Imports the given modules (repeat `--products-module` for several), globs each
registered product's files and rebuilds its table. Files that are gone from
disk drop out. `--product NAME` syncs only one. `ducats status` shows when
each table was last synced and how many rows it has.

Without `--catalog-path` the catalog is in memory and lost when the command
exits.

### query

```bash
ducats query --catalog-path catalog.duckdb --sql \
  "SELECT file FROM my_files WHERE start_ts <= '2026-03-24 10:00' AND end_ts >= '2026-03-24 10:00'"
```

Runs any SQL against the catalog and prints up to `--max-rows` rows (default
100). The catalog is a plain DuckDB file, so `duckdb catalog.duckdb` or
`duckdb.connect("catalog.duckdb")` work as well.

### gaps

Two checks, per group in `--group-cols` (e.g. `sat`), or over the whole table:

```bash
ducats gaps --catalog-path catalog.duckdb --table my_files --mode grid --bucket 1h
```

`grid` is for files at a fixed cadence: it reports every `--bucket`-sized
interval between the first and last file that has no file starting in it.

```bash
ducats gaps --catalog-path catalog.duckdb --table my_files --group-cols sat \
  --mode contiguity --min-gap 0s --max-gap 1s
```

`contiguity` is for files that should follow each other end to start (e.g.
orbit segments): it reports each pair of consecutive files where the next
`start_ts` minus this `end_ts` is below `--min-gap` (overlap) or above
`--max-gap` (gap). Files without an `end_ts` are skipped.

From Python: `ducats.queries.find_grid_gaps` and `find_contiguity_gaps`
return dataclasses; `ducats.report` formats them as text.

## Extractors

- `RegexExtractor(pattern, ts_format="%Y%m%d%H%M%S")`: fields from the file
  name. `start` is required, `end` is optional, other named groups become
  columns.
- `PythonExtractor(fn, fields, cache_path=None)`: `fn(path)` returns a dict
  of `fields` (including `start_ts`, `end_ts`). With `cache_path`, results
  are kept between runs.

## Development

```bash
uv sync
uv run pytest
```
