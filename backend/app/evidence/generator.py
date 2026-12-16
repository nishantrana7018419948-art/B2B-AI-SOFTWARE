import csv
import io
import json
from typing import Any, Dict
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas


def generate_evidence_csv(case_row: Dict[str, Any]) -> str:
    packet = json.loads(case_row["evidence_packet"]) if isinstance(case_row["evidence_packet"], str) else case_row["evidence_packet"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "case_id", "status", "discrepancy_type", "currency",
        "expected_amount", "actual_amount", "variance_amount", "recovered_amount",
        "document_reference", "document_sha256", "contract_clause", "invoice_number"
    ])
    writer.writerow([
        case_row["id"],
        case_row["status"],
        case_row["discrepancy_type"],
        case_row["currency"],
        case_row["expected_amount"],
        case_row["actual_amount"],
        case_row["variance_amount"],
        case_row["recovered_amount"],
        packet.get("document_reference", ""),
        packet.get("document_sha256", ""),
        packet.get("contract_clause", ""),
        packet.get("invoice_number", ""),
    ])
    return buf.getvalue()


def generate_evidence_pdf(case_row: Dict[str, Any]) -> bytes:
    packet = json.loads(case_row["evidence_packet"]) if isinstance(case_row["evidence_packet"], str) else case_row["evidence_packet"]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=LETTER)
    width, height = LETTER
    y = height - 50

    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, y, "MarginPact AI — Verifiable Financial Evidence Packet")
    y -= 24
    c.setFont("Helvetica", 10)
    lines = [
        f"Case ID: {case_row['id']}   |   Status: {case_row['status']}",
        f"Discrepancy Type: {case_row['discrepancy_type']}   |   Currency: {case_row['currency']}",
        f"Expected Charge: {case_row['expected_amount']} {case_row['currency']}",
        f"Actual Charge:   {case_row['actual_amount']} {case_row['currency']}",
        f"Variance (Overcharge / Leakage): {case_row['variance_amount']} {case_row['currency']}",
        f"Confirmed Recovered: {case_row['recovered_amount']} {case_row['currency']}",
        "",
        f"Source Document: {packet.get('document_reference', 'N/A')}",
        f"Document SHA-256: {packet.get('document_sha256', 'N/A')}",
        f"Contract Clause (Page {packet.get('clause_page', 'N/A')}): {packet.get('contract_clause', 'N/A')[:100]}",
        f"Invoice Number: {packet.get('invoice_number', 'N/A')}",
        "",
        "Reproducible Deterministic Calculation Steps:",
    ]
    eval_data = packet.get("evaluation", {})
    for step in eval_data.get("calculation_steps", []):
        lines.append(f"  - {step}")

    for ln in lines:
        if y < 60:
            c.showPage()
            y = height - 50
            c.setFont("Helvetica", 10)
        c.drawString(50, y, ln)
        y -= 16

    c.save()
    return buf.getvalue()
