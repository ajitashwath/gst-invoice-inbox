# GST Invoice Inbox

A multi-client purchase invoice inbox for a CA firm. Staff upload PDFs or photos of
purchase invoices, the app reads the fields, checks them against GST rules, sends
doubtful invoices to a review queue, and exports approved invoices to CSV, a
TallyPrime XML file and a monthly purchase register.

Version 1.0.0. Runs on one office computer. No cloud account, no external service
and no internet connection are needed for the main workflow.

---

## 1. What it does

| Area | Behaviour |
| --- | --- |
| Clients | Each client has its own GSTIN, financial years, inbox, invoices and audit trail. Staff see only the clients an admin assigns to them. |
| Upload | One file or many at once, or a watched folder per client (`data/inbox/<client id>`). PDF, PNG, JPG, TIFF. File type and size are checked before anything is stored. |
| Extraction | Text PDFs are read from the PDF text layer and parsed into a strict schema. Images go through Tesseract OCR when it is installed. If a field cannot be read it stays empty and the invoice goes to review; nothing is guessed. |
| Validation | 16 rules: GSTIN format and check character, state code against place of supply, CGST/SGST/IGST split, total arithmetic, line totals, standard tax rates, rounding, duplicate invoice numbers inside a client-year, invoice date inside the financial year, missing HSN, negative amounts. |
| Review | Document on the left, editable fields on the right. Every failed rule has a sentence that says what is wrong and what the expected value is. Errors block approval; warnings do not. An override needs a written reason and is logged. |
| Export | CSV, TallyPrime purchase voucher XML, and a monthly purchase register with totals by month and by supplier GSTIN. Only approved invoices are exported. |
| Audit | Every upload, field edit, extraction failure, approval and rejection is stored with the user, old value and new value. |

## 2. Requirements

- Python 3.11 or newer (3.11 and 3.12 tested)
- 200 MB free disk space (the sample set is about 4 MB, the rest is Python packages)
- Windows 10/11, macOS or Linux
- Optional: Tesseract OCR for scanned images and for PDFs that are only pictures

## 3. Install

Open a terminal in the project folder.

**Windows (PowerShell or Command Prompt)**

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m app.seed
python run.py
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.seed
python run.py
```

`python run.py` opens <http://127.0.0.1:8000> in your browser. Use `--port 8080`
for another port and `--no-browser` to skip opening the browser.

### Sample logins (created by `python -m app.seed`)

| Email | Password | Sees |
| --- | --- | --- |
| `admin@firm.local` | `Admin@2026` | all three sample clients |
| `arjun@firm.local` | `Staff@2026` | Sharma Textiles, Nexa Components |
| `meera@firm.local` | `Staff@2026` | Kaveri Foods |

Change these before real use: see section 9.

### Reset to a clean workspace

```bash
python -m app.seed --reset
```

This deletes `data/app.db`, the uploaded files and the secret key, then loads the
sample set again. To also queue the 50 photographed invoices, add
`--include-images` (they need Tesseract, see section 7).

## 4. Daily use

1. **Sign in.** The dashboard shows counts per client: need review, ready to
   approve, approved, rejected, and files that could not be read.
2. **Inbox.** Choose the client, choose the financial year, add files, press
   *Upload and extract*. Each file is processed at once and the result is shown
   under *Recent files*.
3. **Review.** Open an invoice from the Invoices list or the dashboard. Compare
   the fields with the document on the left. Fix a field and press *Save changes
   and check again*; the rules run again immediately. Press *Approve for export*
   when no error is open, or *Reject* with a reason.
4. **Register and export.** Open *Register*, choose the client and year (and a
   month if you want one), then download the CSV or the Tally XML.
5. **Audit log.** Every action from every staff member, newest first.

### Watched folder

Create the folder shown on the Inbox page (`data/inbox/<client id>`), copy
invoices into it, then press *Process watched folder*. Files are removed from the
folder after they are imported.

## 5. GST rules and messages

| Code | Severity | Rule |
| --- | --- | --- |
| R01 | error | Supplier GSTIN is 15 characters: state code, PAN, entity, Z, check character |
| R02 | error | The 15th character matches the mod-36 check character calculation |
| R03 | warning | Supplier name is present |
| R04 | error | Invoice number is present |
| R05 | error | Invoice date is present and readable |
| R06 | error | Invoice date falls inside the selected financial year |
| R07 | error | Place of supply is present and is a real state code |
| R08 | error | Intra-state: IGST is zero and CGST/SGST are charged. Inter-state: only IGST is charged |
| R09 | error | CGST equals SGST for an intra-state supply |
| R10 | error | Taxable value + CGST + SGST + IGST + cess equals the invoice total (tolerance 1.00) |
| R11 | warning | Line item taxable values add up to the invoice taxable value |
| R12 | warning | Tax rates are standard rates and CGST matches SGST |
| R13 | warning | The total is a whole rupee |
| R14 | error | No other invoice of this client and year has the same supplier GSTIN and invoice number |
| R15 | error | No negative amounts |
| R16 | warning | Every line item has an HSN or SAC code |

An invoice with no open error is *ready*; with an open error it is *needs review*.
Approval is refused while an error is open, unless the reviewer writes an override
reason of at least 10 characters. That reason appears in the audit log.

## 6. Sample data

`samples/` holds 150 synthetic invoices: 100 text PDFs and 50 photographed-style
JPEGs, across three clients and two financial years, with valid-format fake GSTINs.
42 documents carry one planted error each:

| Planted error | Count |
| --- | --- |
| Wrong GSTIN check character | 12 |
| Intra-state invoice taxed with IGST | 8 |
| Total that does not match its parts | 8 |
| Repeated supplier invoice number | 6 |
| Place of supply in another state than the charged tax | 4 |
| Total with paise | 4 |

All 42 are caught by the rules when the PDFs are imported (`python -m app.seed`
prints the count). `samples/manifest.json` records what each document says.

Regenerate the set (same fixed seed, same files) with:

```bash
python -m app.samples
```

### Extraction accuracy

`python tools/accuracy_report.py` reads every sample PDF and compares 12 fields per
invoice with the printed values. Result on this sample set: 1200 of 1200 values
correct (100%), written to `docs/extraction_accuracy.md`.

Read that number correctly: the sample invoices use one consistent layout family,
so 100% here means the parser is exact on this layout, not on every invoice in the
world. The parser looks for common label patterns ("Supplier GSTIN", "Invoice No",
"Place of Supply", "CGST", "Invoice Total", one-line item rows). A real invoice with
a different layout will leave fields empty and go to review, where a person fills
them in. Nothing is invented.

## 7. OCR for scans and photos (optional)

The app detects Tesseract at start-up. Without it, images and image-only PDFs go to
the hand-entry queue with a clear message instead of failing silently.

- **Windows:** install from <https://github.com/UB-Mannheim/tesseract/wiki>, then
  either add the install folder to `PATH` or set `TESSERACT_CMD`, for example
  `set TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`
- **macOS:** `brew install tesseract`
- **Ubuntu/Debian:** `sudo apt install tesseract-ocr`

A PDF that is only a picture is not rasterised by this app. Export the page as a
PNG or JPG and upload that, or enter the fields by hand.

## 8. Optional LLM extraction

The rules parser needs no model or API key. If you prefer a model to structure the
text, set these environment variables and restart:

```bash
set GST_LLM_EXTRACTION=1
set OPENAI_API_KEY=sk-...
set GST_LLM_MODEL=gpt-4o-mini            # any chat model that returns JSON
set OPENAI_BASE_URL=http://127.0.0.1:11434/v1   # optional, for a local server
```

The model answer must pass the same strict schema. If the call fails, the app logs
it and uses the rules parser, so the workflow never stops. Invoice text is sent to
the endpoint you configure; leave this off if client data must not leave the office.

## 9. Configuration

All settings are environment variables. Nothing secret is stored in the code.

| Variable | Default | Meaning |
| --- | --- | --- |
| `GST_DATA_DIR` | `./data` | database, uploaded files, secret key, watched inbox |
| `GST_SAMPLES_DIR` | `./samples` | sample invoice folder |
| `GST_MAX_UPLOAD_MB` | `15` | largest accepted file |
| `SECRET_KEY` | generated once in `data/secret.key` | session signing key |
| `TESSERACT_CMD` | empty | full path to the Tesseract program |
| `GST_LLM_EXTRACTION` | `0` | `1` turns on the optional LLM pass |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `GST_LLM_MODEL` | empty, OpenAI, `gpt-4o-mini` | optional LLM pass |

To add a staff member, use the Python shell from the project folder:

```bash
python -c "from app import auth, db; \
conn = db.connect(); \
auth.create_user(conn, 'ravi@firm.local', 'Ravi Kumar', 'Choose-a-long-password', False, [1, 2]); \
conn.commit(); conn.close()"
```

The last argument lists the client ids the person may open. Admin accounts
(`is_admin=True`) see every client. Client ids are listed on the Clients page URL
(`/invoices?client_id=1`).

## 10. Tests and checks

```bash
python -m pytest
python tools/accuracy_report.py
curl http://127.0.0.1:8000/healthz
```

The suite has 38 tests: GSTIN checksum, every rule with a failing case, CSV and
Tally XML structure (each voucher must balance to zero), and end-to-end HTTP flows
(upload, duplicate detection, field edit with audit entry, approval blocked and
overridden, export, staff isolation, rejected file type, hand entry).

`/healthz` returns JSON with the version, document and invoice counts, failed file
count and whether OCR is available. The server log prints each sign-in and each
request error.

## 11. Project layout

```
app/
  main.py         routes: login, dashboard, inbox, review, register, exports, audit
  db.py           SQLite schema, connection helpers, audit writer
  pipeline.py     ingest, extract, validate, edit, approve, reject
  extract.py      PDF text, OCR, field parser
  llm_extract.py  optional LLM pass with the same schema
  schema.py       strict field schema (pydantic)
  validate.py     16 GST rules and messages
  gstin.py        GSTIN format, check character, state codes
  exports.py      CSV, Tally XML, monthly register
  samples.py      synthetic invoice generator (PDF and JPEG)
  seed.py         sample workspace loader
  auth.py         password hashing, sessions, client access
  templates/      server-rendered HTML
  static/         stylesheet
tests/            38 pytest tests
tools/            accuracy report
samples/          150 synthetic invoices and manifest
docs/             extraction accuracy report, demo script
data/             created at first run: database, uploads, secret key
```

## 12. Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `ModuleNotFoundError: No module named 'fastapi'` | The virtual environment is not active, or `pip install -r requirements.txt` was not run. |
| Login says the email and password do not match | The sample data is not loaded. Run `python -m app.seed`. |
| "No text layer found and the OCR engine (Tesseract) is not installed" | The PDF is a scan. Install Tesseract, or upload the page as an image, or press *Enter fields by hand*. |
| "This PDF has no readable text layer" | Same as above; the PDF holds only pictures. |
| Port 8000 is busy | `python run.py --port 8080`. |
| Client list is empty | Your account has no clients. Sign in as an admin and check the Clients page. |
| "The client GSTIN format or check character is wrong" | The 15th character must be the checksum. Recheck the GSTIN; the app will not save an invalid one. |
| Database is locked | Two copies of the app are running on the same `data` folder. Close one. |
| Everything looks empty after a reset | `python -m app.seed` loads the sample clients and invoices again. |

## 13. Security notes

- Passwords are stored as PBKDF2-SHA256 hashes with a random salt, 240,000
  iterations. Sessions are signed cookies that expire after 8 hours.
- Every page and export checks that the signed-in user is allowed to see that
  client. Another client's invoice id returns "not found".
- Uploads are checked by extension and size, stored under a content hash name
  inside `data/uploads`, and never executed. Only PDF and image types are accepted.
- Approved invoices are locked, so the ledger export cannot change without a new
  audit entry.
- The app serves plain HTTP on the local machine. Do not expose it to the internet;
  for use across an office network put it behind a reverse proxy with HTTPS.

## 14. Limitations (read this)

- Extraction is tuned to the included sample layout and common label patterns.
  Unusual real invoices will need hand entry. There is no trained model.
- No Tally import was tested against a licensed TallyPrime installation here. The
  XML uses the standard `ENVELOPE` / `IMPORTDATA` / `VCHTYPE="Purchase"` structure,
  is well formed, and every voucher balances; a reviewer with TallyPrime should
  confirm the import on their company file before relying on it.
- Company or client GSTIN on the invoice (recipient) is printed in the document but
  not validated against the client record. The client is chosen at upload.
- Line items can be read but not edited in the browser; edit the invoice taxable
  value instead, or re-upload a corrected invoice.
- One SQLite database; designed for a handful of concurrent staff, not a large firm.

## 15. Exports in detail

**CSV** columns: Client, Client GSTIN, Supplier, Supplier GSTIN, Invoice No, Invoice
Date, Place of Supply, Taxable Value, CGST, SGST, IGST, Cess, Invoice Total, Status,
Approved By, Approved At.

**Tally XML** (`/exports/tally.xml`): one `TALLYMESSAGE` per approved invoice with
`VOUCHER VCHTYPE="Purchase" ACTION="Create"`, date in `YYYYMMDD`, voucher number,
party ledger name and GSTIN, then ledger entries: purchase and each tax ledger
debited, the supplier credited with the invoice total, so the voucher balances.

**Monthly purchase register** (`/register`): totals for the chosen period, a table
per month, a table per supplier GSTIN, and the invoice list.

## 16. Uninstall

Stop the server, then delete the project folder. Everything the app created is
inside `data/`; there is no registry entry, service or scheduled task.

## 17. Changelog

See `CHANGELOG.md`.
