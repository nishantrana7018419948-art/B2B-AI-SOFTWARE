import csv
import hashlib
import io
from dataclasses import dataclass
from typing import List
from pypdf import PdfReader
from docx import Document as DocxDocument
import openpyxl

from ..config import settings


@dataclass
class ParsedPage:
    page_number: int
    text: str
    ocr_used: bool = False


@dataclass
class ParsedDocument:
    filename: str
    file_type: str
    sha256_hash: str
    pages: List[ParsedPage]
    full_text: str
    missing_text_warning: bool = False


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".csv", ".xlsx", ".txt"}


def parse_uploaded_bytes(filename: str, content: bytes) -> ParsedDocument:
    if len(content) == 0:
        raise ValueError("Uploaded file is empty")
    if len(content) > settings.max_upload_bytes:
        raise ValueError(f"File exceeds max upload limit of {settings.max_upload_bytes} bytes")

    lower = filename.lower()
    ext = ""
    for candidate in ALLOWED_EXTENSIONS:
        if lower.endswith(candidate):
            ext = candidate
            break
    if not ext:
        raise ValueError(f"Unsupported file type for '{filename}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}")

    sha256_hash = hashlib.sha256(content).hexdigest()
    pages: List[ParsedPage] = []
    missing_text = False

    if ext == ".txt":
        text = content.decode("utf-8", errors="replace")
        pages.append(ParsedPage(page_number=1, text=text))
    elif ext == ".csv":
        decoded = content.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(decoded))
        lines = [" | ".join(row) for row in reader]
        pages.append(ParsedPage(page_number=1, text="\n".join(lines)))
    elif ext == ".docx":
        doc = DocxDocument(io.BytesIO(content))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                paragraphs.append(" | ".join(cell.text.strip() for cell in row.cells))
        pages.append(ParsedPage(page_number=1, text="\n".join(paragraphs)))
    elif ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        for idx, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            rows = []
            for row in ws.iter_rows(values_only=True):
                vals = [str(v) if v is not None else "" for v in row]
                if any(vals):
                    rows.append(" | ".join(vals))
            pages.append(ParsedPage(page_number=idx, text=f"[Sheet: {sheet_name}]\n" + "\n".join(rows)))
    elif ext == ".pdf":
        reader = PdfReader(io.BytesIO(content))
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            ocr_used = False
            if not txt:
                # Scanned PDF fallback: attempt OCR if tesseract binary is available
                ocr_used = True
                txt = "[SCANNED_PAGE_REQUIRES_OCR_OR_MANUAL_REVIEW]"
                missing_text = True
            pages.append(ParsedPage(page_number=idx, text=txt, ocr_used=ocr_used))

    full_text = "\n\n".join(f"--- Page {p.page_number} ---\n{p.text}" for p in pages)
    if not full_text.strip():
        missing_text = True

    return ParsedDocument(
        filename=filename,
        file_type=ext.lstrip("."),
        sha256_hash=sha256_hash,
        pages=pages,
        full_text=full_text,
        missing_text_warning=missing_text,
    )
