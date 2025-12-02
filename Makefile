.PHONY: up down restart logs stop init-data test clean-all setup dvc-status dvc-push dvc-pull dvc-add dvc-repro

COMPOSE_FILE := infra/docker-compose.yml
ENV_FILE := .env

setup:
	@bash scripts/setup.sh

up:
	docker compose -f $(COMPOSE_FILE) --env-file $(ENV_FILE) up -d

down:
	docker compose -f $(COMPOSE_FILE) --env-file $(ENV_FILE) down

restart: down up

logs:
	docker compose -f $(COMPOSE_FILE) --env-file $(ENV_FILE) logs -f

stop:
	docker compose -f $(COMPOSE_FILE) --env-file $(ENV_FILE) stop

init-data:
	mkdir -p data/raw data/curated data/features data/models
	touch data/.gitkeep

# DVC commands
dvc-status:
	poetry run dvc status

dvc-push:
	poetry run dvc push

dvc-pull:
	poetry run dvc pull

dvc-add:
	@if [ -z "$(FILE)" ]; then \
		echo "Usage: make dvc-add FILE=<path/to/file>"; \
		exit 1; \
	fi
	poetry run dvc add $(FILE)
	@echo "Don't forget to: git add $(FILE).dvc && git commit -m 'Add $(FILE) to DVC'"

dvc-repro:
	poetry run dvc repro

test:
	python -m pytest -q

clean-all:
	@echo "⚠️  This will remove ALL local data (MinIO, PostgreSQL, Airflow, DVC cache)"
	@echo "⚠️  Remote data in S3/MinIO will NOT be affected"
	@echo "Press Ctrl+C to cancel, or Enter to continue..."
	@read -r dummy
	$(MAKE) down
	sudo rm -rf infra/minio-data infra/pgdata infra/mlruns .dvc/cache
	@echo "✓ All local data cleaned"

