# MarginPact MVP — Architecture & Database Schemas

Post-Signature Commercial Enforcement and Margin Recovery Operating System.

## Repository Structure
- `schema/postgres_schema.sql`: PostgreSQL 16 system-of-record schema with Row-Level Security (RLS), `pgvector` embeddings, deterministic compiled rules, and append-only audit vault.
- `schema/clickhouse_schema.sql`: ClickHouse high-volume telemetry table for ERP invoices, corporate card transactions, SSO login events, and usage meters.

## Quick Push to GitHub
```bash
git init
git add .
git commit -m "feat: add MarginPact MVP PostgreSQL and ClickHouse schemas"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
git push -u origin main
```
