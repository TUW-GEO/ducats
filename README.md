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

Then:

```bash
ducats sync --products-module myproject.products --catalog-path catalog.duckdb
ducats query --catalog-path catalog.duckdb --sql "SELECT file FROM my_files WHERE month(start_ts) = 1"
ducats gaps --catalog-path catalog.duckdb --table my_files --mode grid --bucket 1h
ducats gaps --catalog-path catalog.duckdb --table my_files --mode contiguity --min-gap 0s --max-gap 1s
```

The catalog is a plain DuckDB file.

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
