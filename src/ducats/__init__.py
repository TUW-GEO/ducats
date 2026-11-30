# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from .catalog import open_catalog, sync_product, sync_products, sync_status
from .extract import Extractor, PythonExtractor, RegexExtractor
from .queries import (
    ContiguityBreak,
    ContiguityReport,
    CoverageReport,
    find_contiguity_gaps,
    find_coverage_gaps,
)
from .registry import PRODUCTS, ProductConfig, register_product
from .report import format_contiguity_reports, format_coverage_reports

__all__ = [
    "open_catalog",
    "sync_product",
    "sync_products",
    "sync_status",
    "Extractor",
    "PythonExtractor",
    "RegexExtractor",
    "ContiguityBreak",
    "ContiguityReport",
    "CoverageReport",
    "find_contiguity_gaps",
    "find_coverage_gaps",
    "PRODUCTS",
    "ProductConfig",
    "register_product",
    "format_contiguity_reports",
    "format_coverage_reports",
]
