.PHONY: up down logs test migrate shell-api shell-worker clean

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

test:
	pip install -r requirements.txt pytest --quiet
	pytest tests/ -v

migrate:
	docker compose run --rm api alembic upgrade head

shell-api:
	docker compose exec api bash

shell-worker:
	docker compose exec worker bash

clean:
	docker compose down -v
