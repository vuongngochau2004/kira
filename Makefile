SHELL := /bin/bash
# KIRA - Makefile
.PHONY: help dev dev-backend dev-worker dev-frontend infra infra-stop infra-restart infra-status \
        infra-logs deploy deploy-logs deploy-stop install install-backend install-frontend db-reset \
        db-migrate db-revision test test-backend test-integration test-frontend lint lint-backend \
        lint-frontend format format-backend format-frontend clean clean-backend clean-frontend \
        build build-frontend up down setup deploy-onprem deploy-onprem-stop eval-docs \
        dev-ocr install-ocr test-ocr lint-ocr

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
	@tmux new-session -d -s kira -n backend "cd $(BACKEND_DIR) && source .venv/bin/activate && python -m kira.main"
	@tmux new-window -t kira:1 -n worker "cd $(BACKEND_DIR) && source .venv/bin/activate && celery -A kira.worker.celery_app worker --loglevel=info --concurrency=$${CELERY_WORKER_CONCURRENCY:-1}"
	@tmux new-window -t kira:2 -n frontend "cd $(FRONTEND_DIR) && npm run dev"
	@tmux attach-session -t kira
	@echo "$(GREEN)Both services started in tmux session 'kira'$(NC)"

dev-backend: ## Start backend only
	@echo "$(BLUE)Starting backend on port $(BACKEND_PORT)...$(NC)"
	@cd $(BACKEND_DIR) && source .venv/bin/activate && python -m kira.main

dev-worker: ## Start Celery document worker
	@echo "$(BLUE)Starting Celery worker...$(NC)"
	@cd $(BACKEND_DIR) && source .venv/bin/activate && celery -A kira.worker.celery_app worker --loglevel=info --concurrency=$${CELERY_WORKER_CONCURRENCY:-1}

DOCKER_BRIDGE_IP = $(shell ip -4 -o addr show docker0 2>/dev/null | awk '{print $$4}' | cut -d/ -f1)

dev-ocr: ## Start the OCR server on :8889, test page at / (first start downloads the models; needs `make install-ocr`)
	@echo "$(BLUE)Starting OCR server on port 8889 (localhost + Docker bridge)...$(NC)"
	@cd ocr && PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True .venv/bin/python -m ocr_server --port 8889 127.0.0.1 $(DOCKER_BRIDGE_IP)

dev-frontend: ## Start frontend only
	@echo "$(BLUE)Starting frontend on port $(FRONTEND_PORT)...$(NC)"
	@cd $(FRONTEND_DIR) && npm run dev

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

deploy: ## Build and run the full stack in Docker (frontend on :3002)
	@printf "$(BLUE)Starting KIRA full stack in Docker...$(NC)\n"
	@docker compose --profile app up -d --build
	@docker compose --profile app ps

deploy-logs: ## Follow logs of the deployed app containers
	@docker compose --profile app logs -f api worker frontend

deploy-stop: ## Stop app containers (infrastructure keeps running)
	@printf "$(BLUE)Stopping KIRA app containers...$(NC)\n"
	@docker compose --profile app stop frontend worker api
	@docker compose --profile app rm -f frontend worker api
	@printf "$(GREEN)App containers stopped$(NC)\n"

ONPREM := docker compose -f docker-compose.yml -f docker-compose.onprem.yml --profile app

deploy-onprem: ## Run app + model servers (TEI x2, vLLM, OCR) on this GPU machine; needs VLLM_MODEL in .env
	@printf "$(BLUE)Starting KIRA with on-prem model servers...$(NC)\n"
	@$(ONPREM) up -d --build
	@$(ONPREM) ps

deploy-onprem-stop: ## Stop app containers and model servers (infrastructure keeps running)
	@$(ONPREM) stop frontend worker api ocr vllm tei-rerank tei-embed
	@$(ONPREM) rm -f frontend worker api ocr vllm tei-rerank tei-embed

##@ Installation

install: install-backend install-frontend ## Install both backend and frontend dependencies

install-backend: ## Install backend dependencies
	@echo "$(BLUE)Installing backend dependencies...$(NC)"
	@cd $(BACKEND_DIR) && uv sync --extra dev
	@echo "$(GREEN)Backend dependencies installed$(NC)"

install-ocr: ## Install the OCR server with its models (PaddlePaddle, PyTorch CPU)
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
	@cd $(BACKEND_DIR) && source .venv/bin/activate && alembic upgrade head

db-revision: ## Create a migration from model changes. Usage: make db-revision MSG="add x"
	@cd $(BACKEND_DIR) && source .venv/bin/activate && alembic revision --autogenerate -m "$(MSG)"

##@ Testing & Quality

test: test-backend test-frontend ## Run backend and frontend unit tests

test-backend: ## Run backend unit tests (no Docker services needed)
	@echo "$(BLUE)Running backend tests...$(NC)"
	@cd $(BACKEND_DIR) && source .venv/bin/activate && pytest -m "not integration"

test-integration: ## Run backend integration tests (needs `make infra`)
	@cd $(BACKEND_DIR) && source .venv/bin/activate && pytest -m integration

test-ocr: ## Run OCR server tests (no models needed)
	@cd ocr && uv run --extra dev pytest

test-frontend: ## Run frontend tests
	@echo "$(BLUE)Running frontend tests...$(NC)"
	@cd $(FRONTEND_DIR) && npm test

eval-docs: ## Run the golden set against the running stack. Usage: make eval-docs EVAL_USER=you@org [EVAL_ARGS="--only q01"]
	@test -n "$(EVAL_USER)" || (echo "Set EVAL_USER to the email that owns the golden set documents"; exit 2)
	@cd $(BACKEND_DIR) && source .venv/bin/activate && python -m kira.evaluation.cli \
		--golden ../eval/golden.json --user "$(EVAL_USER)" --out ../eval/results.json $(EVAL_ARGS)

lint: lint-backend lint-frontend ## Run all linters

lint-backend: ## Lint backend code
	@echo "$(BLUE)Linting backend...$(NC)"
	@cd $(BACKEND_DIR) && source .venv/bin/activate && ruff check kira tests

lint-ocr: ## Lint OCR server code
	@cd ocr && uv run --extra dev ruff check . && uv run --extra dev ruff format --check .

lint-frontend: ## Lint frontend code
	@echo "$(BLUE)Linting frontend...$(NC)"
	@cd $(FRONTEND_DIR) && npm run lint

format: format-backend format-frontend ## Format all code

format-backend: ## Format backend code
	@echo "$(BLUE)Formatting backend...$(NC)"
	@cd $(BACKEND_DIR) && source .venv/bin/activate && ruff format kira tests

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
