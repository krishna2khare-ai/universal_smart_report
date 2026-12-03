"""Report variants selected by name (FR-VIS-01, FR-VIS-02).

Every variant renders the SAME report payload through report_view.build_report_view;
none recomputes medical content. `classic` is the original renderer
(pdf_generator.generate_report_pdf), kept unchanged.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable

from app.services.report_generation.pdf_generator import generate_report_pdf

DEFAULT_VARIANT = "hybrid"
ALL_VARIANTS = "all"
# Display order; also the order `all` renders in.
VARIANT_NAMES: tuple[str, ...] = ("classic", "clinic", "health-picture", "vivid", "hybrid")


def _renderer(name: str) -> Callable[[dict[str, Any], Path], Path]:
    if name == "classic":
        return generate_report_pdf
    if name == "hybrid":
        from app.services.report_generation.variants.hybrid import render
    elif name == "clinic":
        from app.services.report_generation.variants.clinic import render
    elif name == "health-picture":
        from app.services.report_generation.variants.health_picture import render
    else:
        from app.services.report_generation.variants.vivid import render
    return render


def resolve_variants(selection: str | Iterable[str] | None) -> tuple[str, ...]:
    """Variant names for a CLI/API selection: one name, `all`, or several names.

    Raises ValueError naming the accepted values for anything unknown.
    """
    if selection is None:
        return (DEFAULT_VARIANT,)
    names = [selection] if isinstance(selection, str) else list(selection)
    resolved: list[str] = []
    for name in names:
        key = str(name or "").strip().lower()
        if key == ALL_VARIANTS:
            resolved.extend(VARIANT_NAMES)
        elif key in VARIANT_NAMES:
            resolved.append(key)
        else:
            accepted = ", ".join((*VARIANT_NAMES, ALL_VARIANTS))
            raise ValueError(f"Unknown report variant {name!r}. Choose one of: {accepted}.")
    if not resolved:
        return (DEFAULT_VARIANT,)
    return tuple(dict.fromkeys(resolved))


def variant_pdf_name(document_id: str, variant: str) -> str:
    """FR-VIS-02 output name: <doc_id>_smart_report_<variant>_draft.pdf."""
    return f"{document_id}_smart_report_{variant}_draft.pdf"


def render_variant(report_payload: dict[str, Any], output_path: str | Path, variant: str = DEFAULT_VARIANT) -> Path:
    """Render one variant of the draft Smart Report PDF from report_payload."""
    names = resolve_variants(variant)
    if len(names) != 1:
        raise ValueError("render_variant renders one variant; resolve `all` with resolve_variants first.")
    return Path(_renderer(names[0])(report_payload, Path(output_path)))
