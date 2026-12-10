"""CSV/XLSX lead import. Never fabricates data: invalid fields are dropped with a
warning, rows without the minimum required fields fail with a reason, and
nothing is ever marked verified by an import."""
import csv
import io
import uuid
from dataclasses import dataclass, field

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.countries.registry import COUNTRIES, resolve_country
from app.models import ImportBatch
from app.services.audit import write_audit
from app.services.ingest import BusinessRecord, ingest_record

HEADER_ALIASES = {
    "name": ["name", "business name", "business_name", "company", "company name", "company_name"],
    "website": ["website", "url", "web", "site", "website url", "domain"],
    "phone": ["phone", "phone number", "telephone", "mobile", "contact number", "phone_number"],
    "email": ["email", "email address", "e-mail", "mail", "email_address"],
    "address": ["address", "street", "address line", "address_line", "street address"],
    "city": ["city", "town"],
    "state": ["state", "province", "state/province", "region", "state_province"],
    "postal_code": ["postal code", "postal_code", "zip", "zip code", "zipcode", "pincode", "pin code", "postcode"],
    "country": ["country", "country code", "country_code"],
    "industry": ["industry", "category", "business type", "type", "sector"],
    "description": ["description", "about", "notes"],
    "source_url": ["source url", "source_url", "listing url", "listing_url"],
}
_LOOKUP = {alias: canon for canon, aliases in HEADER_ALIASES.items() for alias in aliases}
MAX_ISSUES = 200


class ImportFileError(Exception):
    """The whole file is rejected; nothing is written."""


@dataclass
class ImportReport:
    batch_id: uuid.UUID
    total_rows: int = 0
    created: int = 0
    merged: int = 0
    failed: int = 0
    issues: list[dict] = field(default_factory=list)


def _canon_headers(headers: list[str]) -> list[str | None]:
    return [_LOOKUP.get((h or "").strip().lower()) for h in headers]


def parse_file(filename: str, content: bytes) -> list[dict]:
    s = get_settings()
    if len(content) > s.max_import_bytes:
        raise ImportFileError(f"File is larger than {s.max_import_bytes // 1_000_000} MB.")
    if not content.strip():
        raise ImportFileError("The file is empty.")
    lower = filename.lower()
    if lower.endswith(".xlsx"):
        rows = _parse_xlsx(content)
    elif lower.endswith((".csv", ".txt")):
        rows = _parse_csv(content)
    else:
        raise ImportFileError("Unsupported file type. Upload a .csv or .xlsx file.")
    if not rows:
        raise ImportFileError("No data rows found.")
    if len(rows) > s.max_import_rows:
        raise ImportFileError(f"Too many rows ({len(rows)}). The limit is {s.max_import_rows} per import.")
    return rows


def _rows_from_matrix(matrix: list[list[str]]) -> list[dict]:
    if not matrix:
        return []
    canon = _canon_headers(matrix[0])
    if "name" not in canon:
        raise ImportFileError(
            "Could not find a business name column. Add a header named 'name' or 'business name'.")
    out = []
    for raw in matrix[1:]:
        if not any((c or "").strip() for c in raw):
            continue
        row = {}
        for key, cell in zip(canon, raw):
            if key and (cell or "").strip():
                row.setdefault(key, cell.strip())
        out.append(row)
    return out


def _parse_csv(content: bytes) -> list[dict]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return _rows_from_matrix([list(r) for r in csv.reader(io.StringIO(text), dialect)])


def _parse_xlsx(content: bytes) -> list[dict]:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ImportFileError("Could not read the Excel file.") from exc
    ws = wb.worksheets[0]
    matrix = [["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)]
    return _rows_from_matrix(matrix)


def _split(value: str | None) -> list[str]:
    if not value:
        return []
    for sep in (";", "|", "/"):
        value = value.replace(sep, ",")
    return [p.strip() for p in value.split(",") if p.strip()]


def _issue(report: ImportReport, row_no: int, level: str, message: str) -> None:
    if len(report.issues) < MAX_ISSUES:
        report.issues.append({"row": row_no, "level": level, "message": message})


def import_rows(db: Session, *, org_id: uuid.UUID, user_id: uuid.UUID, filename: str, rows: list[dict],
                default_country: str | None, ip: str | None = None) -> ImportReport:
    default_cc = resolve_country(default_country) if default_country else None
    batch = ImportBatch(org_id=org_id, user_id=user_id, filename=filename[:300], total_rows=len(rows))
    db.add(batch)
    db.flush()
    report = ImportReport(batch_id=batch.id, total_rows=len(rows))

    for idx, row in enumerate(rows, start=2):  # row 1 is the header
        try:
            with db.begin_nested():
                outcome = _import_one(db, org_id, batch, row, idx, default_cc, filename, report)
        except IntegrityError:
            outcome = "failed"
            _issue(report, idx, "error", "Conflicted with an existing record; row skipped.")
        if outcome == "created":
            report.created += 1
        elif outcome == "merged":
            report.merged += 1
        else:
            report.failed += 1

    batch.created_count, batch.merged_count = report.created, report.merged
    batch.failed_count, batch.issues = report.failed, report.issues
    write_audit(db, org_id=org_id, user_id=user_id, action="leads.import", entity_type="import_batch",
                entity_id=batch.id, ip=ip,
                changes={"filename": filename, "total": report.total_rows, "created": report.created,
                         "merged": report.merged, "failed": report.failed})
    db.commit()
    return report


def _import_one(db: Session, org_id: uuid.UUID, batch: ImportBatch, row: dict, row_no: int,
                default_cc: str | None, filename: str, report: ImportReport) -> str:
    name = (row.get("name") or "").strip()
    if not name:
        _issue(report, row_no, "error", "Missing business name.")
        return "failed"
    cc = resolve_country(row.get("country")) if row.get("country") else default_cc
    if not cc or cc not in COUNTRIES:
        _issue(report, row_no, "error",
               "Country is missing or not supported. Add a country column or choose a default country.")
        return "failed"
    rec = BusinessRecord(
        name=name, country_code=cc, city=row.get("city"), state=row.get("state"),
        postal_code=row.get("postal_code"), address_line=row.get("address"), website=row.get("website"),
        phones=_split(row.get("phone")), emails=_split(row.get("email")), industry=row.get("industry"),
        description=row.get("description"), source_type="csv_import", source_name=filename,
        source_url=row.get("source_url"), reliability="user_provided", import_batch_id=batch.id,
        raw={k: str(v)[:500] for k, v in row.items()})
    result = ingest_record(db, org_id, rec)
    for w in result.warnings:
        _issue(report, row_no, "warning", w)
    if result.outcome == "failed":
        _issue(report, row_no, "error", result.error or "Row could not be imported.")
    return result.outcome
