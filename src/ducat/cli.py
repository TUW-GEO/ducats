"""``ducat`` command-line entry point.

Four subcommands:

- ``sync``   — bring a product's catalog table up to date with disk.
- ``query``  — run arbitrary SQL against a catalog. This is the main way
  you're meant to answer temporal questions ("what covers this date",
  "which METOP-B files fall in any January") — see the README, there's no
  subcommand for each one.
- ``gaps``   — the two computed queries from ``ducat.queries`` that are
  more than a one-line WHERE clause (fixed-cadence gaps, interval
  contiguity breaks).
- ``status`` — when was each product last synced, and how many rows.

Products aren't auto-discovered — pass ``--products-module`` (repeatable)
to import the module(s) that register them via ``register_product()``.
"""

from __future__ import annotations

import argparse
import importlib
import re
from datetime import timedelta

from .catalog import open_catalog, sync_product, sync_status
from .queries import find_contiguity_gaps, find_grid_gaps
from .registry import PRODUCTS
from .report import format_contiguity_reports, format_grid_reports

_DURATION_RE = re.compile(r"^(\d+)(s|m|h|d)$")
_DURATION_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def _parse_duration(spec: str) -> timedelta:
    m = _DURATION_RE.match(spec)
    if not m:
        raise argparse.ArgumentTypeError(f"duration must look like 30s/5m/1h/2d, got {spec!r}")
    n, unit = m.groups()
    return timedelta(**{_DURATION_UNITS[unit]: int(n)})


def _import_products_modules(modules: list[str]) -> None:
    for mod in modules:
        importlib.import_module(mod)


def _add_products_module_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--products-module",
        action="append",
        default=[],
        metavar="MODULE",
        help="Dotted import path of a module that registers ProductConfig(s) via "
             "register_product(); repeatable. e.g. ducat.examples.ascat",
    )


def _add_catalog_path_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--catalog-path", help="DuckDB file to sync into / query. Omit for an in-memory catalog.")


def _cmd_sync(args: argparse.Namespace) -> None:
    _import_products_modules(args.products_module)
    products = [PRODUCTS[args.product]] if args.product else list(PRODUCTS.values())
    if not products:
        raise SystemExit("no products registered — pass --products-module")

    con = open_catalog(args.catalog_path)
    for product in products:
        count = sync_product(con, product)
        print(f"{product.name}: {count} rows")


def _cmd_query(args: argparse.Namespace) -> None:
    con = open_catalog(args.catalog_path)
    con.sql(args.sql).show(max_rows=args.max_rows)


def _cmd_status(args: argparse.Namespace) -> None:
    con = open_catalog(args.catalog_path)
    rows = sync_status(con)
    if not rows:
        print("no products have been synced against this catalog")
        return
    for product, synced_at, row_count in rows:
        print(f"{product}: {row_count} rows, last synced {synced_at}")


def _cmd_gaps(args: argparse.Namespace) -> None:
    con = open_catalog(args.catalog_path)
    group_cols = args.group_cols.split(",") if args.group_cols else []

    if args.mode == "grid":
        if args.bucket is None:
            raise SystemExit("--mode grid requires --bucket")
        reports = find_grid_gaps(con, args.table, group_cols, args.bucket)
        print(format_grid_reports(reports))
    else:
        if args.min_gap is None or args.max_gap is None:
            raise SystemExit("--mode contiguity requires --min-gap and --max-gap")
        reports = find_contiguity_gaps(con, args.table, group_cols, args.min_gap, args.max_gap)
        print(format_contiguity_reports(reports))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ducat", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sync a product's (or all registered products') catalog table with disk")
    _add_products_module_arg(p_sync)
    _add_catalog_path_arg(p_sync)
    p_sync.add_argument("--product", help="Sync only this product (default: all registered)")
    p_sync.set_defaults(func=_cmd_sync)

    p_query = sub.add_parser("query", help="Run arbitrary SQL against a catalog")
    _add_catalog_path_arg(p_query)
    p_query.add_argument("--sql", required=True, help="SQL to run, e.g. \"SELECT file FROM resample WHERE sat='B'\"")
    p_query.add_argument("--max-rows", type=int, default=100, help="Cap rows printed (default 100)")
    p_query.set_defaults(func=_cmd_query)

    p_status = sub.add_parser("status", help="Show last-synced time + row count per product")
    _add_catalog_path_arg(p_status)
    p_status.set_defaults(func=_cmd_status)

    p_gaps = sub.add_parser("gaps", help="Run one of the built-in computed queries (grid or contiguity gaps)")
    _add_catalog_path_arg(p_gaps)
    p_gaps.add_argument("--table", required=True, help="Catalog table to check (a synced product name)")
    p_gaps.add_argument("--group-cols", default="", help="Comma-separated columns to check independently, e.g. sat,res")
    p_gaps.add_argument("--mode", choices=["grid", "contiguity"], required=True)
    p_gaps.add_argument("--bucket", type=_parse_duration, help="grid mode: cadence, e.g. 1h")
    p_gaps.add_argument("--min-gap", type=_parse_duration, help="contiguity mode: minimum acceptable delta, e.g. 0s")
    p_gaps.add_argument("--max-gap", type=_parse_duration, help="contiguity mode: maximum acceptable delta, e.g. 1s")
    p_gaps.set_defaults(func=_cmd_gaps)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
