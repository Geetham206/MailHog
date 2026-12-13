# Test targets (bash / WSL / Git Bash). On Windows PowerShell use scripts/test.ps1 <target>.
# The stack must be up: docker compose -f infra/docker-compose.yml up -d
REPO      := $(shell pwd)
COMPOSE   := docker compose -f infra/docker-compose.yml
ENVFILE   := /tmp/resolve-test.env
LLM       ?= scripted
SUITE     ?= all
REPEAT    ?= 3
RUNNER     = docker run --rm --network resolve_default --env-file $(ENVFILE) \
  -e TEST_DATABASE_URL=postgresql+psycopg://resolve:resolve@postgres:5432/resolve_test -e HOST_REPO=$(REPO) \
  -v $(REPO):/src -v /var/run/docker.sock:/var/run/docker.sock -v resolve_secrets:/data/secrets:ro \
  -v resolve_collectpro_logs:/data/collectpro/logs:ro -v resolve_workspaces:/workspaces

.PHONY: runner test-unit test-integration test-e2e evals test-web all

runner:
	@grep -E '^[A-Za-z_][A-Za-z0-9_]*=' infra/.env | sed -E 's/[[:space:]]+#.*$$//; s/[[:space:]]+$$//' > $(ENVFILE)
	docker build -q -t resolve-tests:latest -f tests/Dockerfile . >/dev/null
	$(RUNNER) --entrypoint python resolve-tests:latest -m tests.setup_test_db

test-unit: runner          ## Layer 1 + 2 + eval scorer tests
	$(RUNNER) resolve-tests:latest tests/sandbox tests/unit tests/evals -q

test-integration: runner   ## Layer 3 + 4 (briefly restarts postgres and gitea)
	$(RUNNER) resolve-tests:latest tests/integration tests/resilience -q

test-e2e: runner           ## Layer 6 on the live stack (runs demo reset; stops the worker meanwhile)
	$(COMPOSE) stop worker
	$(RUNNER) -e USE_LIVE_DB=1 resolve-tests:latest tests/e2e -q; rc=$$?; $(COMPOSE) start worker; exit $$rc

evals: runner              ## Layer 5 (LLM=scripted|real SUITE=all REPEAT=3)
	$(RUNNER) --entrypoint python resolve-tests:latest -m evals.run --suite $(SUITE) --llm $(LLM) --repeat $(REPEAT)
	$(RUNNER) --entrypoint python resolve-tests:latest -m evals.judges.calibrate --llm $(LLM)

test-web:                  ## web unit tests (node:test, no install)
	docker run --rm -v $(REPO)/web:/w -w /w node:22-alpine node --experimental-strip-types --test src/lib/approvalPayload.test.ts

all: test-unit test-integration evals test-web
