# Owner request of record - 2026-12-01

_Verbatim copy of the owner's /company request that opened program smart-report-v1. Only punctuation was
normalized for the repo writing rule (em/en dashes -> ' - ' / '-'). Where the owner wrote the report banner
with an em dash, the rendered PDF must use U+2014: "DRAFT \u2014 PENDING CLINICIAN REVIEW" (see spec BR-SR-01)._

---

The project scope should now be narrowed to one primary objective: **convert existing medical laboratory PDF reports into medically accurate, patient-friendly Smart Reports using PostgreSQL and ChromaDB as the medical knowledge backend.**

The SQL-based patient data injection pipeline should be excluded completely from the active workflow. PostgreSQL remains essential as the medical knowledge repository, not as a source of patient test results.

Since development will happen through Claude on macOS and the completed project will be transferred back to Windows, the implementation must remain cross-platform.

## **1. Finalized system architecture**

**Original medical laboratory PDF**

Only supported clinical report input

**PDF extraction engine**

Digital PDF · Scanned PDF · Mixed PDFPatient metadata, results, units and reference ranges

**Observation processing**

Validation, normalization, LOINC matching, panel grouping

**PostgreSQL**

Medical knowledge, source text, test concepts and review status

**ChromaDB**

Embeddings, semantic retrieval and knowledge chunk identifiers

**Medical knowledge retrieval and validation**

Test-specific, specimen-aware and source-grounded retrieval

**LLM explanation generation**

Patient-friendly explanations, citations and safety checks

**Generated Smart Report PDF**

Draft -  Pending clinician review

## **2. Current issues to resolve**

Based on Claude's project assessment, these are the priorities before the sample reports can be converted correctly.

| Issue                               | Current status                     | Priority |
| ----------------------------------- | ---------------------------------- | -------- |
| PDF table extraction                | Incorrect column mapping           | Critical |
| Test name matching                  | 39 out of 40 unmatched             | Critical |
| Medical knowledge retrieval         | Incorrect sources for 19 tests     | Critical |
| Missing medical knowledge           | 12 out of 40 tests                 | High     |
| PostgreSQL-ChromaDB synchronization | 1,129 chunks missing from ChromaDB | High     |
| Knowledge review status             | Incorrect metadata handling        | Critical |
| Panel grouping                      | Incomplete                         | High     |
| macOS-Windows compatibility         | Not verified                       | Critical |
| PDF design                          | Implemented, needs validation      | Medium   |
| SQL patient input pipeline          | No longer required                 | Exclude  |

## **3. Existing medical knowledge coverage**

## **40 sample laboratory tests**

# **9**

Correct keyword match

# **19**

Incorrect keyword match

# **12**

Missing knowledge

PostgreSQL knowledge chunks

# **3,577**

ChromaDB indexed chunks

# **2,448**

Vector index coverage

# **68.4%**

Laboratory test concepts

# **56,733**

These figures are from the existing assessment, not a fresh database inspection. The semantic retrieval results remain unverified.

## **4. Master implementation prompt for Claude**

Copy the following prompt into Claude in the session where the complete project is available.

# Universal Smart Report Generator -  Revised Scope and Implementation Instructions

## 1. Primary objective

Continue development of the existing Universal Smart Report Generator project.

The immediate objective is to successfully convert all original sample medical laboratory reports available in the project into accurate, complete, patient-friendly Smart Report PDFs.

Do not stop after providing another assessment or roadmap. Proceed with implementation, testing, debugging and actual PDF generation.

Development is currently being performed on macOS. The completed project will subsequently be transferred back to the original Windows development environment.

## 2. Revised project scope

The only clinical report input is an original medical laboratory PDF.

Supported inputs should eventually include:

- Digitally generated laboratory PDFs.
- Scanned laboratory PDFs.
- Mixed digital and scanned PDFs.
- Single-page and multipage reports.
- Different laboratory report layouts.

Exclude the SQL-based patient data injection pipeline from the active report generation workflow.

Do not build, extend or depend on SQL-based patient result ingestion.

However, do not delete historical SQL ingestion code, database tables or migrations without explicit approval. Isolate or disable the obsolete input workflow where appropriate.

PostgreSQL and ChromaDB remain essential components of the project.

## 3. Database architecture

PostgreSQL is the authoritative medical knowledge repository.

It contains medical knowledge documents, knowledge chunks, laboratory test concepts, LOINC mappings, laboratory profiles, source information and clinician review metadata.

ChromaDB is the vector search layer containing embeddings associated with PostgreSQL knowledge chunks.

The responsibilities must remain separate:

- Original PDF: Source of patient information and laboratory observations.
- PostgreSQL: Source of medical knowledge and authoritative review status.
- ChromaDB: Semantic retrieval of relevant medical knowledge.
- LLM: Generation of understandable explanations grounded in retrieved knowledge.
- PDF generator: Presentation of extracted results and medical explanations.

Never retrieve patient laboratory results from the SQL injection pipeline.

Never substitute PostgreSQL knowledge reference ranges for the original laboratory's reported reference ranges.

## 4. Mandatory development rules

- Continue with the existing architecture instead of rewriting the application.
- Inspect the existing implementation before modifying files.
- Reuse functional modules wherever possible.
- Preserve existing medical knowledge databases.
- Do not perform destructive database operations.
- Do not introduce fabricated medical information.
- Do not expose database credentials, API keys or patient information.
- Do not hardcode the implementation for a specific patient or laboratory layout.
- Do not silently suppress extraction errors.
- Maintain the existing clinical safety mechanisms.
- Keep a record of all changed and newly created files.
- Create a safe Git baseline or equivalent backup before modifications, excluding sensitive data and credentials.
- Prioritize functional end-to-end sample report generation over unrelated features.

## 5. Phase 0 -  macOS environment and portability

The existing Windows virtual environment cannot be reused on macOS.

Create a fresh local macOS Python environment using a Python version compatible with the existing project and its dependencies.

Inspect and complete requirements.txt, including any required dependencies currently missing:

- chromadb
- sentence-transformers
- groq
- python-dotenv
- pymupdf
- rapidocr_onnxruntime
- Pillow

Verify compatibility with the existing ChromaDB format, embedding model and Python version before upgrading packages.

Use CPU-compatible defaults. Do not introduce mandatory Apple Silicon, MPS, CUDA or Windows-specific dependencies.

Use pathlib for filesystem operations.

Resolve relative storage and database paths against the application project root rather than the current working directory.

Eliminate hardcoded Windows and macOS absolute paths.

Verify that the existing ChromaDB collection is loaded correctly. Do not silently create an empty replacement collection when the configured database cannot be located.

Create or update .env.example without exposing actual credentials.

Run the existing test suite and record the baseline results.

## 6. Phase 1 -  Correct PDF extraction

Inspect the original sample PDFs and their word-coordinate layout data.

The previous assessment identified an existing coordinate extraction implementation:

scripts/reextract_coordinate_observations.py

Reuse its working logic within the active parser:

app/services/observation_extraction/parser.py

Use word-level coordinates already generated in layout/page_NNN.json where applicable.

Implement robust table extraction using dynamically detected table headers and column boundaries.

Correctly extract:

- Patient name.
- Patient ID.
- Age and age unit.
- Sex.
- Report date.
- Laboratory details.
- Test and profile names.
- Observed values.
- Units.
- Reference ranges.
- Test methods.
- Qualitative observations.
- Source page numbers.

Handle wrapped test names, repeated page headers, multipage tables and section headings.

Preserve values such as ABSENT, NIL, NEGATIVE, TRACE and 2-3 without incorrectly converting them into numeric observations.

Exclude administrative text, signatures, footers and unrelated headers from laboratory observations.

Reject invalid or unsupported inputs appropriately, including previously generated Smart Reports.

Do not unnecessarily rewrite the existing OCR implementation. Validate it using the available scanned synthetic test documents after the digital extraction path works.

For the previously assessed four-page sample report, verify that all 40 observations are extracted correctly and that every result, unit and reference range corresponds to the original PDF.

## 7. Phase 2 -  Observation normalization and panel grouping

Improve the existing laboratory test matching system.

Preserve the original test name for display while creating a separate normalized name for retrieval.

Separate analytical method descriptions from the test name without discarding the original method information.

Support Indian and British terminology, abbreviations and aliases.

Examples:

- Haemoglobin → Hemoglobin.
- PCV → Hematocrit.
- Leucocytes → White blood cells.
- Pus cells → Urinary white blood cells, where specimen context confirms this.
- Bile pigments → Urine bilirubin, where appropriate.
- Reaction → Urine pH, where appropriate.

Use the existing LOINC catalogue and mapping configuration located at:

app/services/observation_extraction/loinc_mapping_config.json

Use specimen, panel, measurement type and units when resolving ambiguous tests.

Do not incorrectly conflate:

- Blood RBC count and urinary RBCs.
- Blood leukocytes and urinary pus cells.
- Urine proteins and serum proteins.
- Plateletcrit and procalcitonin.
- Differential percentages and absolute differential counts.

Do not assign a LOINC code unless the match is sufficiently supported.

Group observations according to the actual report sections and laboratory panels, such as Complete Blood Count, Differential Count, Platelet Indices and Urinalysis.

Preserve unmatched observations rather than removing them.

## 8. Phase 3 -  Repair medical knowledge retrieval

Identify the retrieval implementation actually used by the generate-from-file endpoint.

Ensure that evaluation scripts test this same active implementation.

Do not improve an unused RAG module while leaving the production retrieval path broken.

Include the following context in retrieval:

- Normalized test name.
- Original test name.
- LOINC code, when validated.
- Specimen.
- Laboratory panel.
- Measurement type.

Use hybrid semantic and keyword retrieval, supplemented by deterministic test-to-knowledge links where available.

Validate the relevance of retrieved chunks before sending them to the LLM.

A high similarity score alone must not be treated as proof of medical relevance.

Where ChromaDB returns a knowledge chunk identifier, resolve its authoritative content, source and current review status from PostgreSQL.

Fix legacy review metadata compatibility:

- review_status
- chunk_review_status_at_export

PostgreSQL should determine the current authoritative review status rather than potentially stale exported vector metadata.

Never use rejected or superseded knowledge as an active explanation source.

Pending-review knowledge must not be represented as approved knowledge. Enforce the existing review policy and clearly label any permitted draft-only use.

If appropriate knowledge cannot be found, preserve the laboratory observation and display an explanation-unavailable or clinician-review-required status.

Do not generate unsupported explanations from the LLM's general medical knowledge.

## 9. Phase 4 -  PostgreSQL and ChromaDB consistency

The previous assessment reported:

- 3,577 PostgreSQL knowledge chunks.
- 2,448 ChromaDB chunks.
- 1,129 PostgreSQL chunks missing from ChromaDB.
- 12 approved chunks among those missing.
- 15 reported duplicate chunks.
- Empty knowledge_chunk_test_links and knowledge_chunk_profile_links tables.

Reverify these figures against the actual project databases.

Inspect the current embedding model, embedding dimensions, collection configuration, chunk identifiers and review policies.

Prepare a non-destructive, idempotent synchronization procedure.

The synchronization procedure should support:

- Dry-run mode.
- Missing-chunk detection.
- Duplicate detection.
- Review-status filtering.
- Existing embedding model compatibility.
- Metadata consistency.
- Error reporting.
- Post-synchronization validation.

Do not blindly insert all missing chunks. Respect rejection, supersession, licensing and review policies.

Back up the database before any approved synchronization.

Do not modify the original knowledge databases without explicit authorization. Prepare the synchronization and proposed test-to-knowledge mappings first. If authorization is unavailable, continue sample report generation with the existing knowledge base and document the remaining coverage gaps.

## 10. Phase 5 -  Missing medical knowledge

The previous assessment identified 12 tests without suitable medical source text:

- Platelet Distribution Width (PDW).
- Platelet Large Cell Ratio (P-LCR).
- Plateletcrit (PCT).
- Urine volume.
- Urine colour.
- Urine appearance.
- Urine specific gravity.
- Urine pH.
- Bile salts.
- Pus cells.
- Casts.
- Bacteria.

Reverify this list after repairing normalization and retrieval.

Differentiate between:

- Missing knowledge.
- Existing knowledge not indexed in ChromaDB.
- Incorrect retrieval.
- Missing test-to-knowledge mappings.
- Knowledge that exists but is not approved for use.

Do not automatically scrape copyrighted or restricted medical content.

Identify appropriate legally reusable medical sources or clinician-authored content for unresolved knowledge gaps.

Do not label AI-generated content as clinician-reviewed.

Missing explanations must not prevent generation of an otherwise valid draft report.

## 11. Phase 6 -  Smart Report generation

Use the existing generate-from-file pipeline as the primary end-to-end entry point.

Convert all original sample reports available in the project into Smart Reports.

Retain the original patient information and observed laboratory results accurately.

The generated Smart Report should include:

### Patient information

Display only patient and report information extracted from the source PDF or supplied through an explicitly authorized correction mechanism.

### Report overview

Display the laboratory panels, total observations and counts of reliably classified normal, abnormal and unclassified results.

### Panel-wise laboratory results

For each observation, display:

- Original test name.
- Observed value.
- Unit.
- Original reference range.
- Result status where reliably determinable.
- Patient-friendly explanation when supported by medical knowledge.
- Relevant citations.
- Appropriate review-status indication.

### Medical explanations

Explain what the test measures, what the observation may mean and relevant limitations, using retrieved medical knowledge.

Do not diagnose diseases solely from laboratory observations.

Do not provide unsupported treatment recommendations.

Do not infer normality for observations with missing, ambiguous or incompatible reference ranges.

### Visual presentation

Reuse the existing PDF generator and its current design improvements.

Include clear section headings, readable tables, appropriate illustrations and clickable citations where available.

Use result indicators only when supported by the extracted data.

Avoid decorative charts or gauges that misrepresent clinical significance.

### Clinical safety

Every generated report must clearly display:

DRAFT -  PENDING CLINICIAN REVIEW

Do not present generated reports as clinically approved.

## 12. Phase 7 -  Testing and validation

Use the existing synthetic test documents and ground_truth.json for regression testing.

Include available cases such as:

- TRN_001_digital_cbc.
- VAL_002_digital_urine.
- VAL_003_two_page_digital.
- Existing scanned and mixed PDF samples.

Do not include real patient information in committed test fixtures.

Validate the complete pipeline, not just individual functions.

Check:

- Extracted observation count.
- Patient metadata accuracy.
- Test name accuracy.
- Value accuracy.
- Unit accuracy.
- Reference range accuracy.
- Qualitative value preservation.
- Panel grouping.
- Specimen-aware matching.
- Medical knowledge relevance.
- Citation accuracy.
- Review-status accuracy.
- Missing-knowledge handling.
- Successful PDF rendering.
- Rejection of invalid input.
- Consistency of PostgreSQL and ChromaDB retrieval.

For the known four-page sample, the target is 40 out of 40 correctly extracted observations.

Manually compare the generated Smart Reports with the original PDFs.

Record all unresolved issues rather than marking incomplete functionality as successful.

## 13. Phase 8 -  Windows migration preparation

The final project must be transferable from macOS back to Windows without major code modifications.

Provide:

- Updated source code.
- Complete dependency requirements.
- Reproducible dependency versions.
- .env.example.
- macOS setup instructions.
- Windows PowerShell setup instructions.
- Database connection configuration instructions.
- ChromaDB configuration instructions.
- Database backup and restoration instructions.
- Test execution instructions.
- Application startup instructions.
- Sample report generation instructions.

Do not include macOS virtual environments, caches, temporary files, .DS_Store files or unnecessary platform-specific binaries in the export.

Do not transfer PostgreSQL's raw operating-system-specific database storage directory. Use logical backups and restoration where database migration is required.

For ChromaDB, preserve a consistent database backup and compatible package version, or provide a reproducible index rebuild procedure using PostgreSQL and the same embedding model.

Keep sensitive patient reports, database dumps and credentials separate from any general source-code export.

Windows compatibility must be verified on Windows after transfer. Do not claim that Windows execution has been tested when only macOS execution has occurred.

## 14. Required final deliverables

At the completion of implementation, provide:

1. Generated Smart Report PDFs for the available original sample reports.
2. Extracted structured observation data.
3. Source-to-output validation results.
4. Medical knowledge coverage report.
5. List of unresolved or unsupported medical explanations.
6. PostgreSQL-ChromaDB consistency report.
7. Test suite execution results.
8. List of modified and newly created files.
9. Cross-platform setup documentation.
10. Windows migration instructions.
11. Remaining blockers and recommended next steps.

For every generated sample report, provide its actual output file path and a summary of whether it passed validation.

## 15. Execution priority

Execute in the following order:

1. Establish the working macOS environment.
2. Correct PDF extraction.
3. Correct test normalization and panel grouping.
4. Correct medical knowledge retrieval and safety metadata.
5. Generate the first accurate sample Smart Report.
6. Validate against the original PDF.
7. Process the remaining sample reports.
8. Identify knowledge coverage gaps.
9. Complete regression testing.
10. Prepare the project for Windows transfer.

Do not wait for complete medical knowledge coverage before producing draft Smart Reports.

Do not spend time on SQL-based patient input, authentication, deployment, unrelated UI features or major architectural rewrites during this implementation stage.

Start implementation now. Make reasonable reversible development decisions independently. Request approval only for destructive operations, unauthorized database modifications, sensitive-data transfers or other consequential changes.

## **5. macOS to Windows migration strategy**

The important decision is to transfer the project, not the Python environment.

| Component                | Migration method                          |
| ------------------------ | ----------------------------------------- |
| Python source code       | Transfer directly                         |
| Virtual environment      | Recreate on Windows                       |
| Python dependencies      | Install compatible pinned versions        |
| PostgreSQL               | Logical backup and restore, if required   |
| ChromaDB                 | Compatible backup or reproducible rebuild |
| Embedding model          | Preserve exact model and configuration    |
| Environment variables    | Configure separately                      |
| PDF templates and assets | Transfer directly                         |
| Generated Smart Reports  | Transfer securely                         |
| Platform-specific paths  | Resolve dynamically                       |

## **6. Definition of successful completion**

### **Implementation acceptance checklist**

0/11

Original medical PDFs are the only clinical report input

All 40 observations in the known sample are extracted correctly

Original results, units and reference ranges are preserved

Tests are grouped into their correct laboratory panels

PostgreSQL and ChromaDB retrieve relevant medical knowledge

Incorrect or unsupported medical explanations are prevented

Missing knowledge is transparently identified

Generated Smart Report PDFs are available for inspection

Regression tests pass on macOS

Project is packaged for Windows migration

Windows execution is verified after transfer

**My recommendation is to prioritize a fully working PDF-to-Smart-Report pipeline before expanding the medical knowledge database.** The 12 missing explanations should not block the generation of an accurate draft containing all 40 observations.

I have deliberately kept the obsolete SQL input code isolated rather than authorizing its permanent deletion, and retained approval requirements for database modifications.

The actual sample PDFs, project source code and databases are not attached to this conversation, so I have not generated or independently validated the Smart Reports here. The implementation prompt above is intended for Claude, which has access to those files on the Mac.
