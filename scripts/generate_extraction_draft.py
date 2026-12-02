
import argparse
import csv
import json
from pathlib import Path

from app.services.smart_report.observation_adapter import (
    build_report_payload_from_observations,
)

from app.services.result_validation.validator import (
    validate_report_hierarchy,
)

from app.services.report_generation.pdf_generator import (
    generate_report_pdf,
)


def load_known_ucum_codes(catalogue_path: Path) -> set[str] | None:
    """Load exact UCUM unit codes from the project's imported catalogue."""
    if not catalogue_path.exists():
        print(f"WARNING: UCUM catalogue not found: {catalogue_path}")
        return None
    codes: set[str] = set()
    with catalogue_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"entry_type", "code"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("UCUM catalogue must contain 'entry_type' and 'code' columns.")
        for row in reader:
            if (row.get("entry_type") or "").strip() == "unit":
                code = (row.get("code") or "").strip()
                if code:
                    codes.add(code)
    print(f"UCUM catalogue loaded: {len(codes)} unit codes")
    return codes


def _field_value(section: dict, key: str):
    item = section.get(key) if isinstance(section, dict) else None
    if isinstance(item, dict):
        return item.get("value")
    return item


def normalise_document_metadata(raw: dict) -> dict:
    """Flatten the extractor's nested metadata for report display; retain raw JSON separately."""
    patient = raw.get("patient") or {}
    report = raw.get("report") or {}
    return {
        "patient_name": _field_value(patient, "name"),
        "age": _field_value(patient, "age_as_printed"),
        "sex": _field_value(patient, "gender"),
        "age_gender_as_printed": _field_value(patient, "age_gender_as_printed"),
        "patient_id": _field_value(patient, "patient_id"),
        "pid_no": _field_value(patient, "pid_no"),
        "registered_datetime": _field_value(report, "registered_datetime_as_printed"),
        "sample_collected_datetime": _field_value(report, "sample_collected_datetime_as_printed"),
        "referring_provider": _field_value(report, "referring_provider"),
        "client_name": _field_value(report, "client_name"),
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("document_id")

    parser.add_argument(
        "--metadata",
        default=None,
        help="Path to extracted patient metadata JSON",
    )

    args = parser.parse_args()

    document_id = args.document_id

    extraction_path = (
        Path("storage")
        / "processed"
        / document_id
        / "structured_observations.json"
    )

    if not extraction_path.exists():
        raise FileNotFoundError(extraction_path)

    with extraction_path.open("r", encoding="utf-8") as file:
        extraction = json.load(file)

    metadata_path = Path(args.metadata) if args.metadata else (
        Path("storage") / "processed" / document_id / "document_metadata.json"
    )
    raw_document_metadata = {}
    if metadata_path.exists():
        with metadata_path.open("r", encoding="utf-8") as file:
            raw_document_metadata = json.load(file)
        patient_metadata = normalise_document_metadata(raw_document_metadata)
        print(f"Document metadata loaded: {metadata_path}")
    else:
        patient_metadata = {}
        print(f"WARNING: Document metadata not found: {metadata_path}")

    payload = build_report_payload_from_observations(
        extraction,
        patient_metadata=patient_metadata,
    )
    payload["source_document"]["document_metadata"] = raw_document_metadata

    manifest_path = Path("storage") / "processed" / document_id / "page_manifest.json"
    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8") as file:
            page_manifest = json.load(file)
        payload["source_document"]["page_manifest"] = page_manifest
        # The manifest retains the uploaded filename (for example, 10059.pdf),
        # while extraction JSON may contain the UUID-based stored filename.
        payload["source_document"]["original_filename"] = (
            page_manifest.get("original_filename")
            or payload["source_document"].get("original_filename")
        )

    known_unit_codes = load_known_ucum_codes(
        Path("data/processed/unit_catalogue.csv")
    )

    validated_hierarchy = validate_report_hierarchy(
        payload["hierarchy"],
        patient_metadata=patient_metadata,
        known_unit_codes=known_unit_codes,
    )

    payload["hierarchy"] = validated_hierarchy

    payload["result_validation"] = (
        validated_hierarchy.get("result_validation", {})
    )

    payload["release_approved"] = False
    payload["report_status"] = "DRAFT_PENDING_REVIEW"

    output_dir = Path("storage/generated_reports")
    output_dir.mkdir(parents=True, exist_ok=True)

    output_path = (
        output_dir
        / f"{document_id}_draft.pdf"
    )

    generate_report_pdf(payload, output_path)

    print("\nSmart Report generated successfully.")
    print(f"Patient: {patient_metadata.get('patient_name') or 'Not found'}")
    print(f"Age: {patient_metadata.get('age') or 'Not found'}")
    print(f"Sex: {patient_metadata.get('sex') or 'Not found'}")
    print(f"PID No.: {patient_metadata.get('pid_no') or 'Not supplied'}")
    print(f"Results: {len(extraction['observations'])}")
    print(f"PDF: {output_path.resolve()}")
    print("Status: DRAFT — PENDING CLINICIAN REVIEW")


if __name__ == "__main__":
    main()
