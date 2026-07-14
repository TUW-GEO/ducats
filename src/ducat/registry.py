"""The plugin system: ``ProductConfig`` + a name -> config registry.

A "product" describes one kind of file archive: where it lives, and how to
pull group columns and a start/end timestamp out of each file (an
``Extractor``, see ``ducat.extract``). That's it — a product's job is to
say how it gets *synced* into the catalog (``ducat.catalog``). What you
go on to *ask* of a synced product (missing hours, what covers March 3rd,
which METOP-B files fall in any January) is plain SQL against its table, or
one of the reusable computed queries in ``ducat.queries`` — not part of
the product's definition.

To add a product, define a ``ProductConfig`` and register it — typically at
import time in your own module::

    from ducat.extract import RegexExtractor
    from ducat.registry import ProductConfig, register_product

    register_product(ProductConfig(
        name="my_hourly_files",
        base_dir="/data/my_product",
        glob="**/*.nc",
        extractor=RegexExtractor(
            pattern=r"my_product_(\\d{14})_(\\d{14})\\.nc$",
            group_cols={},
            start_group=1,
            end_group=2,
        ),
        group_cols=[],
    ))

Then either import that module before syncing/querying yourself, or point
the CLI at it: ``ducat sync --products-module mypackage.products
--product my_hourly_files``. The CLI only knows about products that have
actually been imported — nothing is auto-discovered, so there's no
ambiguity about what's registered in a given run.

See ``ducat.examples.ascat`` for two complete, real-world products.
"""

from __future__ import annotations

from dataclasses import dataclass

from .extract import Extractor

PRODUCTS: dict[str, "ProductConfig"] = {}


@dataclass(frozen=True)
class ProductConfig:
    """One product's definition: where its files are and how to read them.

    ``group_cols`` are extracted column names worth keeping as their own
    typed columns in the synced table (e.g. satellite, resolution) — pick
    the ones you'll actually filter/group on. Use ``[]`` if there's no
    natural grouping.
    """

    name: str
    base_dir: str
    glob: str
    extractor: Extractor
    group_cols: list[str]


def register_product(config: ProductConfig) -> ProductConfig:
    """Register ``config`` under ``config.name``. Returns it unchanged, so
    the common pattern is ``FOO = register_product(ProductConfig(...))``.
    """
    if config.name in PRODUCTS:
        raise ValueError(f"product {config.name!r} is already registered")
    PRODUCTS[config.name] = config
    return config
