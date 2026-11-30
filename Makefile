.PHONY: install backend frontend test

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm ci

backend:
	cd backend && ./run.sh

frontend:
	cd frontend && npm run dev

test:
	cd backend && .venv/bin/python -I tests/test_verification_flow.py
	cd backend && .venv/bin/python -I tests/test_timeline_api.py
	cd backend && .venv/bin/python -I tests/test_generic_regression.py
