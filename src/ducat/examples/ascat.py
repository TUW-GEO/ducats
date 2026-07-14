"""Two real-world example products.

Import this module (or use it as a template for your own) to register:

- ``resample``: hourly resampled NetCDFs, one file per UTC hour per
  (satellite, resolution).
- ``raw``: raw orbit-swath zips that should chain end-to-start with a
  filename-rounding-tolerant 0-1s gap between them.

Neither needs a ``PythonExtractor``: both carry everything they need
(satellite, start, end) in the filename. See ``ducat.extract`` for when
you'd reach for one instead (e.g. timestamps buried in a file header).

Sync, then just query:

    uv run ducat sync --products-module ducat.examples.ascat --catalog-path /tmp/ascat.duckdb

    # which files cover this instant?
    uv run ducat query --catalog-path /tmp/ascat.duckdb --sql \\
        "SELECT file FROM resample WHERE sat='B' AND res='12.5' \\
         AND start_ts <= '2026-03-24 20:00:00' AND end_ts >= '2026-03-24 20:00:00'"

    # which METOP-B files fall in any January?
    uv run ducat query --catalog-path /tmp/ascat.duckdb --sql \\
        "SELECT file FROM resample WHERE sat='B' AND month(start_ts) = 1"

The two computed gap queries (real logic, not one-liners) still live in
ducat.queries / the `gaps` subcommand:

    uv run ducat gaps --catalog-path /tmp/ascat.duckdb --table resample \\
        --group-cols sat,res --mode grid --bucket 1h

    uv run ducat gaps --catalog-path /tmp/ascat.duckdb --table raw \\
        --group-cols sat --mode contiguity --min-gap 0s --max-gap 1s
"""

from __future__ import annotations

from ducat.extract import RegexExtractor
from ducat.registry import ProductConfig, register_product

RESAMPLE = register_product(ProductConfig(
    name="resample",
    base_dir="/home/charriso/radar01/data/RADAR/ascat/ascat_resample_nrt",
    glob="**/*.nc",
    extractor=RegexExtractor(
        pattern=r"SIG0-ASCAT-METOP([ABC])-([\d.]+)km_(\d{14})_(\d{14})_(\d{14})\.nc$",
        group_cols={"sat": 1, "res": 2},
        start_group=3,
        end_group=4,
    ),
    group_cols=["sat", "res"],
))

RAW = register_product(ProductConfig(
    name="raw",
    base_dir="/home/charriso/radar01/data/RADAR/ascat/eumdac_nrt",
    glob="*.zip",
    extractor=RegexExtractor(
        pattern=r"ASCA_SZF_1B_(M\d{2})_(\d{14})Z_(\d{14})Z_.+\.zip$",
        group_cols={"sat": 1},
        start_group=2,
        end_group=3,
    ),
    group_cols=["sat"],
))

# For raw's contiguity check: delta in [0s, 1s] is fine (filename
# timestamps sometimes round to :00 instead of :59), anything outside that
# is a real gap/overlap. Matches app/validators/contiguity.py in the
# ascat-zarr-nrt repo — prefer that module there for anything ledger-facing;
# this is for ad hoc disk-only spot checks.
