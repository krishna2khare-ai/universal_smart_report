# CR-0002 - Establish the ChromaDB integrity baseline

Status: approved (CEO, adoption pass 2026-12-01)
Surface: company/chroma-baseline.sha256 (frozen at adoption)

Change: create company/chroma-baseline.sha256 - SHA-256 of every file in data/vector_db/chroma
as found on 2026-12-01 (chroma.sqlite3 19382a15..., HNSW segment aeb427ad-... files), taken
immediately after a verified byte-identical backup to ~/smart_report_backups/chroma-20261201-pre-program/.

Why: owner rule - no ChromaDB modification without explicit approval. The chroma-integrity gate
compares the live store to this manifest, so any write (including incidental writes by a read path)
turns the ladder red.

Future changes: only after an owner-authorized sync; the CR must cite the authorization and the
backup taken before the sync.
