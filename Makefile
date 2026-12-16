.PHONY: test demo benchmark run-backend

test:
	python3 -m unittest discover -s backend/tests -v

demo:
	python3 demo/run_demo.py

benchmark:
	python3 benchmarks/run_benchmarks.py

run-backend:
	PYTHONPATH=backend uvicorn app.main:app --reload --port 8000
