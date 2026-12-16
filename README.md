# MarginPact AI

**AI-Powered Commercial Intelligence, Contract Enforcement, and Financial Recovery Operating System**

> **Core Principle:** AI understands the contract. Deterministic software calculates the financial impact. Every finding comes with independently verifiable evidence.

## Quickstart (Zero-Cost Local Verification)
```bash
# 1. Run all 12 automated tests (Financial Rules, Reconciliation, Security, E2E)
python3 -m unittest discover -s backend/tests -v

# 2. Run the 11-step INR 1,500,000 overcharge demonstration
python3 demo/run_demo.py

# 3. Run the 1,000-contract / 100,000-line benchmark
python3 benchmarks/run_benchmarks.py

# 4. Start the FastAPI backend
PYTHONPATH=backend uvicorn app.main:app --reload --port 8000
```
