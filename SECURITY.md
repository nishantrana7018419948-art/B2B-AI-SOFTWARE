# Security & AI Governance

- **Tenant Isolation:** PostgreSQL 16 Row-Level Security (`tenant_id`) in `schema/postgres_schema.sql` and explicit `tenant_id` scoping in all SQLite/API queries.
- **Financial Precision:** Binary `float` is explicitly rejected (`TypeError`) in `backend/app/rules/engine.py`; all monetary math uses `decimal.Decimal` (`ROUND_HALF_UP`).
- **Append-Only Audit Vault:** Enforced at the database trigger level (`BEFORE UPDATE OR DELETE` raises an error) and chained via SHA-256 (`backend/app/audit/logger.py`).
- **AI Governance:** Low-confidence (`<0.90`) or ambiguous clauses enter `PENDING_REVIEW`; AI never executes autonomous payments or alters accounting records without human approval.
- **Compliance Note:** MarginPact AI does not claim SOC 2, ISO 27001, or GDPR certification without independent third-party audit validation.
