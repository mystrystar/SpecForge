# SpecForge

SpecForge turns hardware datasheets into one Excel catalog with a product table, mode-specific measurements, page text and field-level citations. The CLI and React workspace share a deterministic Python pipeline. Extraction uses pdfplumber, regular expressions and alias dictionaries, with no models, external lookup or network requests.

## Quick start

Use 64-bit Python 3.11 or newer and Node.js 22.13+ or 24. These PowerShell commands start at the repository root. A Python-only installation is enough for the CLI.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
Set-Location frontend
npm ci
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open [the workspace](http://127.0.0.1:8000) or [the API documentation](http://127.0.0.1:8000/docs). Use `backend/requirements.txt` for a runtime-only Python install. On macOS or Linux use `.venv/bin/python` and the equivalent directory changes. If the default Windows interpreter is 32-bit, select a 64-bit interpreter when creating the environment. The local build was tested with Python 3.12 and Node 24.

For frontend development, run `npm run dev` in `frontend/` while the backend is listening on port 8000. Vite proxies `/api` to the backend. Rebuild the frontend and restart the backend to serve the built UI from FastAPI.

## CLI

From the repository root, change to `backend/` and run **one** of the ingestion commands.

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m app.ingest ../datasheets
..\.venv\Scripts\python.exe -m app.ingest ../batch.zip
..\.venv\Scripts\python.exe -m app.ingest ../first.pdf ../second.pdf
```

Each successful run publishes [output/Industrial_Edge_AI_Agent_Catalog.xlsx](output/Industrial_Edge_AI_Agent_Catalog.xlsx). A later success replaces the previous CLI result. Close an open copy in Excel before regenerating on Windows. A failed verification leaves the previous output intact.

The CLI and API share `FILENAME` in `backend/app/config.py`. The browser uses the `filename` returned by the API. After changing this setting, restart the backend and generate a new workbook. Existing downloads keep their original names.

The root workbook is a read-only schema and styling reference. Its sheet names, headers, column widths and layout are defined in code. Runtime ingestion never loads the reference or requires it to exist. The PDFs under `datasheets/` are sample inputs and stay unchanged.

## Web workflow and API

1. Add one or more searchable PDFs or one ZIP. Use the CLI for a local folder, or zip the folder for upload.
2. Review the queue and select **Generate workbook**. A job produces one verified workbook.
3. Search or sort the product table, select a product for its populated fields and review **Data quality**.
4. Select **Download Excel** before the job expires. **New upload** clears the current view.

| Method | Route | Contract |
| --- | --- | --- |
| GET | `/api/health` | Service status and upload limits |
| POST | `/api/ingest` | Multipart form with repeated `files` parts for PDFs or one `files` part for a ZIP |
| GET | `/api/download/{job_id}` | Excel attachment for a live UUID job, or HTTP 404 if absent or expired |

The POST waits for verification and returns `job_id`, `download_url`, `filename`, `expires_in_minutes`, `products`, `issues`, `page_count`, `mode_count` and `source_count`. Invalid batches return 400, oversized request bodies 413, malformed request parameters 422 and excess concurrent uploads 503.

Example from the repository root with a running server and PowerShell 7.

```powershell
$files = Get-ChildItem -LiteralPath ./datasheets -Filter *.pdf -File
$job = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/ingest -Form @{ files = $files }
$job.products | Select-Object product_name, vendor, memory_gb
New-Item -ItemType Directory -Path ./output -Force | Out-Null
Invoke-WebRequest -Uri ("http://127.0.0.1:8000" + $job.download_url) -OutFile ./output/downloaded-catalog.xlsx
```

## Extraction and verification

- Folder scans recurse and skip dot-prefixed paths and symlinks. ZIP entries are checked for path traversal, links, encryption, dangerous names, expanded-to-compressed size ratio, file counts and size limits before extraction. Distinct PDFs need distinct leaf filenames.
- PDF magic bytes and SHA-256 content hashes reject impostors and identify duplicates. Inputs are sorted consistently. The product ID uses the first 16 hex digits of the PDF digest. A changed PDF can receive a new ID.
- Each unique readable PDF represents **one product**. The parser prioritizes labelled table cells, then labelled text and bounded description patterns. It recognizes mode-qualified attributes and tables with named mode columns. Add field synonyms in `backend/app/schema.py` and cover new layouts with a synthetic fixture.
- Unqualified measurements are grouped as **Base**. Explicit modes stay separate. The Products sheet summarizes peaks across valid modes. Compare measurements within the same Mode_Specs row when checking simultaneous requirements. Module envelopes and system power ceilings have distinct fields.
- Missing specifications stay blank. Explicit zeroes survive validation. Range inversions clear both endpoints. Out-of-bounds values, unreadable inputs and parsing exceptions are recorded in Data_Quality when a usable batch remains. Entirely unreadable batches fail.
- Every populated Products cell, including ID, filename and summary, has a Sources entry with matching value, PDF, page, method and evidence. Derived fields explain the transformation. Documents preserves extracted text in page order, splitting long pages into consecutive chunks.
- Pydantic checks record links. pandas builds tables and openpyxl creates the workbook, escaping formula-like text. Before atomic replacement the writer reopens its temporary workbook, checks sheet order, headers and row counts, and repeats the citation check. Identical input batches produce stable IDs, row counts and cell values. XLSX container timestamps can differ.

Verification checks structure and traceability. It cannot certify the manufacturer's claims or guarantee the interpretation of every PDF layout. Image-only scans require offline OCR. Multi-product comparison sheets, unrecognized units and unusual layouts need review. Check the cited text before relying on a value.

## Workbook guide

| Sheet | Role |
| --- | --- |
| Dashboard | Batch totals and two charts for categories and field priorities |
| START.HERE | Instructions for using the catalog |
| Products | 120 ordered fields per product with frozen identity columns and lifecycle formatting |
| Mode_Specs | Reported throughput, bandwidth, power and evidence by mode |
| Sources | Join on `product_id` and `field` to inspect a product cell |
| Documents | PDF text by product, filename and page |
| Field_Guide | Definitions, types, units, priorities and populated counts |
| Selection_Rules | Comparison steps and evidence requirements |
| Market_Benchmark | Comparison context from uploaded descriptions only. External URLs and review dates remain blank |
| Data_Quality | Findings, risks, actions taken and remaining checks |
| Demo_Checks | Example questions and the product IDs with relevant evidence |

## Configuration and operation

Copy `.env.example` to `.env` at the root to override these defaults. Restart the backend after changes. Standard Python logging emits event names and counts.

| Environment setting | Default | Meaning |
| --- | ---: | --- |
| `SPECFORGE_MAX_PDF_MB` | 25 | MiB per PDF or ZIP member |
| `SPECFORGE_MAX_BATCH_MB` | 200 | MiB per batch, ZIP archive and expanded contents |
| `SPECFORGE_MAX_FILES` | 100 | Maximum PDF count |
| `SPECFORGE_MAX_PAGES` | 500 | Total PDF pages in a batch |
| `SPECFORGE_MAX_ZIP_RATIO` | 200 | Maximum expanded-to-compressed ratio per member |
| `SPECFORGE_MAX_CONCURRENT_JOBS` | 2 | Concurrent uploads per server process |
| `SPECFORGE_JOB_TTL_MINUTES` | 60 | Download lifetime after publication |
| `SPECFORGE_LOG_LEVEL` | INFO | Application logging level |

Run one API process per instance. API outputs live in random per-job directories under the process's temporary storage. Input copies are removed after processing. Downloads expire on access and a cleanup task runs every minute. Restarting the process invalidates download links. Keep the service local or add authentication, TLS and resource limits at your deployment boundary. Anyone with a live download URL can retrieve that workbook.

## Tests and quality checks

Run from the repository root with the development dependencies installed.

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\ruff.exe format --check .
..\.venv\Scripts\mypy.exe
Set-Location ../frontend
npm run lint
npm run check
npm run build
```

Tests exercise malicious archives, folder scanning, magic bytes, deduplication, numeric ranges, injection protection, provenance, atomic failure, mode parsing, API isolation and expiry. The local integration test compares all worksheet cells across folder and ZIP runs when the sample directory is available.

## Code map

- `backend/app/config.py`, `models.py` and `schema.py` define settings, validation and the workbook contract.
- `guardrails.py`, `parser.py`, `workbook.py` and `ingest.py` handle inputs, evidence, Excel output and CLI orchestration.
- `backend/app/main.py` serves the API and optional built frontend.
- `frontend/src/` contains the strict TypeScript client, typed response models and React components.
