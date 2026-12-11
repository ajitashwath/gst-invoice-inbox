# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-11

First release, submitted for the Cehpoint AI Engineering Intern practical project.

### Added

- Multi-client workspace: clients with GSTIN and state, one or more financial
  years per client, separate inbox and invoices per client.
- Login for staff with PBKDF2-SHA256 passwords and an 8 hour session; per-client
  access list so one client's staff cannot open another client's documents.
- Invoice inbox: single and bulk upload of PDF, PNG, JPG and TIFF, a watched
  folder per client, file type and 15 MB size checks, duplicate file detection by
  SHA-256.
- Extraction: PDF text layer parsing into a strict pydantic schema, Tesseract OCR
  for images when it is installed, clear hand-entry fallback when it is not, and
  reading of line items.
- Validation: 16 rules covering GSTIN format and mod-36 check character, state
  code against place of supply, CGST/SGST against IGST, tax split equality, total
  arithmetic, line totals, standard rates, rounding, duplicate invoice numbers per
  client-year, invoice date inside the financial year, HSN presence and negative
  amounts. Each failure has a plain-language message with the expected value.
- Review queue: original document beside editable fields, failed field highlight,
  rule explanations, approve, reject, override with a written reason, and the
  invoice audit trail on the same page.
- Exports: CSV of approved invoices, TallyPrime purchase voucher XML, monthly
  purchase register with totals per month and per supplier GSTIN.
- Audit log page for the whole firm, newest first.
- Processing dashboard with counts per client and per status, plus files that could
  not be read.
- `GET /healthz` status endpoint with version, counts and OCR availability.
- Synthetic sample set: 150 invoices (100 text PDFs, 50 photographed-style JPEGs),
  three clients, two financial years, 42 planted errors, plus `samples/manifest.json`.
- `tools/accuracy_report.py` field-level accuracy report on the sample PDFs
  (1200 of 1200 values correct, written to `docs/extraction_accuracy.md`).
- 38 automated tests: GSTIN maths, every validation rule, CSV and Tally XML
  structure and voucher balance, and end-to-end HTTP flows including staff
  isolation and blocked approval.
- One-command sample setup (`python -m app.seed`), README with install, use,
  configuration, troubleshooting and uninstall, and a demo script.

### Known limitations

- Extraction is rule-based on label patterns; unfamiliar invoice layouts need hand
  entry. No model is trained or fine-tuned.
- The Tally XML follows the standard import envelope and balances, but was not
  imported into a licensed TallyPrime company file in this environment.
- Line items are read-only in the review screen.
- Optional LLM extraction requires the user's own API key and is off by default.
