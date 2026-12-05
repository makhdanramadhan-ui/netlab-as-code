.PHONY: up deploy test down lint dashboard plan apply verify new-lab import-pkt import-config

SUDO := $(shell [ $$(id -u) -eq 0 ] && echo "" || echo "sudo -E")
LAB ?= sample
PORT ?= 8080
LAB_DIR := labs/$(LAB)
INVENTORY ?= $(LAB_DIR)/hosts.yml
ROUTER_PLATFORM ?= frr

LAB_OVERRIDE := $(if $(filter command line environment override,$(origin LAB)),--lab "$(LAB)",)

up:
	$(SUDO) containerlab deploy -t $(LAB_DIR)/topology.clab.yml --reconfigure

deploy:
	NETLAB_LAB=$(LAB) uv run ansible-playbook -i $(INVENTORY) playbooks/deploy.yml

plan:
	@lab=$$(PYTHONPATH=. uv run python -m netlab.lab --inventory "$(INVENTORY)" $(LAB_OVERRIDE)) && \
	NETLAB_LAB="$$lab" uv run ansible-playbook -i "$(INVENTORY)" playbooks/plan.yml

apply:
	PYTHONPATH=. uv run python scripts/apply_with_rollback.py --inventory "$(INVENTORY)" $(LAB_OVERRIDE)

verify:
	@lab=$$(PYTHONPATH=. uv run python -m netlab.lab --inventory "$(INVENTORY)" $(LAB_OVERRIDE)) && \
	NETLAB_LAB="$$lab" NETLAB_INVENTORY="$(INVENTORY)" uv run pytest -v

test:
	NETLAB_LAB=$(LAB) uv run pytest -v

down:
	$(SUDO) containerlab destroy -t $(LAB_DIR)/topology.clab.yml --cleanup

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run yamllint .
	uv run ansible-lint

dashboard:
	@if [ ! -f web/dist/index.html ]; then (cd web && ([ -d node_modules ] || npm ci) && npm run build); fi
	NETLAB_LAB=$(LAB) NETLAB_PORT=$(PORT) uv run python -m netlab.dashboard

new-lab:
	@if [ -z "$(NAME)" ]; then echo "Usage: make new-lab NAME=<name>" >&2; exit 1; fi
	PYTHONPATH=. uv run python scripts/new_lab.py --name "$(NAME)"

import-pkt:
	@if [ -z "$(FILE)" ] || [ -z "$(NAME)" ]; then echo "Usage: make import-pkt FILE=<path.pkt> NAME=<lab>" >&2; exit 1; fi
	PYTHONPATH=. uv run python scripts/import_lab.py pkt --file "$(FILE)" --name "$(NAME)" --router-platform "$(ROUTER_PLATFORM)"

import-config:
	@if [ -z "$(DIR)" ] || [ -z "$(NAME)" ]; then echo "Usage: make import-config DIR=<dir> NAME=<lab>" >&2; exit 1; fi
	PYTHONPATH=. uv run python scripts/import_lab.py config --dir "$(DIR)" --name "$(NAME)" --router-platform "$(ROUTER_PLATFORM)"
