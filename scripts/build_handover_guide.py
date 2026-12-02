"""Build docs/HANDOVER_GUIDE.pdf - a plain-language guide for the owner.

How to run the Smart Report Generator (Windows and Mac), what you get, what changed,
results, safety rules, limits and what to do next.

Run from the project root:
    python scripts/build_handover_guide.py
Contains no patient data: preview images come from the synthetic test corpus only.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "HANDOVER_GUIDE.pdf"
IMG = ROOT / "docs" / "images"

NAVY = colors.HexColor("#1d3557")
BLUE = colors.HexColor("#2563eb")
GREEN = colors.HexColor("#16a34a")
AMBER = colors.HexColor("#d97706")
RED = colors.HexColor("#dc2626")
GREY = colors.HexColor("#64748b")
LIGHT = colors.HexColor("#f1f5f9")
CODEBG = colors.HexColor("#0f172a")

ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontSize=20, textColor=NAVY, spaceAfter=8, spaceBefore=4)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontSize=14, textColor=BLUE, spaceAfter=4, spaceBefore=10)
BODY = ParagraphStyle("B", parent=ss["BodyText"], fontSize=10.5, leading=15)
SMALL = ParagraphStyle("S", parent=BODY, fontSize=9, leading=12, textColor=GREY)
CODE = ParagraphStyle("C", parent=BODY, fontName="Courier", fontSize=9, leading=12, textColor=colors.white)
CELL = ParagraphStyle("Cell", parent=BODY, fontSize=9.5, leading=12.5)
CELLB = ParagraphStyle("CellB", parent=CELL, fontName="Helvetica-Bold")


def p(text, style=BODY):
    return Paragraph(text, style)


def bullets(items):
    return [p(f"&bull;&nbsp; {item}") for item in items]


def code(*lines):
    body = "<br/>".join(line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;")
                        for line in lines)
    t = Table([[Paragraph(body, CODE)]], colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CODEBG), ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return KeepTogether([t, Spacer(1, 6)])


def table(rows, widths, header=True):
    data = [[p(str(c), CELLB if (header and r == 0) else CELL) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), LIGHT))
    t.setStyle(TableStyle(style))
    return KeepTogether([t, Spacer(1, 8)])


def callout(title, text, color=BLUE):
    t = Table([[p(f"<b>{title}</b><br/>{text}", CELL)]], colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")), ("LINEBEFORE", (0, 0), (0, -1), 4, color),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return KeepTogether([t, Spacer(1, 8)])


def flow():
    steps = [("1. Lab PDF", "the original report"), ("2. Read", "text, tables, OCR"),
             ("3. Understand", "names, panels, ranges"), ("4. Explain", "knowledge + Groq"),
             ("5. Smart Report", "draft PDF + JSON")]
    cells, arrows = [], []
    for i, (title, sub) in enumerate(steps):
        cells.append(p(f"<b>{title}</b><br/><font size=8 color='#475569'>{sub}</font>",
                       ParagraphStyle("f", parent=CELL, alignment=TA_CENTER)))
        if i < len(steps) - 1:
            cells.append(p("<b>&gt;</b>", ParagraphStyle("a", parent=CELL, alignment=TA_CENTER, textColor=BLUE)))
    widths = []
    for i in range(len(cells)):
        widths.append(28 * mm if i % 2 == 0 else 7 * mm)
    t = Table([cells], colWidths=widths)
    style = [("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for i in range(0, len(cells), 2):
        style += [("BACKGROUND", (i, 0), (i, 0), colors.HexColor("#e0ecff")), ("BOX", (i, 0), (i, 0), 0.6, BLUE)]
    t.setStyle(TableStyle(style))
    return KeepTogether([t, Spacer(1, 10)])


def picture(name, caption, width_mm=80):
    path = IMG / name
    if not path.exists():
        return p(f"<i>(preview image {name} not found)</i>", SMALL)
    img = Image(str(path))
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth = width_mm * mm
    img.drawHeight = width_mm * mm * ratio
    return [img, p(caption, SMALL)]


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GREY)
    canvas.drawString(20 * mm, 10 * mm, "Universal Smart Report Generator - handover guide")
    canvas.drawRightString(190 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build():
    s = []
    # ---------------------------------------------------------------- cover
    s += [Spacer(1, 30 * mm),
          p("Universal Smart Report Generator", ParagraphStyle("T", parent=H1, fontSize=28, leading=34)),
          p("How to run it, what changed, and what to do next", ParagraphStyle("st", parent=H2, fontSize=16)),
          Spacer(1, 6),
          p(f"Handover guide - {date.today().strftime('%d %B %Y')}", SMALL),
          Spacer(1, 12), flow(),
          callout("In one sentence",
                  "You give it an original laboratory report PDF; it gives you back a colourful, easy-to-read "
                  "<b>draft</b> Smart Report PDF that keeps every value exactly as the lab printed it and explains "
                  "each test in plain words, with sources. A clinician must review it before a patient sees it."),
          callout("Where to start",
                  "Section 2 (Windows) or Section 3 (Mac) to run it. Section 5 shows what you get. "
                  "Section 7 lists everything that was changed. Section 10 lists what can be done next.", GREEN),
          PageBreak()]

    # ---------------------------------------------------------------- 1. what it does
    s += [p("1. What the system does", H1),
          p("Think of it as five small workers in a line. Each one does one job and hands its result to the next."),
          table([
              ["Step", "What happens", "Plain example"],
              ["1. Lab PDF", "You give the original report (digital, scanned or mixed).",
               "A 4-page CBC + urine report."],
              ["2. Read", "Text is read from the page. Scanned pages go through OCR (reading text from a picture). "
               "Broken text layers are repaired or OCR'd.", "\"Haemoglobin 13.2 gm% 13-16\" is found in the right columns."],
              ["3. Understand", "Each test gets a standard name, specimen (blood / urine / serum), panel "
               "(e.g. Complete Blood Count) and a status only when it can be compared safely.",
               "\"PCV\" -> Hematocrit, blood, Complete Blood Count, Normal."],
              ["4. Explain", "Relevant medical knowledge is looked up in ChromaDB (MedlinePlus). The Groq AI writes a "
               "short plain-language explanation using ONLY that knowledge, with [1] style citations.",
               "\"This test measures the protein that carries oxygen in your blood [1].\""],
              ["5. Smart Report", "A draft PDF (in the design you choose) plus a JSON file with all the data.",
               "storage\\generated_reports\\&lt;id&gt;_smart_report_vivid_draft.pdf"],
          ], [24, 80, 66]),
          p("What it never does", H2)]
    s += bullets([
        "It never changes a value, unit or reference range printed by the lab.",
        "It never uses a reference range from the knowledge base instead of the lab's own range.",
        "It never diagnoses, and never recommends treatment or medicines.",
        "It never writes an explanation without a cited source. No source = \"explanation unavailable\".",
        "It never sends the patient's name, ID or dates to the AI. Only the test name, value, unit, range and knowledge text are sent.",
        "It never writes to the PostgreSQL or ChromaDB knowledge databases.",
        "Every page says <b>DRAFT - PENDING CLINICIAN REVIEW</b>.",
    ])
    s.append(PageBreak())

    # ---------------------------------------------------------------- 2. windows
    s += [p("2. Run it on Windows (step by step)", H1),
          callout("Easiest way to move it", "Plug the AMZ external drive into the Windows PC. Everything is on it: "
                  "code, git history, storage, data (ChromaDB, LOINC) and your .env. For speed, copy the whole "
                  "folder to C:\\ (for example C:\\universal_smart_report). Nothing needs zipping.", GREEN),
          p("Step 1 - Open PowerShell in the project folder", H2),
          code('cd "C:\\universal_smart_report"'),
          p("Step 2 - Python environment", H2),
          p("Your old Windows <b>.venv</b> is still in the folder and uses exactly the package versions the project "
            "is pinned to, so try it first:"),
          code("Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass",
               ".\\.venv\\Scripts\\Activate.ps1",
               "python -m pip install -r requirements.txt"),
          p("If that fails, make a fresh one (needs Python 3.12 from python.org):"),
          code("py -3.12 -m venv .venv",
               ".\\.venv\\Scripts\\Activate.ps1",
               "python -m pip install --upgrade pip",
               "python -m pip install -r requirements.txt"),
          p("Step 3 - Settings", H2),
          p("Your existing <b>.env</b> file in the project folder holds the Groq key and database settings. Nothing to "
            "change. If explanations come back empty because the Groq daily quota is used up, switch model for that "
            "window:"),
          code('$env:GROQ_MODEL = "openai/gpt-oss-20b"'),
          p("Step 4 - Make a Smart Report", H2),
          code('$env:PYTHONPATH = "."',
               "python scripts\\generate_smart_report.py C:\\path\\to\\lab_report.pdf --variant all"),
          p("Step 5 - Check it works (optional)", H2),
          code('$env:PYTHONPATH = "."', "python -m pytest tests test_rag_safety_gate.py"),
          p("If git shows every file as changed after the move, run: <font face='Courier'>git config core.autocrlf false</font>", SMALL),
          callout("Honest note", "Everything was built and tested on the Mac (371 automated tests pass there). "
                  "The code is written to be cross-platform, but the first Windows run is the real test. "
                  "If something fails, the error message names the stage that failed.", AMBER),
          PageBreak()]

    # ---------------------------------------------------------------- 3. mac
    s += [p("3. Run it on the Mac", H1),
          p("The Mac environment is already set up outside the project (so it is never copied to Windows):"),
          code('cd "/Volumes/AMZ/universal_smart_report 2"',
               "~/.venvs/universal_smart_report/bin/python scripts/generate_smart_report.py report.pdf --variant all"),
          p("Run the tests:"),
          code("~/.venvs/universal_smart_report/bin/python -m pytest tests test_rag_safety_gate.py"),
          p("Run the full quality check (gates) used during development:"),
          code("bash company/run-gates.sh"),
          p("4. All the ways to run it", H1),
          table([
              ["What you want", "Command (Windows; on Mac use / and the Mac python)"],
              ["One report, default design", "python scripts\\generate_smart_report.py report.pdf"],
              ["One report, every design", "python scripts\\generate_smart_report.py report.pdf --variant all"],
              ["One chosen design", "... --variant vivid   (or classic, clinic, health-picture)"],
              ["A whole folder of PDFs", "python scripts\\generate_smart_report.py C:\\reports\\ --variant all"],
              ["Fast, no AI explanations", "... --no-explanations   (no Groq, no ChromaDB needed)"],
              ["Save a run summary", "... --summary run_summary.json"],
              ["Use as a web API", "python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"],
              ["Try the API in a browser", "open http://127.0.0.1:8000/docs  -> generate-from-file"],
          ], [55, 115]),
          p("Calling the API from PowerShell (curl.exe, not curl):"),
          code('curl.exe -F "file=@C:\\path\\to\\report.pdf" -F "include_test_explanations=true" `',
               '  -F "variant=vivid" -o smart_report.pdf http://127.0.0.1:8000/api/v1/reports/generate-from-file'),
          PageBreak()]

    # ---------------------------------------------------------------- 5. outputs
    s += [p("5. What you get", H1),
          p("For each input file the command prints one line:"),
          table([
              ["Result", "Meaning"],
              ["GENERATED", "Success. The line shows the number of results, how many were explained, and the PDF path."],
              ["REJECTED", "Not a lab report the system accepts. A reason is given: an image (PNG/JPG), a broken or "
               "password-protected PDF, a Smart Report this system made earlier, or a PDF with no lab results."],
              ["FAILED", "Something went wrong at a named stage. Nothing half-finished is saved."],
          ], [30, 140]),
          p("Files (in storage\\generated_reports\\)", H2),
          table([
              ["File", "What it is"],
              ["&lt;id&gt;_smart_report_&lt;design&gt;_draft.pdf", "The Smart Report, one per design you asked for."],
              ["&lt;id&gt;_smart_report.json", "All the data: patient details as printed, every result, status, "
               "explanation, sources and warnings."],
              ["storage\\processed\\&lt;id&gt;\\", "Working files: page text, layout, extracted observations."],
          ], [70, 100]),
          p("What every report shows", H2)]
    s += bullets([
        "<b>Patient details</b> exactly as printed. Anything not printed says \"Not stated in source\" - never guessed.",
        "<b>Overview</b>: how many results are within range, above, below, or not classified.",
        "<b>Results by panel</b> (Complete Blood Count, Liver, Kidney, Urinalysis...) with the lab's own ranges.",
        "<b>Status colours</b> only when it is safe: the value is a number, the lab's range can be read, and the units match. "
        "Words like NIL, ABSENT, TRACE or \"2-4/HPF\" are shown but not coloured (\"not classified\").",
        "<b>Explanations</b> for each test with knowledge: a one-line summary, What it is, Your result, Why it matters, "
        "May indicate (only for high/low results), When to talk to your doctor - each with clickable sources.",
        "<b>\"Explanation unavailable - clinician review required\"</b> when there is no matching knowledge or the AI text "
        "could not be backed by a source.",
    ])
    s.append(PageBreak())

    # ---------------------------------------------------------------- 6. designs
    s += [p("6. The four report designs", H1),
          p("Pick with <font face='Courier'>--variant</font>. All four use the same data; only the look changes. "
            "Previews below are from a synthetic (made-up) patient."),
          Table([[picture("preview_vivid.png", "<b>vivid</b> - dashboard cover, donut, one square per result.", 70),
                  picture("preview_clinic.png", "<b>clinic</b> - card per test with a low / normal / high bar.", 70)],
                 [picture("preview_health_picture.png", "<b>health-picture</b> - summary + hub of all your profiles.", 70),
                  picture("preview_classic.png", "<b>classic</b> - the original table design.", 70)]],
                colWidths=[85 * mm, 85 * mm]),
          PageBreak()]

    # ---------------------------------------------------------------- 7. changes
    s += [p("7. What was changed (and why)", H1),
          table([
              ["Area", "Before", "Now"],
              ["Version history", "No git; changes came as zip files and patch scripts.",
               "Git repository with every change recorded and reviewed. Patient data, .env and big data are never committed."],
              ["Mac environment", "Only a Windows virtual environment.",
               "Mac environment pinned to the exact Windows package versions; requirements.txt completed."],
              ["Reading tables", "Columns mixed up; 39 of 40 tests unmatched on the 4-page sample.",
               "Coordinate-based table reader: 40 / 40 results exact on the 4-page sample."],
              ["Broken text layers", "Reports with scrambled text (e.g. the Rashi sample) produced garbage.",
               "Scrambled text is detected and repaired (or sent to OCR): 70 / 70 results exact on the Rashi sample."],
              ["Test names", "Raw names only.", "Standard names, specimen, panel; Indian / British names "
               "(Haemoglobin, PCV, Pus cells...); no mix-ups like PCT vs procalcitonin."],
              ["Knowledge search", "Wrong sources for many tests; review fields misread.",
               "Relevance-checked search; the AI is called only when real knowledge is found; citations checked."],
              ["Explanations", "Long, technical.", "One-liner + short plain-language sections, with sources."],
              ["Report design", "One design.", "Four designs: classic, clinic, health-picture, vivid."],
              ["Bad inputs", "Accepted anything.", "Images, broken PDFs and earlier Smart Reports are rejected with a reason."],
              ["ChromaDB safety", "Could be modified just by opening it.", "Opened read-only; a check fails if it ever changes."],
              ["Testing", "71 tests.", "371 tests, plus 20 synthetic reports with answer keys."],
              ["Clean-up", "Stray files, old zips, duplicate uploads.", "Removed; data zips moved to a backup folder."],
          ], [32, 58, 80]),
          p("Your decisions that shaped the work", H2)]
    s += bullets([
        "Only original lab PDFs are input. The old SQL patient-data pipeline is kept but not used.",
        "All ChromaDB knowledge counts as approved (pending-review labels are not shown).",
        "Speed over paperwork: fewer review steps, but the automatic tests always run.",
        "Reports follow the NirogGyan / Health-Vectors style, but more visual, with simpler explanations.",
    ])
    s.append(PageBreak())

    # ---------------------------------------------------------------- 8. results
    s += [p("8. Results so far", H1),
          table([
              ["Report", "Results found", "Values exact", "Explained", "Notes"],
              ["4-page sample (S1, digital)", "40 / 40", "40 / 40", "25 / 40",
               "12 tests have no knowledge in ChromaDB (PDW, PCT, urine physical tests, casts, bacteria...)."],
              ["Rashi sample (S3, scrambled text)", "70 / 70", "70 / 70", "35 / 70",
               "20 have no knowledge; 15 lost because the smaller AI model did not cite sources."],
              ["20 synthetic reports", "388 / 388", "298 / 388 all fields",
               "not run", "Digital ones are 100% exact; errors only in OCR'd (scanned) pages."],
              ["Image / earlier Smart Report", "-", "-", "-", "Correctly rejected."],
          ], [40, 22, 26, 20, 62]),
          p("9. Things to know (limits)", H1)]
    s += bullets([
        "<b>PostgreSQL</b> is not on the Mac, so database counts (3,577 chunks, 1,129 missing from ChromaDB) are not "
        "re-checked. The pipeline itself only needs ChromaDB.",
        "<b>Groq quota</b>: the openai/gpt-oss-120b daily quota ran out during testing; 20b was used for the final run.",
        "<b>Scanned pages</b>: OCR can misread small characters (e.g. \"&lt;60\" read as \"60\"). Such ranges are left unclassified.",
        "<b>Knowledge gaps</b>: ChromaDB has no pages for PDW, plateletcrit, P-LCR, most urine physical tests, casts, bacteria.",
        "<b>Windows</b> execution has not been tested yet.",
        "Some panel names on the Rashi sample still show as printed (e.g. \"RENAL PROFILE\").",
    ])
    s.append(PageBreak())

    # ---------------------------------------------------------------- 10. next
    s += [p("10. What can be done next", H1),
          table([
              ["#", "Idea", "Effort", "Why"],
              ["1", "Ask the AI once more for citations when it forgets them.", "Small",
               "Would recover most of the 15 lost explanations on the Rashi sample."],
              ["2", "Pick one design as the default.", "Tiny", "Tell us which one you like most."],
              ["3", "Tidy panel names (RENAL PROFILE -> Kidney Function, etc.).", "Small", "Cleaner grouping."],
              ["4", "Add knowledge for the missing tests from legally reusable sources.", "Medium",
               "Fills the 12 + 20 \"unavailable\" explanations."],
              ["5", "Restore a PostgreSQL copy on the Mac (pg_dump from Windows).", "Medium",
               "Lets us verify database counts and sync ChromaDB safely."],
              ["6", "Run the Windows test (Section 2) and report any error.", "Small", "Confirms the move works."],
              ["7", "Improve OCR on scanned reports.", "Medium", "Better names / ranges on scanned pages."],
              ["8", "Clinician review screen (approve / edit before release).", "Large", "Needed before patients see reports."],
          ], [8, 72, 18, 72])]
    s += [p("11. Troubleshooting", H1),
          table([
              ["Problem", "What to do"],
              ["\"python\" not found", "Install Python 3.12 from python.org (tick \"Add to PATH\"), then reopen PowerShell."],
              ["Activate.ps1 is blocked", "Run: Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass"],
              ["ModuleNotFoundError: app", "Run from the project folder and set $env:PYTHONPATH = \".\""],
              ["All explanations unavailable", "Groq quota or key problem. Try $env:GROQ_MODEL = \"openai/gpt-oss-20b\", "
               "or run with --no-explanations."],
              ["\"Knowledge store unavailable\"", "ChromaDB folder not found: check data\\vector_db\\chroma exists or set CHROMA_DB_PATH."],
              ["First run is slow", "The search model (about 130 MB) downloads once; later runs are faster."],
              ["REJECTED: not a PDF", "Only PDF lab reports are accepted. Convert images to PDF first."],
          ], [52, 118]),
          p("12. Where things are", H1),
          table([
              ["Path", "What"],
              ["scripts\\generate_smart_report.py", "The command you run."],
              ["app\\services\\smart_report\\pipeline.py", "The whole pipeline in one place."],
              ["app\\services\\observation_extraction\\", "Reading tables and naming tests."],
              ["app\\services\\smart_report\\knowledge\\ and generation\\", "Knowledge search and explanations."],
              ["app\\services\\report_generation\\", "PDF designs."],
              ["docs\\SETUP_WINDOWS.md, docs\\SETUP_MACOS.md, docs\\DATABASES.md", "Detailed setup and database notes."],
              ["tests\\fixtures\\synthetic_lab_reports\\", "20 made-up reports with answer keys."],
              ["storage\\ (not in git)", "Real reports, outputs and answer keys - keep private."],
              ["data\\vector_db\\chroma (not in git)", "ChromaDB knowledge store - back it up before any change."],
          ], [80, 90])]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title="Universal Smart Report Generator - handover guide")
    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    return OUT


if __name__ == "__main__":
    print(build())
