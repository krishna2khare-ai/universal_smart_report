# Exporting the project from macOS to Windows

**Status: the transfer and the Windows run have NOT been tested yet.** These steps were written and partly
checked on macOS (the `git archive` output was inspected); nothing here has been executed on Windows.

The rule: the source code travels as a `git archive` of tracked files only. Everything that is not source
(patient data, credentials, database dumps, the ChromaDB folder) travels separately, and some things never
travel at all.

## What goes where

| Item | How it moves |
|---|---|
| Source code, docs, tests, synthetic fixtures, `requirements*.txt`, `env.example` | `git archive` (step 1) |
| `storage/` (patient PDFs, derived artifacts, generated reports, validation keys, LOINC catalogue) | separately, encrypted, only if needed (step 2) |
| `.env` (credentials) | never copied; recreate it on Windows from `env.example` (step 2) |
| PostgreSQL knowledge DB | `pg_dump -Fc` file, restored with `pg_restore` (see `docs/DATABASES.md`) |
| ChromaDB folder `data/vector_db/chroma` | separately, as a folder backup verified against `company/chroma-baseline.sha256` |
| Other gitignored data under `data/` (for example `data/reference/` licensed LOINC/UCUM, `data/processed/`) | separately, only what is needed |
| Virtual environments (`.venv/`, `~/.venvs/...`), `__pycache__/`, `.pytest_cache/`, `.DS_Store`, `._*` files, old `*.zip` snapshots | never; recreate the venv on Windows |

## 1. Source export with git archive

`git archive` writes only files tracked by git, so venvs, caches, `.DS_Store`, `._*` files, `storage/`,
`.env` and the Chroma folder are left out by construction (they are gitignored and untracked).

From the project root on the Mac, with your work committed (uncommitted changes are NOT included):

```bash
git status --short                        # should be empty, or contain only files you mean to leave out
git archive --format=zip --prefix=universal_smart_report/ \
    -o ~/Desktop/universal_smart_report-src.zip HEAD
```

Write the zip outside the project folder. Check it before sending:

```bash
unzip -Z1 ~/Desktop/universal_smart_report-src.zip \
  | grep -E '(^|/)\._|\.DS_Store|__MACOSX|\.venv|__pycache__|/storage/|\.env$|\.dump$|vector_db'
# no output means clean
```

Do not use Finder "Compress" or a plain `zip -r` of the folder: those include `.DS_Store`, `__MACOSX/` and
`._*` resource-fork files, the venvs and any local data.

On Windows, extract the zip (Explorer "Extract All", or `tar -xf universal_smart_report-src.zip` in
PowerShell) and continue with `docs/SETUP_WINDOWS.md`.

## 2. Data, credentials and dumps (separately)

- **`.env`**: do not copy it. Create a new `.env` on Windows from the names in `env.example`.
- **Patient data (`storage/`)**: copy only if needed on Windows, on an encrypted medium, and never into git
  or a shared folder. It is needed for the tests that read real data (the S1 answer key and the LOINC
  catalogue) and for re-processing real reports.
- **PostgreSQL**: transfer the `smart_report_knowledge.dump` file (made with `pg_dump -Fc`), restore it with
  `pg_restore`. Never copy the PostgreSQL data directory. Details in `docs/DATABASES.md`.
- **ChromaDB**: stop everything that uses it, then pack the folder without macOS metadata:

```bash
COPYFILE_DISABLE=1 tar -czf ~/Desktop/chroma.tar.gz -C data/vector_db chroma
```

  On Windows, from the project root: `tar -xzf chroma.tar.gz -C data\vector_db`, then verify it with the
  PowerShell check in `docs/DATABASES.md`. Every file must report OK.

## 3. macOS metadata (`._*`) files

macOS writes `._name` companion files when it copies onto exFAT/FAT drives (such as USB sticks). They are
not real files of the project. A single archive file (`.zip` or `.tar.gz`) avoids the problem because its
contents are unaffected. If a folder was copied directly and `._*` files appeared, delete them before using
the folder (PowerShell, from the project root):

```powershell
Get-ChildItem -Recurse -Force -Filter '._*' | Remove-Item -Force
```

Never delete `._*` files inside the ChromaDB folder by hand without re-verifying it afterwards against
`company/chroma-baseline.sha256`.
