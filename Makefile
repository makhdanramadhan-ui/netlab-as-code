.PHONY: up deploy test down lint dashboard

SUDO := $(shell [ $$(id -u) -eq 0 ] && echo "" || echo "sudo -E")

up:
	$(SUDO) containerlab deploy -t topology/topology.clab.yml --reconfigure

deploy:
	uv run ansible-playbook -i inventory/hosts.yml playbooks/deploy.yml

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
