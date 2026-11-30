SHELL := /bin/bash
# KIRA - Makefile
.PHONY: help dev dev-backend dev-worker dev-frontend infra infra-stop infra-restart infra-status \
        infra-logs deploy deploy-logs deploy-stop install install-backend install-frontend db-reset \
        db-migrate db-revision test test-backend test-integration test-frontend lint lint-backend \
        lint-frontend format format-backend format-frontend clean clean-backend clean-frontend \
        build build-frontend up down setup eval-docs \
        dev-ocr install-ocr test-ocr lint-ocr \
        start stop restart status logs logs-rotate logs-clean

# Default target
.DEFAULT_GOAL := help

# Colors for output
BLUE  := \033[0;34m
GREEN := \033[0;32m
RED   := \033[0;31m
NC    := \033[0m

# Project paths
BACKEND_DIR := backend
FRONTEND_DIR := frontend
BACKEND_VENV_CANDIDATES := $(BACKEND_DIR)/.venv .venv
BACKEND_VENV_PYTHONS := $(wildcard $(addsuffix /bin/python,$(BACKEND_VENV_CANDIDATES)))
BACKEND_VENV := $(abspath $(or $(patsubst %/bin/python,%,$(firstword $(BACKEND_VENV_PYTHONS))),$(BACKEND_DIR)/.venv))
BACKEND_PYTHON := "$(BACKEND_VENV)/bin/python"
STACK := BACKEND_PYTHON=$(BACKEND_PYTHON) scripts/local-stack.sh

# Ports
BACKEND_PORT := 8006
FRONTEND_PORT := 3001

##@ General

help: ## Show this help message
	@echo "$(BLUE)KIRA - Available commands:$(NC)"
	@echo ""
	@grep -E '^##@|^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  $(GREEN)%-15s$(NC) %s\n", $$1, $$2}' | sed 's/^##@//'
	@echo ""

##@ Development

dev: ## Start both backend and frontend (requires tmux)
	@echo "$(BLUE)Starting KIRA...$(NC)"
	@tmux new-session -d -s kira -n backend 'cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m kira.main'
	@tmux new-window -t kira:1 -n worker 'cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m celery -A kira.worker.celery_app worker --loglevel=info --pool=solo'
	@tmux new-window -t kira:2 -n frontend "cd $(FRONTEND_DIR) && npm run dev"
	@tmux attach-session -t kira
	@echo "$(GREEN)Both services started in tmux session 'kira'$(NC)"

dev-backend: ## Start backend only
	@echo "$(BLUE)Starting backend on port $(BACKEND_PORT)...$(NC)"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m kira.main

dev-worker: ## Start Celery document worker
	@echo "$(BLUE)Starting Celery worker...$(NC)"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m celery -A kira.worker.celery_app worker --loglevel=info --pool=solo

dev-ocr: ## Start the OCR server on :8889 without Docker, test page at / (OCR_DEVICE=cpu without a GPU)
	@echo "$(BLUE)Starting OCR server on port 8889...$(NC)"
	@cd ocr && PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True .venv/bin/uvicorn ocr_server.main:create_app --factory --port 8889

dev-frontend: ## Start frontend only
	@echo "$(BLUE)Starting frontend on port $(FRONTEND_PORT)...$(NC)"
	@cd $(FRONTEND_DIR) && npm run dev

##@ Background app (logs in backend/logs/)

start: ## Start backend, worker and frontend in the background, logging to backend/logs/
	@$(STACK) start

stop: ## Stop the background app
	@$(STACK) stop

restart: ## Restart the background app
	@$(STACK) restart

status: ## Show which background services are running
	@$(STACK) status

logs: ## Follow the background app logs
	@tail -n 50 -F backend/logs/backend.log backend/logs/worker.log backend/logs/frontend.log

logs-rotate: ## Archive logs over LOG_MAX_MB (default 10) into backend/logs/archive/
	@$(STACK) rotate

logs-clean: ## Delete archived logs older than LOG_RETENTION_DAYS (default 14)
	@$(STACK) clean

##@ Infrastructure

infra: ## Start infrastructure (Postgres, Qdrant, MinIO, Redis)
	@echo "$(BLUE)Starting infrastructure...$(NC)"
	@docker compose up -d
	@echo "$(GREEN)Infrastructure started$(NC)"
	@make infra-status

infra-stop: ## Stop infrastructure
	@echo "$(BLUE)Stopping infrastructure...$(NC)"
	@docker compose down
	@echo "$(GREEN)Infrastructure stopped$(NC)"

infra-restart: ## Restart infrastructure
	@echo "$(BLUE)Restarting infrastructure...$(NC)"
	@docker compose restart
	@echo "$(GREEN)Infrastructure restarted$(NC)"
	@make infra-status

infra-status: ## Show infrastructure status
	@echo "$(BLUE)Infrastructure status:$(NC)"
	@docker compose ps

infra-logs: ## Show infrastructure logs
	@docker compose logs -f

##@ Deployment (Docker, on-prem)

deploy: ## Build and run the full stack in Docker, OCR included (frontend on :3002)
	@printf "$(BLUE)Starting KIRA full stack in Docker...$(NC)\n"
	@docker compose --profile app up -d --build
	@docker compose --profile app ps

deploy-logs: ## Follow logs of the deployed app containers
	@docker compose --profile app logs -f api worker ocr frontend

deploy-stop: ## Stop app containers (infrastructure keeps running)
	@printf "$(BLUE)Stopping KIRA app containers...$(NC)\n"
	@docker compose --profile app stop frontend worker api ocr
	@docker compose --profile app rm -f frontend worker api ocr
	@printf "$(GREEN)App containers stopped$(NC)\n"

##@ Installation

install: install-backend install-frontend ## Install both backend and frontend dependencies

install-backend: ## Install backend dependencies
	@echo "$(BLUE)Installing backend dependencies...$(NC)"
	@cd $(BACKEND_DIR) && UV_PROJECT_ENVIRONMENT="$(BACKEND_VENV)" uv sync --extra dev
	@echo "$(GREEN)Backend dependencies installed$(NC)"

install-ocr: ## Install the OCR server with its models (PaddlePaddle, PyTorch; CUDA 13 builds)
	@echo "$(BLUE)Installing OCR server dependencies...$(NC)"
	@cd ocr && uv sync --extra models --extra dev
	@echo "$(GREEN)OCR server dependencies installed$(NC)"

install-frontend: ## Install frontend dependencies
	@echo "$(BLUE)Installing frontend dependencies...$(NC)"
	@cd $(FRONTEND_DIR) && npm install --legacy-peer-deps
	@echo "$(GREEN)Frontend dependencies installed$(NC)"

##@ Database

db-reset: ## Reset database (WARNING: deletes all data)
	@echo "$(RED)WARNING: This will delete all data!$(NC)"
	@read -p "Are you sure? [y/N] " -n 1 -r; \
	echo ""; \
	if [[ $$REPLY =~ ^[Yy] ]]; then \
		docker compose down -v; \
		docker compose up -d; \
		echo "$(GREEN)Database reset complete$(NC)"; \
	fi

db-migrate: ## Apply database migrations (Alembic)
	@echo "$(BLUE)Running migrations...$(NC)"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m alembic upgrade head

db-revision: ## Create a migration from model changes. Usage: make db-revision MSG="add x"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m alembic revision --autogenerate -m "$(MSG)"

##@ Testing & Quality

test: test-backend test-frontend ## Run backend and frontend unit tests

test-backend: ## Run backend unit tests (no Docker services needed)
	@echo "$(BLUE)Running backend tests...$(NC)"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m pytest -m "not integration"

test-integration: ## Run backend integration tests (needs `make infra`)
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m pytest -m integration

test-ocr: ## Run OCR server tests (no models needed)
	@cd ocr && uv run --extra dev pytest

test-frontend: ## Run frontend tests
	@echo "$(BLUE)Running frontend tests...$(NC)"
	@cd $(FRONTEND_DIR) && npm test

eval-docs: ## Run the golden set against the running stack. Usage: make eval-docs EVAL_USER=you@org [EVAL_ARGS="--only q01"]
	@test -n "$(EVAL_USER)" || (echo "Set EVAL_USER to the email that owns the golden set documents"; exit 2)
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m kira.evaluation.cli \
		--golden ../eval/golden.json --user "$(EVAL_USER)" --out ../eval/results.json $(EVAL_ARGS)

lint: lint-backend lint-frontend ## Run all linters

lint-backend: ## Lint backend code
	@echo "$(BLUE)Linting backend...$(NC)"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m ruff check kira tests

lint-ocr: ## Lint OCR server code
	@cd ocr && uv run --extra dev ruff check . && uv run --extra dev ruff format --check .

lint-frontend: ## Lint frontend code
	@echo "$(BLUE)Linting frontend...$(NC)"
	@cd $(FRONTEND_DIR) && npm run lint

format: format-backend format-frontend ## Format all code

format-backend: ## Format backend code
	@echo "$(BLUE)Formatting backend...$(NC)"
	@cd $(BACKEND_DIR) && $(BACKEND_PYTHON) -m ruff format kira tests

format-frontend: ## Format frontend code
	@echo "$(BLUE)Formatting frontend...$(NC)"
	@cd $(FRONTEND_DIR) && npm run lint -- --fix

##@ Utils

clean: clean-backend clean-frontend ## Clean build artifacts

clean-backend: ## Clean backend artifacts
	@echo "$(BLUE)Cleaning backend...$(NC)"
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@find . -type f -name "*.pyo" -delete 2>/dev/null || true
	@find . -name ".DS_Store" -delete 2>/dev/null || true
	@rm -rf .pytest_cache .ruff_cache output/
	@echo "$(GREEN)Backend cleaned$(NC)"

clean-frontend: ## Clean frontend artifacts
	@echo "$(BLUE)Cleaning frontend...$(NC)"
	@cd $(FRONTEND_DIR) && rm -rf .next out
	@echo "$(GREEN)Frontend cleaned$(NC)"

build: build-frontend ## Build production artifacts

build-frontend: ## Build frontend for production
	@echo "$(BLUE)Building frontend...$(NC)"
	@cd $(FRONTEND_DIR) && npm run build
	@echo "$(GREEN)Frontend built$(NC)"

##@ Quick Actions

up: infra dev ## Start everything (infra + backend + frontend)

down: infra-stop ## Stop everything

setup: install infra ## Full setup (install + start infra)
	@echo "$(GREEN)Setup complete! Run 'make dev' to start development$(NC)"
