from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import __version__, auth, config, exports, gstin, pipeline
from .db import get_db, init_db
from .extract import ocr_available

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("gst-inbox")

app = FastAPI(title="GST Invoice Inbox", version=__version__)
app.add_middleware(SessionMiddleware, secret_key=config.session_secret(), same_site="lax", max_age=8 * 3600)
config.ensure_dirs()
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(config.TEMPLATE_DIR))
templates.env.filters["money"] = lambda value: f"{float(value or 0):,.2f}"


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    log.info("GST invoice inbox %s started, data folder %s", __version__, config.DATA_DIR)


def get_user(request: Request) -> sqlite3.Row | None:
    user_id = request.session.get("uid")
    if not user_id:
        return None
    with get_db() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def require_user(request: Request) -> sqlite3.Row:
    user = get_user(request)
    if user is None:
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise HTTPException(status_code=303, headers={"Location": f"/login?next={quote(target)}"})
    return user


def flash(request: Request, text: str, kind: str = "info") -> None:
    messages = request.session.setdefault("flash", [])
    messages.append({"text": text, "kind": kind})
    request.session["flash"] = messages


def render(request: Request, template: str, status_code: int = 200, **context) -> HTMLResponse:
    user = get_user(request)
    clients = []
    if user is not None:
        with get_db() as conn:
            clients = auth.visible_clients(conn, user)
    context.update(
        {
            "request": request,
            "user": user,
            "clients": clients,
            "flash_messages": request.session.pop("flash", []),
            "version": __version__,
            "ocr_ready": ocr_available(),
            "state_names": gstin.STATE_NAMES,
        }
    )
    return templates.TemplateResponse(request=request, name=template, context=context, status_code=status_code)


def load_client(conn: sqlite3.Connection, user: sqlite3.Row, client_id: int) -> sqlite3.Row:
    if not auth.can_access_client(conn, user, client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Client not found")
    return row


def load_invoice(conn: sqlite3.Connection, user: sqlite3.Row, invoice_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT i.*, d.filename, d.stored_path, d.kind, d.status AS document_status, d.error AS document_error,"
        " c.name AS client_name, c.gstin AS client_gstin, f.label AS fy_label"
        " FROM invoices i JOIN documents d ON d.id = i.document_id"
        " JOIN clients c ON c.id = i.client_id JOIN financial_years f ON f.id = i.fy_id"
        " WHERE i.id = ?",
        (invoice_id,),
    ).fetchone()
    if row is None or not auth.can_access_client(conn, user, row["client_id"]):
        raise HTTPException(status_code=404, detail="Invoice not found")
    return row


def load_document(conn: sqlite3.Connection, user: sqlite3.Row, document_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT d.*, c.name AS client_name, f.label AS fy_label FROM documents d"
        " JOIN clients c ON c.id = d.client_id JOIN financial_years f ON f.id = d.fy_id"
        " WHERE d.id = ?",
        (document_id,),
    ).fetchone()
    if row is None or not auth.can_access_client(conn, user, row["client_id"]):
        raise HTTPException(status_code=404, detail="Document not found")
    return row


def client_ids(conn: sqlite3.Connection, user: sqlite3.Row) -> list[int]:
    return auth.user_client_ids(conn, user)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    if get_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/dashboard"):
    if get_user(request) is not None:
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "login.html", next_url=next, status_code=200)


@app.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form("/dashboard"),
):
    with get_db() as conn:
        user = auth.authenticate(conn, email, password)
    if user is None:
        return render(
            request,
            "login.html",
            status_code=401,
            error="That email and password do not match an account.",
            email=email,
            next_url=next,
        )
    request.session["uid"] = int(user["id"])
    request.session.pop("flash", None)
    log.info("login: %s", user["email"])
    return RedirectResponse(next or "/dashboard", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        ids = client_ids(conn, user)
        summary = []
        for client in auth.visible_clients(conn, user):
            counts = {
                "review": conn.execute(
                    "SELECT COUNT(*) c FROM invoices WHERE client_id = ? AND status = 'needs_review'", (client["id"],)
                ).fetchone()["c"],
                "ready": conn.execute(
                    "SELECT COUNT(*) c FROM invoices WHERE client_id = ? AND status = 'ready'", (client["id"],)
                ).fetchone()["c"],
                "approved": conn.execute(
                    "SELECT COUNT(*) c FROM invoices WHERE client_id = ? AND status = 'approved'", (client["id"],)
                ).fetchone()["c"],
                "rejected": conn.execute(
                    "SELECT COUNT(*) c FROM invoices WHERE client_id = ? AND status = 'rejected'", (client["id"],)
                ).fetchone()["c"],
                "documents": conn.execute(
                    "SELECT COUNT(*) c FROM documents WHERE client_id = ?", (client["id"],)
                ).fetchone()["c"],
                "failed": conn.execute(
                    "SELECT COUNT(*) c FROM documents WHERE client_id = ? AND status = 'failed'", (client["id"],)
                ).fetchone()["c"],
            }
            summary.append({"client": client, "counts": counts})
        recent = []
        if ids:
            placeholders = ",".join("?" for _ in ids)
            recent = list(
                conn.execute(
                    f"SELECT i.*, c.name AS client_name FROM invoices i JOIN clients c ON c.id = i.client_id"
                    f" WHERE i.client_id IN ({placeholders}) ORDER BY i.id DESC LIMIT 8",
                    ids,
                )
            )
        failed = []
        if ids:
            placeholders = ",".join("?" for _ in ids)
            failed = list(
                conn.execute(
                    f"SELECT d.*, c.name AS client_name FROM documents d JOIN clients c ON c.id = d.client_id"
                    f" WHERE d.client_id IN ({placeholders}) AND d.status = 'failed' ORDER BY d.id DESC LIMIT 6",
                    ids,
                )
            )
        totals = {
            "invoices": sum(item["counts"][key] for item in summary for key in ("review", "ready", "approved", "rejected")),
            "review": sum(item["counts"]["review"] for item in summary),
            "ready": sum(item["counts"]["ready"] for item in summary),
            "approved": sum(item["counts"]["approved"] for item in summary),
            "pending_files": sum(item["counts"]["failed"] for item in summary),
        }
    return render(
        request,
        "dashboard.html",
        summary=summary,
        recent=recent,
        failed=failed,
        totals=totals,
    )


@app.get("/clients", response_class=HTMLResponse)
def clients_page(request: Request, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        rows = []
        for client in auth.visible_clients(conn, user):
            years = list(
                conn.execute(
                    "SELECT * FROM financial_years WHERE client_id = ? ORDER BY label", (client["id"],)
                )
            )
            rows.append({"client": client, "years": years})
    return render(request, "clients.html", rows=rows)


@app.post("/clients")
def create_client(
    request: Request,
    name: str = Form(...),
    gstin_value: str = Form(...),
    state_code: str = Form(""),
    fy_label: str = Form(...),
    user: sqlite3.Row = Depends(require_user),
):
    if not int(user["is_admin"]):
        raise HTTPException(status_code=403, detail="Only an admin can add clients")
    name = name.strip()
    gstin_value = gstin.normalize(gstin_value)
    state_code = state_code.strip() or (gstin.state_code(gstin_value) or "")
    fy_label = fy_label.strip()
    if not name:
        flash(request, "Give the client a name.", "error")
        return RedirectResponse("/clients", status_code=303)
    if not gstin.checksum_ok(gstin_value):
        flash(request, "The client GSTIN format or check character is wrong. Nothing was saved.", "error")
        return RedirectResponse("/clients", status_code=303)
    if state_code != gstin.state_code(gstin_value):
        flash(request, "The state code must match the first two digits of the GSTIN.", "error")
        return RedirectResponse("/clients", status_code=303)
    start, end = financial_year_dates(fy_label)
    if not start:
        flash(request, "The financial year must look like 2026-27.", "error")
        return RedirectResponse("/clients", status_code=303)
    with get_db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM clients WHERE UPPER(name) = ?", (name.upper(),)
        ).fetchone()
        if exists:
            flash(request, "A client with this name already exists.", "error")
            return RedirectResponse("/clients", status_code=303)
        cursor = conn.execute(
            "INSERT INTO clients (name, gstin, state_code, created_at) VALUES (?, ?, ?, datetime('now'))",
            (name, gstin_value, state_code),
        )
        client_id = int(cursor.lastrowid)
        conn.execute(
            "INSERT INTO financial_years (client_id, label, start_date, end_date) VALUES (?, ?, ?, ?)",
            (client_id, fy_label, start, end),
        )
        from .db import write_audit

        write_audit(conn, int(user["id"]), "client", client_id, "created", "name", "", name)
    flash(request, f"Client '{name}' added with financial year {fy_label}.", "success")
    return RedirectResponse("/clients", status_code=303)


def financial_year_dates(label: str) -> tuple[str, str] | tuple[None, None]:
    import re

    match = re.match(r"^(\d{4})-(\d{2})$", label.strip())
    if not match:
        return None, None
    start_year = int(match.group(1))
    if int(match.group(2)) != (start_year + 1) % 100:
        return None, None
    return f"{start_year}-04-01", f"{start_year + 1}-03-31"


@app.post("/clients/{client_id}/years")
def add_financial_year(
    client_id: int,
    request: Request,
    fy_label: str = Form(...),
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        client = load_client(conn, user, client_id)
        start, end = financial_year_dates(fy_label)
        if not start:
            flash(request, "The financial year must look like 2026-27.", "error")
            return RedirectResponse("/clients", status_code=303)
        try:
            conn.execute(
                "INSERT INTO financial_years (client_id, label, start_date, end_date) VALUES (?, ?, ?, ?)",
                (client["id"], fy_label.strip(), start, end),
            )
        except sqlite3.IntegrityError:
            flash(request, f"{fy_label} already exists for {client['name']}.", "error")
            return RedirectResponse("/clients", status_code=303)
    flash(request, f"Added {fy_label} for {client['name']}.", "success")
    return RedirectResponse("/clients", status_code=303)


@app.get("/upload", response_class=HTMLResponse)
def upload_page(request: Request, client_id: int | None = None, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        visible = auth.visible_clients(conn, user)
        selected = None
        if client_id is not None:
            selected = load_client(conn, user, client_id)
        elif visible:
            selected = visible[0]
        years = []
        recent = []
        if selected is not None:
            years = list(
                conn.execute(
                    "SELECT * FROM financial_years WHERE client_id = ? ORDER BY label DESC", (selected["id"],)
                )
            )
            recent = list(
                conn.execute(
                    "SELECT d.*, i.id AS invoice_id, i.status AS invoice_status FROM documents d"
                    " LEFT JOIN invoices i ON i.document_id = d.id"
                    " WHERE d.client_id = ? ORDER BY d.id DESC LIMIT 15",
                    (selected["id"],),
                )
            )
    inbox_dir = config.DATA_DIR / "inbox" / str(selected["id"]) if selected else None
    return render(
        request,
        "upload.html",
        selected=selected,
        years=years,
        recent=recent,
        inbox_path=str(inbox_dir) if inbox_dir else "",
        max_mb=config.MAX_UPLOAD_MB,
    )


def _ingest_files(conn, user, client, fy_id: int, files: list[tuple[str, bytes]]) -> list[str]:
    notes: list[str] = []
    seen = set()
    existing = {
        row["sha256"]
        for row in conn.execute("SELECT sha256 FROM documents WHERE client_id = ?", (client["id"],))
    }
    for filename, data in files:
        suffix = Path(filename).suffix.lower()
        if suffix not in config.ALLOWED_SUFFIXES:
            notes.append(f"{filename}: skipped, file type {suffix or '(none)'} is not allowed.")
            continue
        if len(data) > config.MAX_UPLOAD_BYTES:
            notes.append(f"{filename}: skipped, larger than {config.MAX_UPLOAD_MB} MB.")
            continue
        if not data:
            notes.append(f"{filename}: skipped, the file is empty.")
            continue
        import hashlib

        digest = hashlib.sha256(data).hexdigest()
        if digest in seen or digest in existing:
            notes.append(f"{filename}: the same file was already uploaded for this client; processed anyway.")
        seen.add(digest)
        document_id = pipeline.create_document(conn, int(client["id"]), fy_id, filename, data, int(user["id"]))
        outcome = pipeline.process_document(conn, document_id, int(user["id"]))
        notes.append(f"{filename}: {outcome['message']}")
    return notes


@app.post("/upload")
async def upload_submit(
    request: Request,
    client_id: int = Form(...),
    fy_id: int = Form(...),
    files: list[UploadFile] = File(default=[]),
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        client = load_client(conn, user, client_id)
        fy = conn.execute(
            "SELECT * FROM financial_years WHERE id = ? AND client_id = ?", (fy_id, client_id)
        ).fetchone()
        if fy is None:
            flash(request, "Choose a financial year that belongs to this client.", "error")
            return RedirectResponse(f"/upload?client_id={client_id}", status_code=303)
        payload: list[tuple[str, bytes]] = []
        for upload in files:
            if not upload.filename:
                continue
            payload.append((upload.filename, await upload.read()))
        if not payload:
            flash(request, "Choose at least one PDF or image to upload.", "error")
            return RedirectResponse(f"/upload?client_id={client_id}", status_code=303)
        notes = _ingest_files(conn, user, client, int(fy["id"]), payload)
    ok = sum(1 for note in notes if "error" not in note.lower() and "skipped" not in note.lower())
    flash(request, f"{ok} of {len(notes)} file(s) processed.", "success" if ok else "error")
    for note in notes:
        flash(request, note, "info")
    return RedirectResponse(f"/upload?client_id={client_id}", status_code=303)


@app.post("/upload/watched")
def upload_from_folder(
    request: Request,
    client_id: int = Form(...),
    fy_id: int = Form(...),
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        client = load_client(conn, user, client_id)
        fy = conn.execute(
            "SELECT * FROM financial_years WHERE id = ? AND client_id = ?", (fy_id, client_id)
        ).fetchone()
        if fy is None:
            flash(request, "Choose a financial year that belongs to this client.", "error")
            return RedirectResponse(f"/upload?client_id={client_id}", status_code=303)
        folder = config.DATA_DIR / "inbox" / str(client["id"])
        folder.mkdir(parents=True, exist_ok=True)
        files = sorted(
            path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in config.ALLOWED_SUFFIXES
        )
        if not files:
            flash(request, f"No new files in {folder}.", "info")
            return RedirectResponse(f"/upload?client_id={client_id}", status_code=303)
        payload = [(path.name, path.read_bytes()) for path in files]
        notes = _ingest_files(conn, user, client, int(fy["id"]), payload)
        for path in files:
            path.unlink(missing_ok=True)
    ok = sum(1 for note in notes if "skipped" not in note.lower() and "error" not in note.lower())
    flash(request, f"Watched folder: {ok} of {len(notes)} file(s) processed.", "success" if ok else "error")
    for note in notes:
        flash(request, note, "info")
    return RedirectResponse(f"/upload?client_id={client_id}", status_code=303)


@app.get("/invoices", response_class=HTMLResponse)
def invoice_list(
    request: Request,
    client_id: int | None = None,
    status: str = "",
    q: str = "",
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        ids = client_ids(conn, user)
        rows = []
        if ids:
            placeholders = ",".join("?" for _ in ids)
            query = (
                "SELECT i.*, c.name AS client_name, f.label AS fy_label FROM invoices i"
                " JOIN clients c ON c.id = i.client_id JOIN financial_years f ON f.id = i.fy_id"
                f" WHERE i.client_id IN ({placeholders})"
            )
            params: list[object] = list(ids)
            if client_id:
                load_client(conn, user, client_id)
                query += " AND i.client_id = ?"
                params.append(client_id)
            if status:
                query += " AND i.status = ?"
                params.append(status)
            if q.strip():
                query += (
                    " AND (i.supplier_name LIKE ? OR i.invoice_number LIKE ? OR i.supplier_gstin LIKE ?)"
                )
                needle = f"%{q.strip()}%"
                params.extend([needle, needle, needle])
            query += " ORDER BY i.id DESC LIMIT 300"
            rows = list(conn.execute(query, params))
        error_counts = {}
        if rows:
            invoice_ids = [row["id"] for row in rows]
            marks = ",".join("?" for _ in invoice_ids)
            for entry in conn.execute(
                f"SELECT invoice_id, COUNT(*) c FROM validation_results"
                f" WHERE passed = 0 AND severity = 'error' AND invoice_id IN ({marks}) GROUP BY invoice_id",
                invoice_ids,
            ):
                error_counts[entry["invoice_id"]] = entry["c"]
    return render(
        request,
        "invoices.html",
        rows=rows,
        error_counts=error_counts,
        selected_client=client_id,
        status=status,
        query=q,
    )


@app.get("/invoices/{invoice_id}/review", response_class=HTMLResponse)
def review_page(request: Request, invoice_id: int, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        invoice = load_invoice(conn, user, invoice_id)
        results = list(
            conn.execute(
                "SELECT * FROM validation_results WHERE invoice_id = ? ORDER BY rule_code", (invoice_id,)
            )
        )
        items = list(conn.execute("SELECT * FROM line_items WHERE invoice_id = ? ORDER BY position", (invoice_id,)))
        history = list(
            conn.execute(
                "SELECT a.*, u.name AS user_name FROM audit_log a LEFT JOIN users u ON u.id = a.user_id"
                " WHERE a.entity = 'invoice' AND a.entity_id = ? ORDER BY a.id DESC LIMIT 20",
                (invoice_id,),
            )
        )
        open_errors = [row for row in results if not row["passed"] and row["severity"] == "error"]
        open_warnings = [row for row in results if not row["passed"] and row["severity"] == "warning"]
    return render(
        request,
        "review.html",
        invoice=invoice,
        results=results,
        items=items,
        history=history,
        open_errors=open_errors,
        open_warnings=open_warnings,
    )


@app.post("/invoices/{invoice_id}/review")
async def review_save(request: Request, invoice_id: int, user: sqlite3.Row = Depends(require_user)):
    form = {key: value for key, value in (await request.form()).items() if isinstance(value, str)}
    with get_db() as conn:
        invoice = load_invoice(conn, user, invoice_id)
        if invoice["status"] == "approved":
            flash(request, "Approved invoices are locked. Reject or re-upload to change one.", "error")
            return RedirectResponse(f"/invoices/{invoice_id}/review", status_code=303)
        try:
            changes = pipeline.update_invoice(conn, invoice_id, int(user["id"]), form)
        except ValueError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse(f"/invoices/{invoice_id}/review", status_code=303)
        results = pipeline.run_validation(conn, invoice_id)
        errors, warnings = pipeline.summarize(results)
    if changes:
        flash(request, f"Saved {len(changes)} change(s). Now {errors} error(s) and {warnings} warning(s).", "success")
    else:
        flash(request, "No fields changed.", "info")
    return RedirectResponse(f"/invoices/{invoice_id}/review", status_code=303)


@app.post("/invoices/{invoice_id}/approve")
def approve(
    request: Request,
    invoice_id: int,
    override_note: str = Form(""),
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        load_invoice(conn, user, invoice_id)
        ok, message = pipeline.approve_invoice(conn, invoice_id, int(user["id"]), override_note)
    flash(request, message, "success" if ok else "error")
    return RedirectResponse(f"/invoices/{invoice_id}/review", status_code=303)


@app.post("/invoices/{invoice_id}/reject")
def reject(
    request: Request,
    invoice_id: int,
    reason: str = Form(""),
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        load_invoice(conn, user, invoice_id)
        ok, message = pipeline.reject_invoice(conn, invoice_id, int(user["id"]), reason)
    flash(request, message, "success" if ok else "error")
    return RedirectResponse(f"/invoices/{invoice_id}/review", status_code=303)


@app.get("/documents/{document_id}/file")
def document_file(document_id: int, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        document = load_document(conn, user, document_id)
    path = Path(document["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="The stored file is missing")
    media = "application/pdf" if path.suffix.lower() == ".pdf" else "image/jpeg"
    if path.suffix.lower() in {".png"}:
        media = "image/png"
    return FileResponse(path, media_type=media, headers={"Content-Disposition": f'inline; filename="{document["filename"]}"'})


@app.get("/documents/{document_id}/manual", response_class=HTMLResponse)
def manual_entry_page(request: Request, document_id: int, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        document = load_document(conn, user, document_id)
        invoice = conn.execute("SELECT * FROM invoices WHERE document_id = ?", (document_id,)).fetchone()
    return render(request, "manual.html", document=document, invoice=invoice)


@app.post("/documents/{document_id}/manual")
async def manual_entry_save(request: Request, document_id: int, user: sqlite3.Row = Depends(require_user)):
    form = await request.form()
    values = {key: (value if isinstance(value, str) else "") for key, value in form.items()}
    with get_db() as conn:
        document = load_document(conn, user, document_id)
        try:
            invoice_id = pipeline.save_manual_entry(conn, document_id, int(user["id"]), values)
        except ValueError as exc:
            flash(request, f"Could not save: {exc}", "error")
            return RedirectResponse(f"/documents/{document_id}/manual", status_code=303)
        results = pipeline.run_validation(conn, invoice_id)
        errors, warnings = pipeline.summarize(results)
    flash(request, f"Fields saved by hand. {errors} error(s), {warnings} warning(s).", "success")
    return RedirectResponse(f"/invoices/{invoice_id}/review", status_code=303)


@app.post("/documents/{document_id}/reprocess")
def reprocess(request: Request, document_id: int, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        load_document(conn, user, document_id)
        outcome = pipeline.process_document(conn, document_id, int(user["id"]))
    flash(request, outcome["message"], "success" if outcome["ok"] else "error")
    return RedirectResponse(f"/documents/{document_id}/manual", status_code=303)


@app.get("/register", response_class=HTMLResponse)
def register_page(
    request: Request,
    client_id: int | None = None,
    fy_id: int | None = None,
    month: str = "",
    status: str = "approved",
    user: sqlite3.Row = Depends(require_user),
):
    with get_db() as conn:
        visible = auth.visible_clients(conn, user)
        selected = None
        if client_id is not None:
            selected = load_client(conn, user, client_id)
        elif visible:
            selected = visible[0]
        years = []
        data = None
        selected_fy = None
        if selected is not None:
            years = list(
                conn.execute(
                    "SELECT * FROM financial_years WHERE client_id = ? ORDER BY label DESC", (selected["id"],)
                )
            )
            if fy_id is not None:
                selected_fy = next((row for row in years if row["id"] == fy_id), None)
            elif years:
                selected_fy = years[0]
            if selected_fy is not None:
                data = exports.purchase_register(conn, int(selected["id"]), int(selected_fy["id"]), month, status)
    return render(
        request,
        "register.html",
        selected=selected,
        years=years,
        selected_fy=selected_fy,
        data=data,
        month=month,
        status=status,
    )


def _export_context(request: Request, user: sqlite3.Row, client_id: int, fy_id: int, month: str):
    with get_db() as conn:
        client = load_client(conn, user, client_id)
        fy = conn.execute("SELECT * FROM financial_years WHERE id = ? AND client_id = ?", (fy_id, client_id)).fetchone()
        if fy is None:
            raise HTTPException(status_code=404, detail="Financial year not found")
        rows = exports.fetch_approved(conn, client_id, fy_id, month)
    return client, fy, rows


@app.get("/exports/csv")
def export_csv(
    request: Request,
    client_id: int,
    fy_id: int,
    month: str = "",
    user: sqlite3.Row = Depends(require_user),
):
    client, fy, rows = _export_context(request, user, client_id, fy_id, month)
    if not rows:
        flash(request, "No approved invoices for this selection, so nothing was exported.", "error")
        return RedirectResponse(f"/register?client_id={client_id}&fy_id={fy_id}", status_code=303)
    body = exports.invoices_to_csv(rows)
    filename = f"purchase-invoices-{client['name'].replace(' ', '-').lower()}-{fy['label']}{'-' + month if month else ''}.csv"
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/exports/tally.xml")
def export_tally(
    request: Request,
    client_id: int,
    fy_id: int,
    month: str = "",
    user: sqlite3.Row = Depends(require_user),
):
    client, fy, rows = _export_context(request, user, client_id, fy_id, month)
    if not rows:
        flash(request, "No approved invoices for this selection, so nothing was exported.", "error")
        return RedirectResponse(f"/register?client_id={client_id}&fy_id={fy_id}", status_code=303)
    body = exports.invoices_to_tally_xml(rows, client["name"])
    filename = f"tally-purchase-{client['name'].replace(' ', '-').lower()}-{fy['label']}{'-' + month if month else ''}.xml"
    return Response(
        content=body,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request, user: sqlite3.Row = Depends(require_user)):
    with get_db() as conn:
        ids = client_ids(conn, user)
        entries = []
        if ids:
            marks = ",".join("?" for _ in ids)
            entries = list(
                conn.execute(
                    "SELECT a.*, u.name AS user_name, COALESCE(ic.name, dc.name) AS client_name"
                    " FROM audit_log a"
                    " LEFT JOIN users u ON u.id = a.user_id"
                    " LEFT JOIN invoices i ON a.entity = 'invoice' AND i.id = a.entity_id"
                    " LEFT JOIN documents d ON a.entity = 'document' AND d.id = a.entity_id"
                    " LEFT JOIN clients ic ON ic.id = i.client_id"
                    " LEFT JOIN clients dc ON dc.id = d.client_id"
                    f" WHERE (i.client_id IN ({marks}) OR d.client_id IN ({marks})"
                    "        OR (a.entity = 'client' AND a.entity_id IN (" + marks + ")))"
                    " ORDER BY a.id DESC LIMIT 200",
                    ids + ids + ids,
                )
            )
    return render(request, "audit.html", entries=entries)


@app.get("/healthz")
def healthz():
    with get_db() as conn:
        invoices = conn.execute("SELECT COUNT(*) c FROM invoices").fetchone()["c"]
        documents = conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"]
        failed = conn.execute("SELECT COUNT(*) c FROM documents WHERE status = 'failed'").fetchone()["c"]
    return JSONResponse(
        {
            "status": "ok",
            "version": __version__,
            "database": str(config.db_path().name),
            "documents": documents,
            "invoices": invoices,
            "failed_documents": failed,
            "ocr_available": ocr_available(),
        }
    )
