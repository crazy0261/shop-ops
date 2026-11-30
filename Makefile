SHELL := /bin/bash

PY := .venv/bin/python

.PHONY: help verify-skeleton web-install test-arch dev api worker scheduler \
	config-check db-migrate db-current db-tables test-db-constraints test-errors \
	test-session test-switch-store test-queue-claim smoke-processes test-web-login \
	test-b1-schema test-b1-rules test-b1-candidates test-b1-archive test-b1-imports \
	test-b1-adapter test-b1-pages

help:
	@grep -E '^[a-zA-Z0-9_-]+:' Makefile | cut -d: -f1 | sort

verify-skeleton:
	@count=$$(find server -name '*.py' -not -path '*/.venv/*' | wc -l | tr -d ' '); \
	if [ "$$count" -lt 11 ]; then echo "server_py=$$count (FAIL: <11)"; exit 1; fi; \
	echo "server_py=$$count"
	@cd web && if [ ! -d node_modules ]; then npm install --no-audit --no-fund; fi
	@cd web && npm run build >/dev/null && echo "web_build=ok"

web-install:
	cd web && npm install --no-audit --no-fund

test-arch:
	cd server && ../$(PY) -m pytest tests/test_architecture.py tests/test_skeleton.py -q

dev:
	cd server && ../$(PY) -m app.roles.dev

api:
	cd server && ../$(PY) -m app.roles.api

worker:
	cd server && ../$(PY) -m app.roles.worker

scheduler:
	cd server && ../$(PY) -m app.roles.scheduler

config-check:
	cd server && ../$(PY) -m app.config_check

db-migrate:
	cd server && ../$(PY) -m alembic upgrade head

db-current:
	cd server && ../$(PY) -m alembic current

db-tables:
	cd server && ../$(PY) -m app.db_tables

test-b1-schema:
	cd server && ../$(PY) -m pytest tests/test_b1_schema.py -q

test-b1-rules:
	cd server && ../$(PY) -m pytest tests/test_b1_rules.py -q

test-b1-candidates:
	cd server && ../$(PY) -m pytest tests/test_b1_candidates.py -q

test-b1-archive:
	cd server && ../$(PY) -m pytest tests/test_b1_archive.py -q

test-b1-imports:
	cd server && ../$(PY) -m pytest tests/test_b1_imports.py -q

test-b1-adapter:
	cd server && ../$(PY) -m pytest tests/test_b1_adapter.py -q

test-b1-pages:
	cd web && npm run test:b1-pages

test-db-constraints:
	cd server && ../$(PY) -m pytest tests/test_db_constraints.py -q

test-errors:
	cd server && ../$(PY) -m pytest tests/test_errors.py -q

test-session:
	cd server && ../$(PY) -m pytest tests/test_session.py -q

test-switch-store:
	cd server && ../$(PY) -m pytest tests/test_switch_store.py -q

test-queue-claim:
	cd server && ../$(PY) -m pytest tests/test_queue_claim.py -q

smoke-processes:
	cd server && ../$(PY) -m pytest tests/test_processes.py -q

test-web-login:
	cd web && npm run test:login
