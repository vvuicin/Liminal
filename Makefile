.PHONY: up down api-test api-lint frontend-build

up:
	docker compose up --build

down:
	docker compose down

api-test:
	cd backend && pytest

api-lint:
	cd backend && ruff check app tests

frontend-build:
	cd frontend && npm run build
