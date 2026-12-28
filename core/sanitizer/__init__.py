"""Локальное обезличивание персональных данных."""

from .pii_masker import (
    CATEGORIES,
    MaskResult,
    PiiMasker,
    mask_pii,
    restore_pii,
)

__all__ = [
    "CATEGORIES",
    "MaskResult",
    "PiiMasker",
    "mask_pii",
    "restore_pii",
]
