"""Observation normalization: names, methods, specimen, panel, safe LOINC (FR-NORM-01..08).

Driven by ``loinc_mapping_config.json`` (concept dictionary). The printed test
name is never altered; everything here is derived alongside it.

Safety rules enforced in code:
- FR-NORM-04: concepts are filtered by specimen and unit dimension, so blood
  and urine RBC/WBC, urine and serum protein, plateletcrit and procalcitonin,
  and differential percentages and absolute counts never resolve to each other.
- FR-NORM-05 / BR-SR-12: a LOINC code is attached only when exactly one
  configured candidate agrees with specimen, property/unit and scale evidence,
  and it stays a PENDING_REVIEW candidate.
- BR-SR-04 / BR-SR-11: values are never coerced; normal/abnormal only for a
  plain numeric value against a numeric source range with compatible units.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.schemas.smart_report import (
    PENDING_REVIEW,
    MappingStatus,
    RangeComparison,
    Specimen,
    ValueType,
)

CONFIG_PATH = Path(__file__).resolve().parent / "loinc_mapping_config.json"

# Hyphen-like characters printed in ranges (U+2010..U+2014 and the minus sign).
DASHES = "".join(chr(code) for code in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212))
_COMPARATORS = "<>" + chr(0x2264) + chr(0x2265)
_LE, _GE = chr(0x2264), chr(0x2265)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _load_config(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8-sig") as handle:
        config = json.load(handle)
    folds = [tuple(pair) for pair in config.get("spelling_folds", [])]
    config["_folds"] = folds
    for concept in config.get("concepts", []):
        names = [concept["canonical_name"], *concept.get("aliases", [])]
        concept["_keys"] = {fold_key(n, folds) for n in names if n}
        concept["_compact"] = {k.replace(" ", "") for k in concept["_keys"]}
    config["_panel_patterns"] = {
        panel: [fold_key(p, folds) for p in spec.get("heading_patterns", [])]
        for panel, spec in config.get("panels", {}).items()
    }
    config["_specimen_patterns"] = {
        specimen: [fold_key(p, folds) for p in patterns]
        for specimen, patterns in config.get("specimen_heading_patterns", {}).items()
    }
    config["_name_qualifiers"] = {
        specimen: [fold_key(p, folds) for p in patterns]
        for specimen, patterns in config.get("name_specimen_qualifiers", {}).items()
    }
    config["_departments"] = {fold_key(d, folds).replace(" ", "") for d in config.get("department_headings", [])}
    return config


def load_config(path: Path | None = None) -> dict[str, Any]:
    return _load_config(str(path or CONFIG_PATH))


def fold_key(text: str, folds: list[tuple[str, str]] | None = None) -> str:
    """Lowercase, alphanumerics only, British -> US spelling folds."""
    key = re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()
    for old, new in folds if folds is not None else load_config()["_folds"]:
        key = key.replace(old, new)
    return " ".join(key.split())


def _has_phrase(key: str, phrase: str) -> bool:
    """Word-prefix match; long phrases also match space-insensitively, because
    OCR drops spaces in headings ("LIVERFUNCTIONTEST")."""
    if not phrase:
        return False
    if re.search(r"(?<![a-z0-9])" + re.escape(phrase), key):
        return True
    compact = phrase.replace(" ", "")
    return len(compact) >= 8 and compact in key.replace(" ", "")


# ---------------------------------------------------------------------------
# Name and method
# ---------------------------------------------------------------------------

_METHOD_WORDS = re.compile(
    r"method|calculat|derived|impedance|photometr|measurement|strip|microscop|\btest\b|manual|"
    r"automat|analy[sz]er|spectrophotometr|colorimetr|enzymatic|immuno|elisa|\bclia\b|\beclia\b|"
    r"turbidimetr|nephelometr|electrode|\bise\b|hplc|kinetic|oxidase|peroxidase|biuret|jaffe|"
    r"\bgpo\b|\bchod\b|\bpod\b|uricase|\bdye\b|\bbcg\b|\bbcp\b|diazo|\bifcc\b|cytometr|hexokinase|"
    r"cell counter|flow|westergren|wintrobe|histogram|indicator|chromatograph|latex|agglutination|"
    r"card|rapid|benzidine|nitroprusside|sulphosalicylic|sulfosalicylic|fouchet|rothera|benedict|"
    r"bromthymol|tetrabromophenol|tetramethylbenzidine|dichloroaniline",
    re.I,
)


def split_method(printed_name: str) -> tuple[str, str | None]:
    """Split trailing parenthetical method text from a printed test name (FR-NORM-02).

    "RBC COUNT (Electric Impedance method)" -> ("RBC COUNT", "Electric Impedance method").
    Parentheticals that are not methods ("(Hb)", "(Packed Cell Volume)") stay in the name.
    """
    name = " ".join(str(printed_name or "").split())
    methods: list[str] = []
    while True:
        match = re.search(r"\(([^()]*)\)\s*$", name)
        if not match or not _METHOD_WORDS.search(match.group(1)):
            break
        methods.insert(0, match.group(1).strip())
        name = name[:match.start()].rstrip()
    if not name:
        return " ".join(str(printed_name or "").split()), None
    return name, "; ".join(m for m in methods if m) or None


_METHOD_SPECIMEN = re.compile(
    r"^\s*(edta\s+whole\s+blood|edta\s+blood|whole\s+blood|fluoride\s+plasma|serum|plasma|urine|blood|stool|csf)\b",
    re.I,
)
_METHOD_SPECIMEN_MAP = {
    "serum": "SERUM", "plasma": "PLASMA", "fluoride plasma": "PLASMA", "urine": "URINE",
    "blood": "BLOOD", "whole blood": "BLOOD", "edta blood": "BLOOD", "edta whole blood": "BLOOD",
    "stool": "STOOL", "csf": "OTHER",
}


def specimen_from_method(method: str | None) -> Specimen | None:
    """'Serum, Urease-GLDH method' -> SERUM: the S1-style column header prints
    'Test Name - specimen & method', so the parenthetical may open with the specimen."""
    match = _METHOD_SPECIMEN.match(method or "")
    if not match:
        return None
    return Specimen(_METHOD_SPECIMEN_MAP[" ".join(match.group(1).casefold().split())])


def _name_keys(base_name: str, folds) -> list[list[str]]:
    """Candidate lookup keys in priority tiers: full name, name without
    parentheticals, then the parts of top-level '/' or ',' alternatives and
    the parenthetical contents."""
    full = fold_key(base_name, folds)
    without_parens = fold_key(re.sub(r"\([^()]*\)", " ", base_name), folds)
    parts: list[str] = []
    for piece in re.split(r"[/,]", re.sub(r"\([^()]*\)", " ", base_name)):
        key = fold_key(piece, folds)
        if key:
            parts.append(key)
    for inner in re.findall(r"\(([^()]*)\)", base_name):
        key = fold_key(inner, folds)
        if key:
            parts.append(key)
    stripped = []
    for key in (full, without_parens):
        reduced = " ".join(w for w in key.split() if w not in _QUALIFIER_WORDS)
        if reduced and reduced != key:
            stripped.append(reduced)
    tiers = [[full], [without_parens], parts, stripped]
    return [[k for k in tier if k] for tier in tiers]


# Words dropped for a last lookup attempt ("Post Prandial Plasma Glucose",
# "Calcium Total"); never used when a fuller key already matched.
_QUALIFIER_WORDS = {"serum", "plasma", "blood", "urine", "total", "s"}


# ---------------------------------------------------------------------------
# Values, units, ranges
# ---------------------------------------------------------------------------

_NUMERIC = re.compile(rf"^(?:[{_COMPARATORS}]=?\s*)?[-+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)$")
_RANGE_VALUE = re.compile(rf"^\d+(?:\.\d+)?\s*[-{DASHES}]\s*\d+(?:\.\d+)?(?:\s*/\s*[a-z]+)?$", re.I)
_QUALITATIVE_WORDS = {
    "absent", "present", "nil", "negative", "positive", "trace", "normal", "abnormal", "reactive",
    "non", "nonreactive", "detected", "not", "clear", "turbid", "hazy", "slightly", "cloudy", "pale",
    "yellow", "straw", "dark", "light", "amber", "red", "brown", "colourless", "colorless", "acidic",
    "alkaline", "neutral", "few", "occasional", "plenty", "many", "numerous", "moderate", "scanty",
    "seen", "small", "large", "weakly", "strongly", "borderline", "equivocal", "indeterminate", "faint",
    "orange", "green", "white", "milky", "very", "deep", "bright", "reddish", "smoky", "opaque",
    "transparent", "and", "or", "no", "growth", "sterile", "a", "b", "ab", "o", "rh", "group",
}


def classify_value(value: str) -> ValueType:
    text = " ".join(str(value or "").split())
    if not text:
        return ValueType.TEXT
    if _NUMERIC.match(text):
        return ValueType.NUMERIC
    if _RANGE_VALUE.match(text):
        return ValueType.RANGE
    if re.fullmatch(r"\+{1,4}|[1-4]\s*\+|\(?\+\)?", text):
        return ValueType.QUALITATIVE
    if not re.search(r"\d", text):
        words = re.findall(r"[a-z]+", text.casefold())
        if words and all(w in _QUALITATIVE_WORDS for w in words):
            return ValueType.QUALITATIVE
    return ValueType.TEXT


_COUNT_VOLUME = r"(?:cu\.?mm|cumm|cmm|mm3|mm\^3|ul|mcl)"
_MICRO_SIGNS = (chr(0x00B5), chr(0x03BC))
_SUPERSCRIPT_EXPONENTS = chr(0x00B3) + chr(0x2076)


def unit_dimension(unit: str | None) -> str | None:
    """Physical dimension of a printed unit; "NONE" for a blank / dash unit,
    None for a unit that is not recognised (never guessed: "cells/cu.m" is
    cubic metres as printed, so it stays unrecognised)."""
    if unit is None:
        return "NONE"
    u = str(unit).strip().casefold().replace(" ", "")
    for sign in _MICRO_SIGNS:
        u = u.replace(sign, "u")
    if u in {"", "-", "--", "na", "n/a"}:
        return "NONE"
    if u == "%":
        return "PERCENT"
    if u in {"fl", "cu.micron", "cumicron", "um3"}:
        return "VOLUME_FL"
    if u in {"pg", "picogram", "picograms"}:
        return "MASS_PG"
    if re.fullmatch(r"(?:cells)?/(?:hpf|lpf)", u):
        return "PER_HPF"
    if re.fullmatch(r"(?:g|gm|gms|mg|ug|mcg|ng|pg)(?:/(?:dl|l|ml)|%)", u):
        return "MASS_CONC"
    if re.fullmatch(r"(?:mmol|umol|nmol|pmol|mol|meq)/l", u):
        return "MOLAR_CONC"
    if re.fullmatch(r"(?:m|u|i|mi|ui|mu)?(?:iu|u)/(?:l|ml|dl)", u):
        return "UNITS_PER_VOLUME"
    if re.fullmatch(rf"(?:cells)?/{_COUNT_VOLUME}", u):
        return "COUNT_PER_VOLUME"
    if re.fullmatch(rf"x?10(?:\^|\*)?(?:3|6|9|12)/(?:{_COUNT_VOLUME}|l)", u):
        return "COUNT_PER_VOLUME"
    if re.fullmatch(rf"x?10[{_SUPERSCRIPT_EXPONENTS}]/(?:{_COUNT_VOLUME}|l)", u):
        return "COUNT_PER_VOLUME"
    if re.fullmatch(
        rf"(?:thou|thousand|thousands|k|lakh|lakhs|lac|lacs|mill|million|millions|mil)(?:cells)?/{_COUNT_VOLUME}", u
    ):
        return "COUNT_PER_VOLUME"
    if re.fullmatch(r"mm/(?:hr|h|hour|1sthr|1sthour|1hr)", u):
        return "RATE_MM_HR"
    if u == "ratio":
        return "RATIO"
    return None


def range_unit_suffix(reference_range: str | None) -> str | None:
    match = re.search(r"[\d.]\s*(/\s*[a-z]+)\s*$", str(reference_range or ""), re.I)
    return match.group(1).replace(" ", "") if match else None


def _to_number(text: str) -> float | None:
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def compare_to_range(
    value: str, value_type: ValueType | str, unit: str | None, reference_range: str | None
) -> RangeComparison:
    """BR-SR-04: classify only a plain numeric value against a numeric source range."""
    if ValueType(value_type) is not ValueType.NUMERIC or not reference_range:
        return RangeComparison.UNCLASSIFIED
    text = " ".join(str(value).split())
    if text[:1] in _COMPARATORS:
        return RangeComparison.UNCLASSIFIED
    number = _to_number(text)
    if number is None:
        return RangeComparison.UNCLASSIFIED
    ref = " ".join(str(reference_range).split())
    for dash in DASHES:
        ref = ref.replace(dash, "-")
    suffix = range_unit_suffix(ref)
    if suffix:
        if unit and unit.replace(" ", "").casefold() != suffix.casefold():
            return RangeComparison.UNCLASSIFIED
        ref = re.sub(r"\s*/\s*[a-z]+\s*$", "", ref, flags=re.I)
    elif unit and ref.casefold().endswith(unit.casefold()):
        ref = ref[: -len(unit)].strip()
    num = r"(\d[\d,]*(?:\.\d+)?)"
    match = re.fullmatch(rf"{num}\s*-\s*{num}", ref)
    if match:
        low, high = _to_number(match.group(1)), _to_number(match.group(2))
        if low is None or high is None or low > high:
            return RangeComparison.UNCLASSIFIED
        if number < low:
            return RangeComparison.LOW
        if number > high:
            return RangeComparison.HIGH
        return RangeComparison.NORMAL
    match = re.fullmatch(rf"(<=|<|{_LE}|up\s*to|upto|less\s*than)\s*{num}", ref, re.I)
    if match:
        limit = _to_number(match.group(2))
        strict = match.group(1) == "<" or match.group(1).casefold().startswith("less")
        if limit is None:
            return RangeComparison.UNCLASSIFIED
        within = number < limit if strict else number <= limit
        return RangeComparison.NORMAL if within else RangeComparison.HIGH
    match = re.fullmatch(rf"(>=|>|{_GE}|more\s*than|greater\s*than)\s*{num}", ref, re.I)
    if match:
        limit = _to_number(match.group(2))
        inclusive = match.group(1) in {">=", _GE}
        if limit is None:
            return RangeComparison.UNCLASSIFIED
        within = number >= limit if inclusive else number > limit
        return RangeComparison.NORMAL if within else RangeComparison.LOW
    return RangeComparison.UNCLASSIFIED


# ---------------------------------------------------------------------------
# Specimen and panel
# ---------------------------------------------------------------------------

_SPECIMEN_SYSTEMS = {
    "Bld": {Specimen.BLOOD},
    "RBC": {Specimen.BLOOD},
    "Ser/Plas": {Specimen.SERUM, Specimen.PLASMA},
    "Ser": {Specimen.SERUM},
    "Plas": {Specimen.PLASMA},
    "Urine": {Specimen.URINE},
    "Urine sed": {Specimen.URINE},
}


def _specimen_compatible(observed: Specimen, allowed: list[str]) -> bool:
    allowed_set = {Specimen(a) for a in allowed}
    if observed in allowed_set:
        return True
    serum_group = {Specimen.SERUM, Specimen.PLASMA}
    return observed in serum_group and bool(allowed_set & serum_group)


def specimen_from_name(base_name: str, config: dict[str, Any]) -> tuple[Specimen | None, bool]:
    """Specimen word printed in the name. Urine/serum/plasma/stool anywhere in the
    name are strong evidence ("Fasting Plasma Glucose"); "Blood" is only a weak
    hint because it is colloquial in Indian report names ("Blood Urea")."""
    found = _specimen_words_in_name(base_name, config)
    strong = found - {Specimen.BLOOD}
    if len(strong) == 1:
        return next(iter(strong)), True
    if found == {Specimen.BLOOD}:
        return Specimen.BLOOD, False
    return None, False


def _specimen_words_in_name(base_name: str, config: dict[str, Any]) -> set[Specimen]:
    key = fold_key(base_name, config["_folds"])
    found = set()
    for specimen, qualifiers in config["_name_qualifiers"].items():
        for qualifier in qualifiers:
            if key != qualifier and re.search(rf"(?<![a-z0-9]){re.escape(qualifier)}(?![a-z0-9])", key):
                found.add(Specimen(specimen))
    return found


def is_department(heading: str, config: dict[str, Any]) -> bool:
    return fold_key(heading, config["_folds"]).replace(" ", "") in config["_departments"]


def specimen_from_sections(section_path: list[str], config: dict[str, Any]) -> tuple[Specimen | None, bool]:
    """Specimen implied by the deepest matching heading; a department-level
    heading (HEMATOLOGY, BIOCHEMISTRY) is only a weak hint."""
    for heading in reversed(section_path or []):
        key = fold_key(heading, config["_folds"])
        for specimen, patterns in config["_specimen_patterns"].items():
            if any(_has_phrase(key, p) for p in patterns):
                return Specimen(specimen), not is_department(heading, config)
    return None, False


def infer_specimen(
    base_name: str, method: str | None, section_path: list[str], config: dict[str, Any]
) -> tuple[Specimen | None, bool]:
    """(specimen, strong). Order: specimen printed with the method, specimen word in
    the name, panel-level heading, then the weak hints."""
    from_method = specimen_from_method(method)
    if from_method:
        return from_method, True
    name_specimen, name_strong = specimen_from_name(base_name, config)
    section_specimen, section_strong = specimen_from_sections(section_path, config)
    if name_specimen and name_strong:
        return name_specimen, True
    if section_specimen and section_strong:
        return section_specimen, True
    return (name_specimen or section_specimen), False


def panel_from_sections(section_path: list[str], config: dict[str, Any]) -> str | None:
    for heading in reversed(section_path or []):
        key = fold_key(heading, config["_folds"])
        for panel, patterns in config["_panel_patterns"].items():
            if any(_has_phrase(key, p) for p in patterns):
                return panel
    return None


def resolve_panel(section_path: list[str], concept: dict[str, Any] | None, config: dict[str, Any]) -> str:
    """Source headings first, catalogue membership second (FR-NORM-06): a heading that
    names a known panel; else the report's own (non-department) heading as printed;
    else the concept's catalogue panel; else the department."""
    source_panel = panel_from_sections(section_path, config)
    concept_panel = concept.get("panel") if concept else None
    if source_panel:
        if concept_panel:
            parent = config.get("panels", {}).get(concept_panel, {}).get("parent")
            if concept_panel == source_panel or parent == source_panel:
                return concept_panel
        return source_panel
    for heading in reversed(section_path or []):
        if heading and heading.strip() and not is_department(heading, config):
            return heading.strip()
    if concept_panel:
        return concept_panel
    for heading in reversed(section_path or []):
        if heading and heading.strip():
            return heading.strip().title()
    return "Other Tests"


# ---------------------------------------------------------------------------
# Concept and LOINC resolution
# ---------------------------------------------------------------------------

def resolve_concept(
    base_name: str,
    specimen: Specimen | None,
    unit_dim: str | None,
    config: dict[str, Any],
    *,
    specimen_is_strong: bool = True,
) -> tuple[dict[str, Any] | None, MappingStatus, str]:
    folds = config["_folds"]
    candidates: list[dict[str, Any]] = []
    tiers = _name_keys(base_name, folds)
    # Last resort for OCR text that lost its spaces ("BILEPIGMENTS").
    tiers.append(sorted({k.replace(" ", "") for tier in tiers for k in tier}))
    for index, tier in enumerate(tiers):
        tier_keys = set(tier)
        field = "_compact" if index == len(tiers) - 1 else "_keys"
        candidates = [c for c in config["concepts"] if c[field] & tier_keys]
        if candidates:
            break
    if not candidates:
        return None, MappingStatus.UNMATCHED, "No configured concept name or alias matched the printed name."

    if specimen is not None:
        by_specimen = [c for c in candidates if _specimen_compatible(specimen, c.get("specimens", []))]
        if not by_specimen and not specimen_is_strong:
            by_specimen = candidates  # a department-level hint never vetoes the name
        if not by_specimen:
            names = ", ".join(sorted(c["canonical_name"] for c in candidates))
            return None, MappingStatus.AMBIGUOUS, (
                f"Name matched {names}, but none is defined for specimen {specimen.value}."
            )
        candidates = by_specimen

    if unit_dim not in (None, "NONE"):
        by_unit = [c for c in candidates if not c.get("unit_dimensions") or unit_dim in c["unit_dimensions"]]
        if by_unit:
            candidates = by_unit
    if len(candidates) > 1:
        explicit = [c for c in candidates if unit_dim in c.get("unit_dimensions", [])]
        if len(explicit) == 1:
            candidates = explicit

    if len(candidates) == 1:
        return candidates[0], MappingStatus.MATCHED, f"Concept '{candidates[0]['canonical_name']}' matched."
    names = ", ".join(sorted(c["canonical_name"] for c in candidates))
    return None, MappingStatus.AMBIGUOUS, f"Several concepts fit and context cannot separate them: {names}."


_PROPERTY_UNITS = {
    "MCnc": {"MASS_CONC"},
    "NCnc": {"COUNT_PER_VOLUME"},
    "SCnc": {"MOLAR_CONC"},
    "ACnc": {"UNITS_PER_VOLUME"},
    "CCnc": {"UNITS_PER_VOLUME"},
    "NFr": {"PERCENT"},
    "VFr": {"PERCENT"},
    "MFr": {"PERCENT"},
    "EntMeanVol": {"VOLUME_FL"},
    "EntVol": {"VOLUME_FL"},
    "EntMass": {"MASS_PG"},
    "EntMCnc": {"MASS_CONC", "PERCENT"},
    "DistWidth": {"PERCENT"},
    "Naric": {"PER_HPF"},
    "Sedimentation Rate": {"RATE_MM_HR"},
    "MRto": {"NONE", "RATIO"},
}
_UNITLESS_PROPERTIES = {"PrThr", "Color", "Aper", "SpGrav", "LsCnc"}
_SCALE_VALUE_TYPES = {
    "Qn": {ValueType.NUMERIC},
    "SemiQn": {ValueType.NUMERIC},
    "Ord": {ValueType.QUALITATIVE},
    "Nom": {ValueType.QUALITATIVE, ValueType.TEXT},
}


def _candidate_failures(
    candidate: dict[str, Any],
    specimen: Specimen | None,
    unit_dim: str | None,
    value_type: ValueType,
    method: str | None,
) -> list[str]:
    failures = []
    systems = _SPECIMEN_SYSTEMS.get(candidate["system"], set())
    if specimen is None:
        failures.append("specimen not established")
    elif specimen not in systems:
        failures.append(f"specimen {specimen.value} vs LOINC system {candidate['system']}")
    prop = candidate["property"]
    if prop in _UNITLESS_PROPERTIES:
        if unit_dim != "NONE":
            failures.append(f"property {prop} expects no unit")
    else:
        allowed = _PROPERTY_UNITS.get(prop, set())
        if unit_dim is None:
            failures.append("unit not recognised")
        elif unit_dim not in allowed:
            failures.append(f"unit dimension {unit_dim} vs property {prop}")
    allowed_types = set(_SCALE_VALUE_TYPES.get(candidate["scale"], set()))
    if prop == "Naric":
        allowed_types.add(ValueType.RANGE)
    if value_type not in allowed_types:
        failures.append(f"value type {value_type.value} vs scale {candidate['scale']}")
    keywords = candidate.get("method_any_of")
    if keywords and method and not any(k in method.casefold() for k in keywords):
        failures.append("printed method does not match")
    return failures


def select_loinc(
    concept: dict[str, Any],
    specimen: Specimen | None,
    unit_dim: str | None,
    value_type: ValueType,
    method: str | None,
    conflicting_specimen_words: bool,
) -> tuple[str | None, list[str], str]:
    candidates = concept.get("loinc_candidates", [])
    if not candidates:
        return None, [], "no LOINC candidate configured"
    if conflicting_specimen_words:
        return None, [], "LOINC withheld: the printed name mentions a different specimen"
    passing, rejected = [], []
    for candidate in candidates:
        failures = _candidate_failures(candidate, specimen, unit_dim, value_type, method)
        if failures:
            rejected.append(f"{candidate['code']} ({'; '.join(failures)})")
        else:
            passing.append(candidate)
    if len(passing) > 1 and method:
        specific = [
            c for c in passing
            if c.get("method_any_of") and any(k in method.casefold() for k in c["method_any_of"])
        ]
        if len(specific) == 1:
            passing = specific
    codes = [c["code"] for c in passing]
    if len(passing) == 1:
        return codes[0], codes, f"LOINC candidate {codes[0]} agrees with specimen, unit and scale"
    if passing:
        return None, codes, "LOINC withheld: several candidates remain (" + ", ".join(codes) + ")"
    return None, [], "LOINC withheld: " + "; ".join(rejected)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def normalize_observation(
    printed_name: str,
    result: str,
    unit: str | None,
    reference_range: str | None,
    section_path: list[str],
    *,
    method_column: str | None = None,
    specimen_hint: Specimen | str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive the amendment C fields for one extracted row.

    ``specimen_hint`` is an explicitly supplied specimen (caller context); it
    outranks the printed name qualifier and the section headings."""
    config = config or load_config()
    base_name, method = split_method(printed_name)
    if method_column:
        method = f"{method}; {method_column}" if method else method_column
    value_type = classify_value(result)

    unit_dim = unit_dimension(unit)
    if unit_dim == "NONE":
        suffix = range_unit_suffix(reference_range)
        if suffix:
            unit_dim = unit_dimension(suffix) or "NONE"

    if specimen_hint:
        specimen, strong = Specimen(specimen_hint), True
    else:
        specimen, strong = infer_specimen(base_name, method, section_path, config)
    concept, status, reason = resolve_concept(
        base_name, specimen, unit_dim, config, specimen_is_strong=strong
    )
    if concept is not None:
        allowed = concept.get("specimens", [])
        if specimen is not None and not _specimen_compatible(specimen, allowed):
            specimen = None  # a weak hint the concept contradicts is dropped
        if specimen is None and len(allowed) == 1:
            specimen = Specimen(allowed[0])

    loinc_code, candidate_codes = None, []
    if concept is not None:
        printed = _specimen_words_in_name(base_name, config) - {Specimen.BLOOD}
        serum_group = {Specimen.SERUM, Specimen.PLASMA}
        conflicting = bool(specimen and printed and not (
            printed <= {specimen} or (specimen in serum_group and printed <= serum_group)
        ))
        loinc_code, candidate_codes, loinc_reason = select_loinc(
            concept, specimen, unit_dim, value_type, method, conflicting
        )
        reason = f"{reason} {loinc_reason[0].upper()}{loinc_reason[1:]}."

    normalized_name = concept["canonical_name"] if concept else None
    aliases: list[str] = []
    if concept:
        aliases = [a for a in concept.get("aliases", []) if a.casefold() != normalized_name.casefold()]
    if base_name and (not normalized_name or base_name.casefold() != normalized_name.casefold()):
        aliases.insert(0, base_name)

    measurement_type = concept.get("measurement_type") if concept else None
    if measurement_type is None:
        if value_type is ValueType.QUALITATIVE:
            measurement_type = "QUALITATIVE"
        elif unit_dim == "PERCENT":
            measurement_type = "PERCENT"

    return {
        "normalized_test_name": normalized_name,
        "method": method,
        "value_type": value_type.value,
        "specimen": specimen.value if specimen else None,
        "measurement_type": measurement_type,
        "panel": resolve_panel(section_path, concept, config),
        "aliases": list(dict.fromkeys(aliases)),
        "mapping_status": status.value,
        "mapping_reason": reason,
        "loinc_code": loinc_code,
        "candidate_loinc_codes": candidate_codes,
        "review_status": PENDING_REVIEW,
        "range_comparison": compare_to_range(result, value_type, unit, reference_range).value,
    }
