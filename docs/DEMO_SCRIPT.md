# Demo script (2 to 5 minutes)

Record this after a clean install. Keep the terminal and the browser visible.
Do not cut out slow parts; the reviewers want to see the real app.

**0:00 - 0:20 Install**

Show the terminal in the project folder:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m app.seed
python run.py
```

Say: "Setup loads three sample clients, 100 text PDFs and 42 planted errors."

**0:20 - 0:50 Sign in and dashboard**

Sign in as `admin@firm.local`. Point at the counts: need review, ready, approved,
files with no data. Say: "Errors block approval; warnings do not."

**0:50 - 1:20 Upload a new invoice**

Open Inbox, choose Sharma Textiles, financial year 2025-26, upload
`samples/pdf/INV-0001.pdf`. Show the new row and its status.

**1:20 - 2:20 Review a doubtful invoice**

Open Invoices, filter by `needs review`, open a GSTIN error invoice
(e.g. one with R02 in the rule list). Point at the document on the left and the
red field on the right. Read the message: it names the correct check character.
Fix the GSTIN, press *Save changes and check again*, show the error disappear.

**2:20 - 3:00 Review a wrong total**

Open an invoice with an R10 error. Show the message with the arithmetic. Correct
the total, save, and approve.

**3:00 - 3:40 Duplicate and place of supply**

Filter by `needs review` and open a duplicate invoice: the message names the
invoice it repeats. Open an invoice where place of supply and tax do not agree and
read that message.

**3:40 - 4:20 Export**

Approve a second invoice, then open Register. Show monthly totals and totals by
supplier GSTIN. Download the CSV, open it in a spreadsheet. Download the Tally XML
and open it in a text editor or browser to show `VOUCHER VCHTYPE="Purchase"`.

**4:20 - 4:50 Audit and isolation**

Open Audit log: show your edits, the approval and the override reason.
Sign out, sign in as `meera@firm.local` and show that Sharma Textiles is not there.
Open `/invoices/1/review` in the address bar and show the "not found" page.

**4:50 - 5:00 Health and tests**

Open `http://127.0.0.1:8000/healthz` and then run `python -m pytest` in the
terminal. Show 38 tests passing.

Paste the video link into the Google Drive folder together with the release zip.
