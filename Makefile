PYTHON ?= python3.12
VENV ?= .venv
PY := $(VENV)/bin/python
PNPM ?= pnpm
TESTS ?= tests/unit

.PHONY: help runtime python-tests setup install doctor run company-os-dev desktop-dev desktop-build \
        test lint typecheck verify up down logs worker skills-ingest record-demo desktop-update-test

help:
	@echo "  desktop-dev    Open Supymem (./start)"
	@echo "  desktop-build  Build a local installer (./start --build)"
	@echo "  setup          Install development dependencies"
	@echo "  doctor         Check your local desktop setup without showing keys"
	@echo "  test           Run local Python unit tests. Set TESTS to select a file."
	@echo "  verify         Run lint, type checks, Python and interface tests"

runtime:
	$(PYTHON) -m venv "$(VENV)"
	$(PY) -m pip install --require-hashes -r services/company_os/requirements.runtime.lock
	$(PY) -m pip install --require-hashes -r services/company_os/requirements.build.lock
	$(PY) -m pip install --require-hashes -r packages/desktop_runtime/requirements.local.lock
	$(PY) -m pip install --no-deps --no-build-isolation \
	  -e packages/core -e packages/coding_agents -e packages/huginn_watch \
	  -e packages/llm_gateway -e packages/guardrails -e packages/connectors \
	  -e packages/desktop_runtime -e services/company_os

python-tests: runtime
	$(PY) -m pip install pytest pytest-asyncio

install: setup
setup: python-tests
	$(PY) -m pip install ruff==0.16.10 mypy
	cd apps/console && $(PNPM) install --frozen-lockfile --node-linker=hoisted

run company-os-dev: desktop-dev
desktop-dev:
	./start

desktop-build:
	./start --build

doctor:
	@test -x "$(PY)" || (echo "Your local Python is missing. Run make setup, then make doctor."; exit 1)
	@$(PY) scripts/doctor.py $(if $(DATA_DIR),--data-dir "$(DATA_DIR)")

test: export SUPYMEM_MODE = local
test: export GUARDRAILS_MODE = deterministic_only
test: export LLM_OFFLINE = 1
test: export LLM_CASSETTE_MODE = replay
test: export CHANNELS_DRY_RUN = true
test: export COS_TEST_APP_REUSE = 1
test: export PYTHONPATH := $(CURDIR)/packages:$(CURDIR)/services/company_os
test:
	@set -e; temp=$$(mktemp -d); trap 'rm -rf "$$temp"' EXIT; \
	  COMPANY_OS_DATA_DIR="$$temp/data" COMPANY_OS_DB_URL="sqlite:///$$temp/tests.sqlite3" \
	  $(PY) -m pytest -q -m 'not hosted' $(TESTS)

lint:
	$(VENV)/bin/ruff check packages/llm_gateway packages/guardrails
	$(VENV)/bin/ruff check --select E4,E7,E9,F,B packages/core services/company_os/app/db services/company_os/app/core scripts/doctor.py

typecheck:
	$(VENV)/bin/mypy --strict packages/core
	cd apps/console && $(PNPM) run typecheck

verify: lint typecheck test
	cd apps/console && $(PNPM) test

skills-ingest:
	PYTHONPATH=services/company_os $(PY) -m app.skills.ingest

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f --tail=200

worker:
	APP_ROLE=worker PYTHONPATH=services/company_os $(PY) -m app.worker.main

record-demo:
	$(PY) scripts/record_product_demo.py \
		--url "$(if $(URL),$(URL),http://127.0.0.1:3100/content)" \
		$(if $(HEADED),--headed,) \
		$(if $(INGEST),--ingest "$(INGEST)",) \
		$(if $(LAUNCH_RECORDLY),--launch-recordly,)

DESKTOP_UPDATE_TESTS := \
	tests/unit/test_desktop_update_policy.py \
	tests/unit/test_forced_update_halts_hosted.py \
	tests/unit/test_desktop_version.py tests/unit/test_agent_cursor_events.py \
	tests/unit/test_desktop_update_go_live.py

desktop-update-test:
	@test -x "$(PY)" || (echo "Run make setup first (needs .venv)"; exit 1)
	$(PY) -m pytest -q $(DESKTOP_UPDATE_TESTS)
	$(PY) scripts/desktop_update_dryrun.py --old-version 0.1.0 --new-version 0.2.0
