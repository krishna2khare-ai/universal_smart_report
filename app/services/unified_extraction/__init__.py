"""Read-only adapters for normalising existing document extraction outputs."""

from .adapter import build_unified_extraction, save_unified_extraction

__all__ = ["build_unified_extraction", "save_unified_extraction"]
