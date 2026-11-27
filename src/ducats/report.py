# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from __future__ import annotations

from .queries import ContiguityReport, GridGapReport


def _label(group: tuple) -> str:
    return " ".join(str(v) for v in group) if group else "(all)"


def format_grid_reports(reports: list[GridGapReport]) -> str:
    lines = []
    total_missing = 0
    for r in reports:
        lines.append(
            f"\n=== {_label(r.group)} === range {r.range_start} .. {r.range_end}  "
            f"({r.present}/{r.expected} buckets present, {r.missing_count} missing)"
        )
        for start, end in r.missing_ranges:
            if start == end:
                lines.append(f"  MISSING  {start}")
            else:
                n = int((end - start) / r.bucket) + 1
                lines.append(f"  MISSING  {start} .. {end}  ({n} buckets)")
        total_missing += r.missing_count
    lines.append(f"\nTotal missing buckets across all groups: {total_missing}")
    return "\n".join(lines)


def format_contiguity_reports(reports: list[ContiguityReport]) -> str:
    lines = []
    total_breaks = 0
    for r in reports:
        lines.append(f"\n=== {_label(r.group)} === {r.item_count} items, {len(r.breaks)} contiguity breaks")
        for b in r.breaks:
            lines.append(
                f"  {b.kind.upper()}  {b.end_ts} -> {b.next_start_ts}  (delta={b.delta})  "
                f"[{b.file}] -> [{b.next_file}]"
            )
        total_breaks += len(r.breaks)
    lines.append(f"\nTotal contiguity breaks across all groups: {total_breaks}")
    return "\n".join(lines)
