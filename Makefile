.PHONY: up deploy test down lint dashboard plan apply verify

SUDO := $(shell [ $$(id -u) -eq 0 ] && echo "" || echo "sudo -E")
INVENTORY ?= inventory/hosts.yml

up:
	$(SUDO) containerlab deploy -t topology/topology.clab.yml --reconfigure

deploy:
	uv run ansible-playbook -i inventory/hosts.yml playbooks/deploy.yml

plan:
	uv run ansible-playbook -i $(INVENTORY) playbooks/plan.yml

apply:
	PYTHONPATH=. uv run python scripts/apply_with_rollback.py --inventory $(INVENTORY)

verify:
	NETLAB_INVENTORY=$(INVENTORY) uv run pytest -v

test:
	uv run pytest -v

down:
	$(SUDO) containerlab destroy -t topology/topology.clab.yml --cleanup

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run yamllint .
	uv run ansible-lint

dashboard:
	@if [ ! -f web/dist/index.html ]; then (cd web && ([ -d node_modules ] || npm ci) && npm run build); fi
	uv run uvicorn netlab.dashboard.app:app --host 127.0.0.1 --port 8080
