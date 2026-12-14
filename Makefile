# Run from the repo root. Keys come from .env (direnv loads it; targets that need keys load it too).
SHELL := /bin/bash
BENCH_DIR ?= $(CURDIR)/vendor/personal-agent-bench
MODEL ?= openai/gpt-6.3-astra
TASK ?= pay-rent
LOAD_ENV := set -a; [ -f .env ] && . ./.env; set +a;

.PHONY: personal site live swarm world ui bench eval help setup smoke smoke-full lint fmt test bench-setup bench-oracle bench-task bench-public traces signals clean-vms

help: ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

setup: ## install Python deps + Playwright Chromium + git hooks
	uv sync
	uv run playwright install chromium
	git config core.hooksPath .githooks
	@[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "created .env from .env.example: fill in keys"; }

smoke: ## check every platform key (read-only, free)
	uv run scripts/smoke.py

smoke-full: ## also boot a smol microVM, send a traceroot span, run one Notte browser
	uv run scripts/smoke.py --vm --trace --browser

lint: ## ruff check
	uv run ruff check src scripts tests

fmt: ## ruff format + fix
	uv run ruff format src scripts tests && uv run ruff check --fix src scripts tests

test: ## pytest
	uv run pytest -q

bench-setup: ## clone/refresh personal-agent-bench into vendor/ and build its world image
	@[ -e $(BENCH_DIR) ] || git clone https://github.com/traceroot-ai/personal-agent-bench $(BENCH_DIR)
	cd $(BENCH_DIR) && git pull --ff-only && make image && uv sync
	@harbor plugins list | grep -q traceroot || echo "missing harbor traceroot plugin: see CLAUDE.md > Benchmark"

bench-oracle: ## reference solution on TASK (free, ~40s): proves Docker + Harbor work
	cd $(BENCH_DIR) && harbor run -p tasks -i $(TASK) -a oracle -y -o jobs

bench-task: ## Codex + MODEL on one TASK, traced to traceroot (make bench-task TASK=pay-rent)
	$(LOAD_ENV) cd $(BENCH_DIR) && harbor run -p tasks -i $(TASK) -a codex -m $(MODEL) -k 1 --plugin traceroot -y -o jobs

bench-public: ## Codex + MODEL on all public tasks, 4 parallel
	$(LOAD_ENV) cd $(BENCH_DIR) && harbor run -p tasks -a codex -m $(MODEL) -k 1 -n 4 --plugin traceroot -y -o jobs

traces: ## last hour of traceroot traces
	@$(LOAD_ENV) traceroot traces list --since 1h --limit 20 --api-key "$$TRACEROOT_API_KEY"

signals: ## open traceroot signals (recurring failures found by Loops)
	@$(LOAD_ENV) traceroot signals list --status open --api-key "$$TRACEROOT_API_KEY"

clean-vms: ## stop and delete all local smol machines
	smolvm machine ls 2>/dev/null || true
	@echo "delete one with: smolvm machine delete --name <name> --force"

BUREAU = uv run python -m personalagents.bureau.cli

personal: ## Private Beehive Bureau Live on this Mac, with iMessage and read-only account tasks
	BUREAU_EXECUTOR_MODE=browser-payments $(BUREAU) serve --personal --no-email --sandbox smol --swarm-policy tree --approval photon --db runs/imessage-service.db

site: ## landing page on http://localhost:3000 (its Dashboard button opens Beehive Bureau Live on :8800)
	bun install --frozen-lockfile && bun run dev

live: ## Beehive Bureau Live: request queue + dashboard on http://localhost:8800 (make live iMessage intake)
	$(LOAD_ENV) $(BUREAU) serve --swarm-policy $${BUREAU_SWARM_POLICY:-tree} --port $${PORT:-8800} --size $${SIZE:-small} --sandbox $${SANDBOX:-host} --approval photon --lessons auto

swarm: ## Beehive Bureau swarm run (make swarm SIZE=small SANDBOX=smol APPROVAL=photon)
	$(BUREAU) run --swarm-policy $${BUREAU_SWARM_POLICY:-tree} --size $${SIZE:-small} --sandbox $${SANDBOX:-host} --approval $${APPROVAL:-photon}

world: ## generate + serve the Beehive Bureau world (make world SIZE=small)
	$(BUREAU) world gen --size $${SIZE:-small}

ui: ## static Mission Control; open http://localhost:8799/index.html?demo=1
	python3 -m http.server 8799 --directory src/personalagents/bureau/ui

bench: ## Beehive Bureau bench run
	@echo "coming in Task 12"

eval: ## Beehive Bureau eval run
	@echo "coming in Task 13"
