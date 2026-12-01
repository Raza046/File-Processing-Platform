
COMPOSE := docker compose -f docker-compose.local.yml
BACKEND := django-backend

.PHONY: help setup up down migrate seed test smoke logs

.DEFAULT_GOAL := help

help:
	@echo "MFP - Available commands:"
	@echo "  make setup    Build and initialize project"
	@echo "  make up       Start Docker services"
	@echo "  make down     Stop Docker services"
	@echo "  make migrate  Run Django migrations"
	@echo "  make seed     Initialize S3 and sample file"
	@echo "  make test     Run automated tests"
	@echo "  make smoke    Run smoke tests"
	@echo "  make logs     View service logs"

# setup:
# 	$(COMPOSE) config -q
# 	$(COMPOSE) up -d --build --wait
# 	$(MAKE) migrate
# 	$(MAKE) seed
# 	$(MAKE) smoke

up:
	$(COMPOSE) up build -d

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
