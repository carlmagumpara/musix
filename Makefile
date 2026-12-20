COMPOSE ?= docker compose

.PHONY: help up gpu-up down logs ps build dev-frontend test test-backend test-real test-frontend clean

help:
	@echo "make up             Build and start web + api + worker on http://127.0.0.1:8080"
	@echo "make gpu-up         Same, with the NVIDIA GPU override (requires Container Toolkit)"
	@echo "make down           Stop the stack (keeps the data volume)"
	@echo "make clean          Stop the stack and DELETE the data volume and downloaded outputs"
	@echo "make logs           Follow logs for all services"
	@echo "make test           Fast backend tests (Docker) + frontend tests"
	@echo "make test-real      Real Demucs model integration tests (CPU, slower)"
	@echo "make test-frontend  Run Vitest locally (npm ci first)"
	@echo "make dev-frontend   Vite dev server on :5173, proxying /api to :8080"

up:
	$(COMPOSE) up -d --build

gpu-up:
	$(COMPOSE) -f docker-compose.yml -f docker-compose.gpu.yml up -d --build

down:
	$(COMPOSE) down --remove-orphans

logs:
	$(COMPOSE) logs -f api worker web

ps:
	$(COMPOSE) ps

build:
	$(COMPOSE) build

test-backend:
	$(COMPOSE) --profile test build api-test
	$(COMPOSE) --profile test run --rm api-test

test-real:
	$(COMPOSE) --profile test build worker-test
	$(COMPOSE) --profile test run --rm worker-test

test-frontend:
	cd frontend && npm ci --no-audit --no-fund && npm test

test: test-backend test-frontend

dev-frontend:
	cd frontend && npm install --no-audit --no-fund && npm run dev

clean:
	$(COMPOSE) --profile test down -v --remove-orphans
