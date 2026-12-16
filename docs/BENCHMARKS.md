# Performance Benchmarks (Measured)

- **Hardware / Runtime:** `Linux-6.12.105+-x86_64-with-glibc2.36`, Python `3.11.2`, 2 vCPUs, SQLite local store.
- **100,000 Deterministic Rule Evaluations:** `4.621s` (**21,641 evaluations/sec**).
- **Bulk Ingestion (1,000 Contracts + 10,000 Invoices + 100,000 Invoice Lines):** `0.749s`.
- **100,000-Line Tenant Count Query:** `6.63ms`.
- **Peak Traced Python Memory:** `26.07 MB`.
- **Limitation:** Measured against local SQLite and `offline_deterministic` AI mode; ClickHouse and external LLM API latencies are not benchmarked in this offline sandbox.
