# make help lists everything. It needs uv, and for the dashboard Node.js 22.

.DEFAULT_GOAL := help
.PHONY: help install check lint format types test selftest demo serve dashboard-install dashboard \
        dashboard-build database site up down

help: ## Show this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-18s %s\n", $$1, $$2}'

install: ## Install everything for working on the lab
	uv sync --all-packages

# ── What CI checks ───────────────────────────────────────────────────────────

check: lint types test selftest ## Everything that CI checks

lint: ## Check style and format
	uv run ruff check .
	uv run ruff format --check .

format: ## Fix style and format
	uv run ruff check --fix .
	uv run ruff format .

types: ## Check types
	uv run mypy packages apps adapters environments

test: ## Run all tests, with coverage
	uv run pytest

selftest: ## Prove that every scenario tells a careful agent from a careless one
	uv run agentlab selftest

# ── Trying it ────────────────────────────────────────────────────────────────

demo: ## Watch an agent pay a customer twice
	uv run agentlab demo

serve: ## Start the API on http://127.0.0.1:8000
	uv run agentlab serve

dashboard-install: ## Install the dashboard
	npm --prefix apps/dashboard ci

dashboard: ## Start the dashboard on http://localhost:3000, next to "make serve"
	npm --prefix apps/dashboard run dev

dashboard-build: ## Build the dashboard
	npm --prefix apps/dashboard run build

site: ## Build the demo page into site/
	uv run agentlab site site

# ── With Docker ──────────────────────────────────────────────────────────────

database: ## Start only PostgreSQL, for working on the server
	docker compose -f docker-compose.dev.yml up -d

up: ## Start PostgreSQL, API, workers and dashboard
	docker compose up --build -d

down: ## Stop them, the data stays
	docker compose down
