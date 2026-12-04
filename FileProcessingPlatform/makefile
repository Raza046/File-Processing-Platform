
COMPOSE := docker compose -f docker-compose.local.yml
BACKEND := backend

.PHONY: help setup up down migrate seed test smoke logs

.DEFAULT_GOAL := help

help:
	@echo "MFP commands:"
	@echo "  make setup"
	@echo "  make up"
	@echo "  make down"
	@echo "  make migrate"
	@echo "  make seed"
	@echo "  make test"
	@echo "  make smoke"
	@echo "  make logs SERVICE=backend"

setup:
	$(COMPOSE) config -q
	$(COMPOSE) up -d --build --wait
	$(MAKE) migrate
	$(MAKE) seed
	$(MAKE) smoke

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

migrate:
	$(COMPOSE) exec -T $(BACKEND) \
		python manage.py migrate --noinput

seed:
	$(COMPOSE) exec -T $(BACKEND) \
		python manage.py seed_mfp

test:
	$(COMPOSE) exec -T $(BACKEND) \
		python manage.py test

smoke:
	$(COMPOSE) exec -T $(BACKEND) \
		python manage.py smoke_mfp

logs:
	$(COMPOSE) logs -f --tail=100 $(or $(SERVICE),backend)
