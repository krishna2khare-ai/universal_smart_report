"""Generate the synthetic lab-report corpus (FR-SYN-01..03).

Writes 20 PDFs, one answer key per PDF (<stem>.expected.json, in the format of
the S1 hand-verified oracle) and manifest.json to
tests/fixtures/synthetic_lab_reports/. Output is byte-reproducible for a given
seed. Every identity, laboratory and value is generated; nothing is taken from
a real report.

Usage (from the project root):
    python scripts/synthetic/generate_synthetic_lab_reports.py [--out DIR] [--seed N]
PowerShell:
    $env:PYTHONPATH = "."; python scripts\\synthetic\\generate_synthetic_lab_reports.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.synthetic import render_pack, render_s1  # noqa: E402
from scripts.synthetic.catalog import (  # noqa: E402
    ANALYTES,
    PACK,
    S1,
    format_number,
    format_reference,
    generate_values,
)
from scripts.synthetic.model import (  # noqa: E402
    Department,
    Document,
    Group,
    Patient,
    Profile,
    Row,
    Signer,
)
from scripts.synthetic.oracle import EN_DASH, fold, range_comparison  # noqa: E402
from scripts.synthetic.scan import apply_scans  # noqa: E402

DEFAULT_SEED = 20261201
DEFAULT_OUT = PROJECT_ROOT / "tests" / "fixtures" / "synthetic_lab_reports"
GENERATOR = "scripts/synthetic/generate_synthetic_lab_reports.py"
GENERATOR_VERSION = "1"
QUALITATIVE_DEPARTMENTS = {"CLINICAL PATHOLOGY", "SEROLOGY"}

CBC_MAIN = ["hb", "rbc", "pcv", "mcv", "mch", "mchc", "rdw_sd", "rdw_cv"]
LEUCOCYTES = ["wbc", "anc", "alc", "amc", "aec", "abc", "neut", "lymph", "mono", "eos", "baso"]
PLATELETS = ["plt", "mpv", "pdw", "plcr", "pct"]
URINE_PHYSICAL = ["u_volume", "u_colour", "u_appearance", "u_sg", "u_ph"]
URINE_CHEMICAL = ["u_blood", "u_protein", "u_bilirubin", "u_ketones", "u_glucose", "u_bile_salts"]
URINE_MICROSCOPY = ["u_pus", "u_epithelial", "u_rbc", "u_casts", "u_bacteria"]
LIVER = ["bil_total", "bil_direct", "bil_indirect", "ast", "alt", "alp", "ggt", "protein_total", "albumin",
         "globulin", "ag_ratio"]
KIDNEY = ["urea", "bun", "creatinine", "uric_acid", "calcium"]
ELECTROLYTES = ["sodium", "potassium", "chloride"]
LIPID = ["chol_total", "tg", "hdl", "ldl", "vldl", "chol_hdl"]

CBC_PROFILE = ("CBC Haemogram Investigation", [(None, CBC_MAIN), ("Leucocytes", LEUCOCYTES),
                                                ("Platelets", PLATELETS)])
URINE_PROFILE = ("Urine Routine Analysis (CAMP)", [("Physical Examination", URINE_PHYSICAL),
                                                   ("Chemical Examination", URINE_CHEMICAL),
                                                   ("Microscopy", URINE_MICROSCOPY)])
LFT_PROFILE = ("Liver Function Test (LFT)", [(None, LIVER)])
KFT_PROFILE = ("Kidney Function Test (KFT)", [(None, KIDNEY), ("Electrolytes", ELECTROLYTES)])
LIPID_PROFILE = ("Lipid Profile", [(None, LIPID)])
SUGAR_PROFILE = ("Blood Sugar", [(None, ["glucose_f", "glucose_pp"])])

# (number, slug, layout, kind, departments, options). kind: digital | scanned | mixed.
# departments: [(title, [(profile heading, [(sub-heading or None, [analyte keys])])])]
SPECS: list[tuple] = [
    (1, "s1_cbc_urine", S1, "digital",
     [("HEMATOLOGY", [CBC_PROFILE]), ("CLINICAL PATHOLOGY", [URINE_PROFILE])],
     {"force_signature_page": True}),
    (2, "s1_cbc_esr", S1, "digital",
     [("HEMATOLOGY", [("Complete Blood Count (CBC)", CBC_PROFILE[1]),
                      ("Erythrocyte Sedimentation Rate", [(None, ["esr"])])])], {}),
    (3, "s1_urine_extended", S1, "digital",
     [("CLINICAL PATHOLOGY", [("Urine Routine Examination", [
         ("Physical Examination", URINE_PHYSICAL),
         ("Chemical Examination", URINE_CHEMICAL + ["u_urobilinogen", "u_nitrite"]),
         ("Microscopy", URINE_MICROSCOPY[:4] + ["u_crystals", "u_bacteria"])])])],
     {"force_signature_page": True}),
    (4, "s1_liver_kidney", S1, "digital", [("BIOCHEMISTRY", [LFT_PROFILE, KFT_PROFILE])], {}),
    (5, "s1_sugar_lipid", S1, "digital",
     [("BIOCHEMISTRY", [SUGAR_PROFILE, ("Glycated Haemoglobin", [(None, ["hba1c"])]), LIPID_PROFILE])], {}),
    (6, "s1_thyroid", S1, "digital",
     [("IMMUNOLOGY", [("Thyroid Profile (Total)", [(None, ["t3", "t4", "tsh"])]),
                      ("Thyroid Profile (Free)", [(None, ["ft3", "ft4"])])])], {}),
    (7, "s1_serology", S1, "digital",
     [("SEROLOGY", [("Dengue Profile", [(None, ["dengue_ns1", "dengue_igm", "dengue_igg"])]),
                    ("Infectious Disease Screen", [(None, ["hbsag", "hiv", "hcv", "vdrl"])]),
                    ("Widal Test", [(None, ["widal_o", "widal_h"])]),
                    ("Inflammatory Markers", [(None, ["crp", "ra", "aso"])])])], {}),
    (8, "s1_cbc_urine", S1, "scanned",
     [("HEMATOLOGY", [CBC_PROFILE]), ("CLINICAL PATHOLOGY", [URINE_PROFILE])], {}),
    (9, "s1_liver_lipid", S1, "scanned", [("BIOCHEMISTRY", [LFT_PROFILE, LIPID_PROFILE])], {}),
    (10, "s1_cbc_kidney", S1, "mixed",
     [("HEMATOLOGY", [CBC_PROFILE]), ("BIOCHEMISTRY", [KFT_PROFILE])], {"scanned_departments": {1}}),
    (11, "s1_health_check", S1, "digital",
     [("HEMATOLOGY", [CBC_PROFILE, ("Erythrocyte Sedimentation Rate", [(None, ["esr"])])]),
      ("BIOCHEMISTRY", [SUGAR_PROFILE, LIPID_PROFILE, LFT_PROFILE, KFT_PROFILE]),
      ("IMMUNOLOGY", [("Thyroid Profile (Total)", [(None, ["t3", "t4", "tsh"])])]),
      ("CLINICAL PATHOLOGY", [URINE_PROFILE])], {}),
    (12, "pack_biochemistry", PACK, "digital",
     [("BIOCHEMISTRY", [("BIOCHEMISTRY", [(None, ["glucose_f", "glucose_pp", "hba1c", "urea", "creatinine",
                                                  "uric_acid", "calcium"])])])], {}),
    (13, "pack_lipid", PACK, "digital", [("LIPID PROFILE", [("LIPID PROFILE", [(None, LIPID)])])], {}),
    (14, "pack_liver", PACK, "digital",
     [("LIVER FUNCTION TEST", [("LIVER FUNCTION TEST", [(None, LIVER)])])], {}),
    (15, "pack_kidney", PACK, "digital",
     [("KIDNEY FUNCTION TEST", [("KIDNEY FUNCTION TEST", [(None, KIDNEY[:4] + ELECTROLYTES)])])], {}),
    (16, "pack_thyroid", PACK, "digital",
     [("THYROID PROFILE", [("THYROID PROFILE", [(None, ["t3", "t4", "tsh", "ft3", "ft4"])])])], {}),
    (17, "pack_serology", PACK, "digital",
     [("SEROLOGY", [("SEROLOGY", [(None, ["dengue_ns1", "dengue_igm", "dengue_igg", "hbsag", "hiv", "hcv",
                                          "vdrl", "crp", "ra", "widal_o", "widal_h"])])])], {}),
    (18, "pack_urine", PACK, "scanned",
     [("URINE ROUTINE EXAMINATION", [("URINE ROUTINE EXAMINATION", [(None, [
         "u_colour", "u_appearance", "u_sg", "u_ph", "u_protein", "u_glucose", "u_ketones", "u_bilirubin",
         "u_urobilinogen", "u_blood", "u_nitrite", "u_pus", "u_epithelial", "u_rbc", "u_casts",
         "u_crystals"])])])], {}),
    (19, "pack_cbc_biochemistry", PACK, "scanned",
     [("COMPLETE BLOOD COUNT", [("COMPLETE BLOOD COUNT", [(None, [
         "hb", "rbc", "pcv", "mcv", "mch", "mchc", "rdw_cv", "wbc", "neut", "lymph", "mono", "eos", "baso",
         "plt"])])]),
      ("BIOCHEMISTRY", [("BIOCHEMISTRY", [(None, ["glucose_f", "urea", "creatinine", "chol_total", "tg"])])])],
     {}),
    (20, "pack_lipid_liver", PACK, "mixed",
     [("LIPID PROFILE", [("LIPID PROFILE", [(None, LIPID)])]),
      ("LIVER FUNCTION TEST", [("LIVER FUNCTION TEST", [(None, LIVER)])])], {"scanned_departments": {1}}),
]

SIGNERS = {
    "pathology": ("MBBS, MD (PATHOLOGY)", "Consultant Pathologist"),
    "biochemistry": ("MD (BIOCHEMISTRY)", "Consultant Biochemist"),
    "microbiology": ("MD (MICROBIOLOGY)", "Consultant Microbiologist"),
}
DEPARTMENT_SIGNER = {"HEMATOLOGY": "pathology", "CLINICAL PATHOLOGY": "pathology", "BIOCHEMISTRY": "biochemistry",
                     "IMMUNOLOGY": "biochemistry", "SEROLOGY": "microbiology"}
PACK_LABS = ("SYNTHETIC DIAGNOSTIC LABORATORY", "SYNTHETIC PATHOLOGY CENTRE", "SYNTHETIC CLINICAL LAB (TEST)")


def stem_for(number: int, slug: str, kind: str) -> str:
    return f"SYN_{number:02d}_{slug}_{kind}"


def _s1_time(moment: datetime) -> str:
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'am' if moment.hour < 12 else 'pm'}"


def _random_day(rng: random.Random) -> date:
    # June is skipped so no synthetic date can coincide with the real sample's dates.
    month = rng.choice([1, 2, 3, 4, 5, 7, 8, 9, 10, 11])
    return date(2026, month, rng.randint(1, 28))


def make_patient(number: int, layout: str, rng: random.Random) -> tuple[Patient, datetime]:
    sex = rng.choice(["Male", "Female"])
    title = "Mr" if sex == "Male" else rng.choice(["Ms", "Mrs"])
    day = _random_day(rng)
    registered = datetime(day.year, day.month, day.day, rng.randint(7, 17), rng.randint(0, 59))
    collected = registered + timedelta(minutes=rng.randint(2, 25))
    referred = f"Dr. SYNTHETIC REFERRER {rng.randint(1, 9)}" if rng.random() < 0.5 else None
    if layout == S1:
        patient = Patient(
            title=title, name=f"SYNTHETIC PATIENT {number:02d}", patient_id=f"SYN{rng.randint(1000000, 9999999)}",
            secondary_id=str(rng.randint(1000, 9999)), age=str(rng.randint(18, 82)), age_unit="Yrs", sex=sex,
            registered_date=registered.strftime("%d/%m/%Y"), registered_time=_s1_time(registered),
            collected_date=collected.strftime("%d/%m/%Y"), collected_time=_s1_time(collected),
            referred_by=referred,
            client_name=f"SYNTHETIC CLINIC {rng.choice('ABCDEFG')}" if rng.random() < 0.4 else None)
    else:
        patient = Patient(
            title="", name=f"SYNTHETIC PATIENT {number:02d}", patient_id=f"SYN-PCK-{number:03d}", secondary_id=None,
            age=str(rng.randint(18, 82)), age_unit="Years", sex=sex, registered_date=None, registered_time=None,
            collected_date=collected.strftime("%d-%b-%Y"), collected_time=None, referred_by=referred,
            client_name=None)
    return patient, collected


def _value_type(analyte, value: str) -> str:
    if not analyte.choices:
        return "numeric"
    if re.fullmatch(r"\d+-\d+", value):
        return "range"
    return "text" if analyte.value_type == "text" else "qualitative"


def make_row(key: str, raw, layout: str, sex: str, section_path: list[str]) -> Row:
    analyte = ANALYTES[key]
    reference = format_reference(analyte.reference(sex), layout, analyte.pack_group)
    if analyte.choices:
        value, index = raw
        if layout == PACK and analyte.value_type == "qualitative" and not re.fullmatch(r"\d+-\d+", value):
            value = value.title()
        value_type = _value_type(analyte, value)
        emphasis = index > 0 and analyte.graded
    else:
        group = analyte.pack_group if layout == PACK else None
        pad = analyte.pad if layout == S1 else 0
        value = format_number(raw, analyte.dec, group, pad)
        value_type = "numeric"
        emphasis = range_comparison(value, reference, value_type) in ("HIGH", "LOW")
    panels = list(analyte.panels)
    # Printed headings are acceptable panels (FR-NORM-06: source headings first). The S1 department title
    # (HEMATOLOGY, BIOCHEMISTRY) is a department, not a panel; the pack layout's only heading is its section.
    for heading in section_path[1:] if layout == S1 else section_path:
        if heading.lower() not in {panel.lower() for panel in panels}:
            panels.append(heading)
    return Row(analyte=analyte, name=analyte.name(layout), value=value, unit=analyte.unit(layout),
               reference_range=reference, value_type=value_type, emphasis=emphasis,
               section_path=section_path, panel_any_of=panels)


def build_document(spec: tuple, seed: int) -> Document:
    number, slug, layout, kind, departments_spec, options = spec
    stem = stem_for(number, slug, kind)
    rng = random.Random(f"{seed}:{stem}")
    patient, collected = make_patient(number, layout, rng)
    keys = [key for _, profiles in departments_spec for _, groups in profiles for _, group_keys in groups
            for key in group_keys]
    values = generate_values(keys, patient.sex, rng)
    certified = collected + timedelta(days=rng.randint(0, 2), hours=rng.randint(1, 6))
    signer_letter = rng.choice("ABCDEFGH")
    departments = []
    for index, (title, profiles_spec) in enumerate(departments_spec):
        profiles = []
        for heading, groups_spec in profiles_spec:
            groups = []
            for subheading, group_keys in groups_spec:
                if layout == PACK:
                    path = [title]
                else:
                    path = [title, heading] + ([subheading] if subheading else [])
                rows = [make_row(key, values[key], layout, patient.sex, path) for key in group_keys]
                groups.append(Group(subheading=subheading if layout == S1 else None, rows=rows))
            profiles.append(Profile(heading=heading, groups=groups))
        moment = certified + timedelta(minutes=index)
        qualifications, role = SIGNERS[DEPARTMENT_SIGNER.get(title, "pathology")]
        departments.append(Department(
            title=title, profiles=profiles, certified_date=moment.strftime("%d/%m/%Y"),
            certified_time=_s1_time(moment),
            signer=Signer(name=f"DR. SYNTHETIC SIGNER {signer_letter}, {qualifications}", title=role),
            qualitative_style=title in QUALITATIVE_DEPARTMENTS))
    families = sorted({ANALYTES[key].family for key in keys})
    if layout == S1:
        laboratory_name, report_date = None, departments[0].certified_date
    else:
        laboratory_name = rng.choice(PACK_LABS)
        report_date = (collected + timedelta(days=rng.randint(0, 1))).strftime("%d-%b-%Y")
    document = Document(stem=stem, layout=layout, kind=kind, families=families, patient=patient,
                        departments=departments, laboratory_name=laboratory_name, report_date=report_date,
                        force_signature_page=options.get("force_signature_page", False),
                        scanned_departments=set(options.get("scanned_departments", set())))
    return document


def render_document(document: Document, seed: int) -> bytes:
    digital = render_s1.render(document, seed) if document.layout == S1 else render_pack.render(document)
    if document.kind == "scanned":
        document.scanned_pages = list(range(1, document.page_count + 1))
    elif document.kind == "mixed":
        document.scanned_pages = [page for page, department in enumerate(document.page_departments, start=1)
                                  if department in document.scanned_departments]
    return apply_scans(digital, document.scanned_pages, seed)


def excluded_text(document: Document) -> list[str]:
    texts: list[str] = []
    if document.layout == S1:
        texts += list(render_s1.COLUMN_HEADERS)
        for department in document.departments:
            texts.append(department.title)
            for profile in department.profiles:
                texts.append(profile.heading)
                texts += [group.subheading for group in profile.groups if group.subheading]
            texts += [department.signer.name, department.signer.title]
        texts += [render_s1.END_OF_REPORT, render_s1.VERIFIED, render_s1.FOOTER_LINE]
    else:
        texts += [document.laboratory_name, render_pack.SUBTITLE, render_pack.FOOTER_LINE]
        texts += list(render_pack.COLUMN_HEADERS)
        texts += [department.title for department in document.departments]
    texts += [f"Page {page} of {document.page_count}" for page in range(1, document.page_count + 1)]
    return list(dict.fromkeys(texts))


def observation_record(row: Row) -> dict:
    record = {
        "page": row.page,
        "section": " > ".join(row.section_path),
        "test_name": fold(row.name),
        "value": row.value,
        "unit": row.unit,
        "reference_range": row.reference_range,
        "value_type": row.value_type,
        "specimen": row.analyte.specimen,
        "panel_any_of": row.panel_any_of,
        "normalized_name_any_of": list(row.analyte.normalized),
        "forbidden_loinc": list(row.analyte.forbidden),
        "range_comparison": range_comparison(row.value, row.reference_range, row.value_type),
    }
    if row.analyte.kind:
        record["kind"] = row.analyte.kind
    if EN_DASH in row.name:
        record["$note"] = "Printed with U+2013; stored folded per the COMPARISON RULE."
    return record


KEY_COMMENT = (
    "Synthetic answer key generated by " + GENERATOR + " (seeded, reproducible). Same shape as the S1 "
    "hand-verified oracle. All identities, laboratories and values are fictional. Strings are as printed, wrapped "
    "name lines joined with one space. COMPARISON RULE: fold U+2013/U+2014 to '-' and collapse whitespace on both "
    "sides before comparing. unit null = Unit column blank. normalized_name_any_of = acceptable canonical names "
    "(case-insensitive). forbidden_loinc = codes whose assignment would be a conflation (FR-NORM-04). "
    "range_comparison = expected BR-SR-04 status (numeric value against a parseable printed range, bounds "
    "inclusive, else UNCLASSIFIED). section = logical heading path; a profile heading is printed once, on the page "
    "where the profile starts."
)


def answer_key(document: Document, pdf_bytes: bytes) -> dict:
    rows = document.rows
    per_page = {str(page): 0 for page in range(1, document.page_count + 1)}
    for row in rows:
        per_page[str(row.page)] += 1
    patient = document.patient
    certified = list(dict.fromkeys(
        f"{department.certified_date} {department.certified_time}" for department in document.departments))
    if document.layout == S1:
        metadata = {
            "patient_name": patient.printed_name,
            "patient_id": patient.patient_id,
            "secondary_id_as_printed": patient.secondary_id,
            "age": patient.age,
            "age_unit": patient.age_unit,
            "sex": patient.sex,
            "registered_datetime": f"{patient.registered_date} {patient.registered_time}",
            "sample_collected_datetime": f"{patient.collected_date} {patient.collected_time}",
            "certified_datetime_any_of": certified,
            "report_date": document.report_date,
            "referred_by": patient.referred_by,
            "client_name": patient.client_name,
            "laboratory_name": None,
            "signing_pathologist": document.departments[0].signer.name,
            "$note": "No laboratory name is printed in this layout; laboratory_name must be null, never inferred.",
        }
    else:
        metadata = {
            "patient_name": patient.printed_name,
            "patient_id": patient.patient_id,
            "secondary_id_as_printed": None,
            "age": patient.age,
            "age_unit": patient.age_unit,
            "sex": patient.sex,
            "registered_datetime": None,
            "sample_collected_datetime": patient.collected_date,
            "certified_datetime_any_of": [document.report_date],
            "report_date": document.report_date,
            "referred_by": patient.referred_by,
            "client_name": None,
            "laboratory_name": document.laboratory_name,
            "signing_pathologist": None,
            "$note": "Dates are printed without times; the printed 'Reported' date is the report date.",
        }
    return {
        "$comment": KEY_COMMENT,
        "sample_key": document.stem,
        "source_file": f"{document.stem}.pdf",
        "source_sha256_prefix": hashlib.sha256(pdf_bytes).hexdigest()[:12],
        "layout": document.layout.upper(),
        "document_kind": document.kind,
        "page_count": document.page_count,
        "page_kinds": ["scanned" if page in document.scanned_pages else "digital"
                       for page in range(1, document.page_count + 1)],
        "observations_per_page": per_page,
        "observation_count": len(rows),
        "patient_metadata": metadata,
        "observations": [observation_record(row) for row in rows],
        "non_observation_text_must_be_excluded": excluded_text(document),
    }


def dump_key(key: dict) -> str:
    """JSON with one observation per line, like the S1 oracle; deterministic."""
    lines = ["{"]
    items = list(key.items())
    for position, (name, value) in enumerate(items):
        comma = "," if position < len(items) - 1 else ""
        if name == "observations":
            body = ",\n".join(f"    {json.dumps(obs, ensure_ascii=False)}" for obs in value)
            lines.append(f'  "observations": [\n{body}\n  ]{comma}')
        else:
            lines.append(f"  {json.dumps(name)}: {json.dumps(value, ensure_ascii=False)}{comma}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def generate(out_dir: Path, seed: int = DEFAULT_SEED) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    stems = set()
    for spec in SPECS:
        document = build_document(spec, seed)
        pdf_bytes = render_document(document, seed)
        key = answer_key(document, pdf_bytes)
        (out_dir / f"{document.stem}.pdf").write_bytes(pdf_bytes)
        # Bytes, not text mode: LF line endings on every platform keep the corpus reproducible.
        (out_dir / f"{document.stem}.expected.json").write_bytes(dump_key(key).encode("utf-8"))
        stems.add(document.stem)
        entries.append({
            "stem": document.stem,
            "pdf": f"{document.stem}.pdf",
            "answer_key": f"{document.stem}.expected.json",
            "layout": key["layout"],
            "document_kind": document.kind,
            "page_count": document.page_count,
            "page_kinds": key["page_kinds"],
            "departments": [department.title for department in document.departments],
            "test_families": document.families,
            "observation_count": key["observation_count"],
            "observations_per_page": key["observations_per_page"],
            "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        })
    for stale in out_dir.glob("SYN_*"):
        if stale.name.split(".")[0] not in stems:
            stale.unlink()
    manifest = {
        "$comment": "Synthetic lab-report corpus (FR-SYN-01..03). Fictional data only - not for clinical use.",
        "generator": GENERATOR,
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "document_count": len(entries),
        "documents": entries,
    }
    (out_dir / "manifest.json").write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode())
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="master seed")
    args = parser.parse_args(argv)
    manifest = generate(args.out, args.seed)
    for entry in manifest["documents"]:
        print(f"{entry['stem']:<40} {entry['layout']:<4} {entry['document_kind']:<7} pages={entry['page_count']} "
              f"observations={entry['observation_count']}")
    print(f"{manifest['document_count']} documents written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
