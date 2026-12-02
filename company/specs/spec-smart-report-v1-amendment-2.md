# SPEC AMENDMENT 2: visual variants, simpler explanations, second real sample

_Author: CEO. Date: 2026-12-01. Status: SPEC-READY. Read after the spec and amendment 1; where they conflict, THIS file wins._

## A. Owner request (owner's words)
"Mr_GANESH_SHR.pdf this is a sample report can you make sure that NirogGyan-Smart-Report.pdf it is follows it pattern
but extremely visual be creative and show me different variants and the explanation should be better and simple so its
easily understandable"

Design references (real documents in the project root, gitignored, view-only - never copy their brand names, logos,
artwork, icons or text; learn the PATTERNS):
- `NirogGyan-Smart-Report.pdf` (16 pages): per-profile header card (title, icon, 2-3 line plain intro); per-test card with
  name, value, unit, status chip (LOW / NORMAL / HIGH) and a segmented horizontal range bar (low | normal | high segments,
  numeric boundaries printed in the segments, a "You: value" marker under the bar); "Abnormal results may indicate" box with
  an icon; a compact "Normal parameters" table per profile listing in-range tests; section tabs.
- `Mr_GANESH_SHR.pdf` pages 1-21 (a smart report): cover page; "what to expect" / how-to-read page; health summary with
  plain highlights; "Your Health Picture" hub-and-spoke diagram (one node per profile, coloured by status); "Important
  parameters at a glance" tile grid grouped by profile (tile = name, value, range, coloured by status); "Important
  parameters explained" (abnormal first: what it is, result vs range, cause/effect, what you can discuss); clinical-data
  table at the end with a colour legend (normal / borderline / abnormal).
- `Mr_GANESH_SHR.pdf` pages 22-31 are the ORIGINAL Rashi Diagnostic lab report (10 pages, real patient) = new real input S3.
  Its text layer is corrupted (glyphs shifted by a constant code-point offset: "Scan to view report" reads "6FDQWRYLHZUHSRUW").

## B. Requirements
- FR-VIS-01: The report renderer offers variants selected by name: `classic` (today's design, kept), `clinic`
  (NirogGyan-like pattern), `health-picture` (Ganesh smart-report pattern), `vivid` (new, creative: dashboard cover with a
  status donut / counts, per-panel traffic-light strip, large linear range gauges with a "You" marker, icon-led explanation
  cards). All variants render from the SAME payload/report view; none recomputes medical content.
- FR-VIS-02: CLI `scripts/generate_smart_report.py --variant {classic,clinic,health-picture,vivid,all}` (default `classic`
  until the owner picks); API form field `variant` on generate-from-file (one variant per request). Output file per variant:
  `<doc_id>_smart_report_<variant>_draft.pdf`; the JSON payload is written once.
- FR-VIS-03: Extremely visual but honest: icons and illustrations are drawn in code (reportlab shapes) or come from
  `app/assets/` (no third-party artwork). Range bars/gauges ONLY when the value is numeric and the source range parses
  (BR-SR-04); otherwise a neutral "not classified" chip. No risk scores, no invented gauges, no diet or medicine advice that
  is not in the grounded explanation text. Every page keeps the banner (BR-SR-01). Patient fields only as printed.
- FR-EXP-01: Explanations become simpler and structured. Each explanation record gains `one_liner` (max ~20 words) and
  `sections` = {"what_it_is", "your_result", "why_it_matters", "may_indicate" (list of short items), "talk_to_doctor"}.
  Plain English for a non-medical reader: short sentences (max ~15 words), everyday words, define any unavoidable term in
  brackets, no frightening language, possibilities not certainties. Every statement grounded in the supplied chunks with
  [n] citations; anything unsupported is left empty, never invented (BR-SR-07). The legacy `explanation` text stays (joined
  sections) for compatibility. Safety rules and grounding checks keep running on the sections.
- FR-EXP-02: Panel intros: payload gains `panel_intros` = {panel name: {"text": short plain intro, "sources": [...]}} built
  from panel-level knowledge (e.g. the CBC / urinalysis / lipid pages) when retrieval finds it; empty otherwise (renderer
  falls back to its existing static intro).
- FR-EXT-11: Pages whose text layer is unusable (garbled: e.g. constant code-point shift, missing ToUnicode) are detected
  and either decoded (when a single offset makes the text readable, verified by a word/label check) or sent to OCR; a
  processing warning records which. Generic - no logic keyed to this producer or patient (BR-SR-14).
- FR-EXT-12: The Rashi layout extracts correctly: department/section headings (BIOCHEMISTRY REPORT, LIPID PROFILE, RENAL
  PROFILE, SERUM ELECTROLYTES, LIVER FUNCTION TEST, GLYCOSYLATED HAEMOGLOBIN, Thyroid Profile, URINE EXAMINATION REPORT,
  PHYSICAL / CHEMICAL / MICROSCOPIC EXAMINATION), "(H)" / "(L)" flags printed before values (kept as the lab's flag, never
  part of the value), method lines under test names, multi-line reference intervals (e.g. "Desirable: < 200 mg/dL /
  Borderline High: 200 - 239 mg/dL / High: > 239 mg/dL", neonatal bilirubin ranges, sex-specific "Male: 0 - 40 IU/L Female:
  0 - 32 IU/L") kept verbatim as the printed range, specimen block ("Specimen / Collected On") not extracted as tests,
  leading "*" markers stripped from names. S3 answer key: `storage/validation/expected/S3_ganesh.expected.json` (CEO).

Unchanged: everything in the spec and amendment 1, especially BR-SR-01..15 except as amended by amendment 1 A.1.
