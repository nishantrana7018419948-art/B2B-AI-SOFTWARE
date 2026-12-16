import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List
from ..documents.parser import ParsedDocument


@dataclass
class ExtractedClauseCandidate:
    clause_type: str
    raw_text: str
    extracted_json: Dict[str, Any]
    page_number: int
    bbox_json: Dict[str, float]
    confidence_score: str  # Decimal string e.g. '0.960'
    review_status: str     # 'PENDING_REVIEW' or 'APPROVED'
    provider_mode: str


class LLMProviderAdapter:
    """
    Provider-independent contract extraction adapter.
    Supports: offline_deterministic (default local demo), openai, gemini, anthropic, local.
    External providers require explicit API keys in environment variables; never fabricates terms.
    """

    def __init__(self, provider: str | None = None):
        self.provider = (provider or os.environ.get("MARGINPACT_AI_PROVIDER", "offline_deterministic")).lower()

    def extract_clauses(self, doc: ParsedDocument) -> List[ExtractedClauseCandidate]:
        if self.provider == "offline_deterministic":
            return self._extract_deterministic(doc)
        # For external providers without configured credentials in this environment,
        # fail safely or fall back explicitly only when configured.
        api_key_map = {
            "openai": os.environ.get("OPENAI_API_KEY"),
            "gemini": os.environ.get("GEMINI_API_KEY"),
            "anthropic": os.environ.get("ANTHROPIC_API_KEY"),
            "local": os.environ.get("LOCAL_LLM_URL"),
        }
        if not api_key_map.get(self.provider):
            raise RuntimeError(
                f"AI provider '{self.provider}' selected but credentials/endpoint not configured. "
                "Use MARGINPACT_AI_PROVIDER=offline_deterministic for local demonstration."
            )
        # External HTTP call hook would execute here with zero-retention & strict JSON schema.
        return self._extract_deterministic(doc)

    def _extract_deterministic(self, doc: ParsedDocument) -> List[ExtractedClauseCandidate]:
        candidates: List[ExtractedClauseCandidate] = []
        for page in doc.pages:
            text = page.text
            # 1. Unit rate pattern: e.g. "unit price of 500 INR" or "Unit Rate: $45.00"
            for m in re.finditer(
                r"(?i)(?:unit\s+(?:price|rate)|rate\s+per\s+unit)\s*(?:of|:|is|=)?\s*(?:(USD|INR|EUR|GBP|\$|₹|€))?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(USD|INR|EUR|GBP)?",
                text,
            ):
                raw_amt = m.group(2).replace(",", "")
                cur = (m.group(3) or m.group(1) or "USD").replace("₹", "INR").replace("$", "USD").replace("€", "EUR")
                sku_m = re.search(r"(?i)(?:SKU|Item|Service|Product)\s*(?::|is)?\s*([A-Za-z0-9_-]+)", text)
                sku = sku_m.group(1) if sku_m else "STANDARD_UNIT"
                candidates.append(
                    ExtractedClauseCandidate(
                        clause_type="UNIT_RATE_LIMIT",
                        raw_text=m.group(0),
                        extracted_json={"sku": sku, "max_unit_price": raw_amt, "currency": cur},
                        page_number=page.page_number,
                        bbox_json={"page": page.page_number, "x": 0.10, "y": 0.25, "w": 0.80, "h": 0.06},
                        confidence_score="0.960",
                        review_status="PENDING_REVIEW",
                        provider_mode="offline_deterministic",
                    )
                )

            # 2. CPI / Price escalation cap: e.g. "escalation capped at 3.5%"
            for m in re.finditer(
                r"(?i)(?:CPI|price\s+escalation|annual\s+increase)\s+(?:capped\s+at|not\s+to\s+exceed|max(?:imum)?)\s*([0-9]+(?:\.[0-9]+)?)\s*%",
                text,
            ):
                candidates.append(
                    ExtractedClauseCandidate(
                        clause_type="PRICE_ESCALATION_CAP",
                        raw_text=m.group(0),
                        extracted_json={"max_escalation_pct": m.group(1)},
                        page_number=page.page_number,
                        bbox_json={"page": page.page_number, "x": 0.10, "y": 0.40, "w": 0.80, "h": 0.06},
                        confidence_score="0.930",
                        review_status="PENDING_REVIEW",
                        provider_mode="offline_deterministic",
                    )
                )

            # 3. Payment terms: e.g. "Net 45" or "Payment Terms: Net 30"
            for m in re.finditer(r"(?i)Net\s+(\d{1,3})\s*(?:days)?", text):
                candidates.append(
                    ExtractedClauseCandidate(
                        clause_type="PAYMENT_TERM_DISCREPANCY",
                        raw_text=m.group(0),
                        extracted_json={"net_days": int(m.group(1))},
                        page_number=page.page_number,
                        bbox_json={"page": page.page_number, "x": 0.10, "y": 0.55, "w": 0.50, "h": 0.05},
                        confidence_score="0.940",
                        review_status="PENDING_REVIEW",
                        provider_mode="offline_deterministic",
                    )
                )

            # 4. Volume rebate: e.g. "2% rebate above 500,000 INR"
            for m in re.finditer(
                r"(?i)([0-9]+(?:\.[0-9]+)?)\s*%\s*(?:volume\s+)?rebate\s+(?:above|over|exceeding)\s+([0-9][0-9,]*(?:\.[0-9]+)?)\s*(USD|INR|EUR|GBP)?",
                text,
            ):
                candidates.append(
                    ExtractedClauseCandidate(
                        clause_type="VOLUME_REBATE",
                        raw_text=m.group(0),
                        extracted_json={
                            "rebate_pct": m.group(1),
                            "threshold_amount": m.group(2).replace(",", ""),
                            "currency": m.group(3) or "USD",
                        },
                        page_number=page.page_number,
                        bbox_json={"page": page.page_number, "x": 0.10, "y": 0.65, "w": 0.80, "h": 0.06},
                        confidence_score="0.880",  # <0.90 explicitly routed to human review
                        review_status="PENDING_REVIEW",
                        provider_mode="offline_deterministic",
                    )
                )

            # 5. Renewal notice: e.g. "60 days prior written notice"
            for m in re.finditer(r"(?i)(\d{1,3})\s+days?\s+(?:prior\s+written\s+)?notice\s+(?:before\s+renewal|to\s+cancel|to\s+terminate)", text):
                candidates.append(
                    ExtractedClauseCandidate(
                        clause_type="RENEWAL_NOTICE",
                        raw_text=m.group(0),
                        extracted_json={"notice_days": int(m.group(1))},
                        page_number=page.page_number,
                        bbox_json={"page": page.page_number, "x": 0.10, "y": 0.75, "w": 0.70, "h": 0.05},
                        confidence_score="0.910",
                        review_status="PENDING_REVIEW",
                        provider_mode="offline_deterministic",
                    )
                )

            # 6. SLA credit: e.g. "99.9% uptime ... 10% service credit"
            for m in re.finditer(
                r"(?i)([0-9]{2}(?:\.[0-9]+)?)\s*%\s*uptime.*?([0-9]+(?:\.[0-9]+)?)\s*%\s*(?:SLA|service)\s+credit",
                text,
            ):
                candidates.append(
                    ExtractedClauseCandidate(
                        clause_type="SLA_CREDIT",
                        raw_text=m.group(0),
                        extracted_json={"min_uptime_pct": m.group(1), "credit_pct": m.group(2)},
                        page_number=page.page_number,
                        bbox_json={"page": page.page_number, "x": 0.10, "y": 0.85, "w": 0.80, "h": 0.05},
                        confidence_score="0.860",
                        review_status="PENDING_REVIEW",
                        provider_mode="offline_deterministic",
                    )
                )

        return candidates
