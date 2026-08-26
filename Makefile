# VeriForge developer Makefile (Windows users: targets also work via `veriforge` CLI)

.PHONY: install install-dev serve worker ingest-demo search eval benchmark demo test lint clean up down

install:
	pip install -e .

install-dev:
	pip install -e ".[dev,pdf]"

serve:
	veriforge serve

worker:
	veriforge worker

ingest-demo:
	veriforge ingest veriforge/evaluation/golden/corpus --project prj_demo

search:
	veriforge search "How are refunds processed?" --project prj_demo

eval:
	veriforge eval

# Golden benchmark: appends benchmarks/trend.csv and regenerates benchmarks/latest.md
benchmark:
	python scripts/benchmark.py

demo:
	veriforge demo

test:
	python -m pytest -q

lint:
	ruff check veriforge tests

clean:
	rm -rf .vf_data

# Docker Compose (full stack with postgres/qdrant/redis)
up:
	docker compose -f infra/docker-compose.yml up -d --build

down:
	docker compose -f infra/docker-compose.yml down
