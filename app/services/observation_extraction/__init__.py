"""Observation extraction package. Exports are resolved lazily so that light
modules (``table_layout``, ``normalizer``) import without pulling in the parser."""

__all__ = ["find_mapping", "extract_observations", "extract_document"]


def __getattr__(name):
    if name == "find_mapping":
        from app.services.observation_extraction.matcher import find_mapping
        return find_mapping
    if name in {"extract_observations", "extract_document"}:
        from app.services.observation_extraction import parser
        return getattr(parser, name)
    raise AttributeError(name)
