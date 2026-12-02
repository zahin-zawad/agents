.PHONY: help up down logs seed replay testkit acceptance test-python test-web build ps clean import-catalog

COMPOSE := docker compose -f infra/docker-compose.yml

help:
	@echo "make up             build and start the whole stack"
	@echo "make seed           load the demo catalog into PostgreSQL"
	@echo "make import-catalog import catalog/*.csv into PostgreSQL"
	@echo "make replay         send a demo chat through the adapter"
	@echo "make testkit        run the adapter test kit (verification, events, sends)"
	@echo "make acceptance     check 20 price/stock answers against the database"
	@echo "make test           run Python unit tests in a container"
	@echo "make logs           follow service logs"
	@echo "make down           stop the stack (keeps data)"

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=100

seed:
	$(COMPOSE) --profile tools run --rm seed

import-catalog:
	$(COMPOSE) --profile tools run --rm -v "$(PWD)/catalog:/srv/catalog" seed \
		python scripts/import_catalog.py --dir /srv/catalog

replay:
	ADAPTER_BASE_URL=http://localhost:$${ADAPTER_PORT:-8080} \
	META_APP_SECRET=$${META_APP_SECRET:-dev-meta-app-secret} \
	META_PAGE_ID=$${META_PAGE_ID:-100000000000000} \
	python3 scripts/replay.py --scenario chat --delay 1

testkit:
	$(COMPOSE) --profile tools run --rm testkit

acceptance:
	$(COMPOSE) --profile tools run --rm acceptance

test-python:
	docker run --rm -v "$(PWD)":/src -w /src/agent python:3.12-slim \
		sh -c "pip install --quiet -e '.[dev]' && pytest -q"

test-web:
	cd dashboard/web && npm install --silent && npm run build

build:
	$(COMPOSE) build

ps:
	$(COMPOSE) ps

clean:
	$(COMPOSE) down -v
