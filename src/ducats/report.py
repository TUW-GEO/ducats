# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from __future__ import annotations

from .queries import ContiguityReport, CoverageReport


def _label(group: tuple) -> str:
    return " ".join(str(v) for v in group) if group else "(all)"


def format_coverage_reports(reports: list[CoverageReport]) -> str:
    lines = []
    total_missing = total_partial = 0
    for r in reports:
        lines.append(
            f"\n=== {_label(r.group)} === range {r.range_start} .. {r.range_end}  "
            f"({r.covered_count}/{r.expected} buckets covered, {r.partial_count} partial, "
            f"{r.missing_count} missing)"
        )
        gaps = [("MISSING", x) for x in r.missing_ranges] + [("PARTIAL", x) for x in r.partial_ranges]
        for kind, (start, end) in sorted(gaps, key=lambda g: g[1]):
            if start == end:
                lines.append(f"  {kind}  {start}")
            else:
                n = int((end - start) / r.bucket) + 1
                lines.append(f"  {kind}  {start} .. {end}  ({n} buckets)")
        total_missing += r.missing_count
        total_partial += r.partial_count
    lines.append(f"\nTotal across all groups: {total_missing} missing, {total_partial} partial")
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
