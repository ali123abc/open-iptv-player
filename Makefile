.PHONY: install check lint format typecheck test run build-macos build-windows

install:            ## install all dependencies into .venv
	uv sync

check: lint typecheck test   ## the single gate: run before every PR

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy

test:
	uv run pytest -q

run:                ## run the desktop app in development
	uv run flet run src/iptv_app/main.py

build-macos:
	uv run flet build macos

build-windows:
	uv run flet build windows
