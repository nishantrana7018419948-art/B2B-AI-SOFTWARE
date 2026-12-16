# Known Limitations

1. **Offline Sandbox Environment:** Live PostgreSQL 16, ClickHouse, Redis/Celery, and external LLM APIs (OpenAI/Gemini/Anthropic) were not executed live in the offline build sandbox; local verification uses SQLite and `offline_deterministic` extraction.
2. **OCR Binary Dependency:** `pytesseract` requires the system `tesseract` binary for scanned image-only PDFs; pages without selectable text are flagged for manual review (`missing_text_warning=True`).
3. **ERP Connectors:** TallyPrime, Zoho Books, QuickBooks, NetSuite, SAP, and Stripe are documented interfaces (`SANDBOX_FIXTURE_ONLY`) pending live OAuth/API credentials.
4. **Frontend Build:** Next.js source files are provided, but `npm install` and Playwright UI tests require an environment with npm registry access.
