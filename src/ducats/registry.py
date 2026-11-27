# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien
# SPDX-FileContributor: For a full list of authors, see the AUTHORS file.

from __future__ import annotations

from dataclasses import dataclass

from .extract import Extractor

PRODUCTS: dict[str, "ProductConfig"] = {}


@dataclass(frozen=True)
class ProductConfig:
    name: str
    base_dir: str
    glob: str
    extractor: Extractor


def register_product(config: ProductConfig) -> ProductConfig:
    if config.name in PRODUCTS:
        raise ValueError(f"product {config.name!r} is already registered")
    PRODUCTS[config.name] = config
    return config
