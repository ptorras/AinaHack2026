# Developer entry points. Run `make help` for the list.
.DEFAULT_GOAL := help
BACKEND := src/backend
FRONTEND := src/frontend
DESKTOP := src/desktop
# Optional backend packages installed by `make setup`: pii (local anonymiser, #156), office (Word
# and Excel forms). `make setup EXTRAS=` installs neither.
EXTRAS ?= pii office

.PHONY: help setup dev dev-mock backend frontend desktop desktop-full word-cert dev-word word-sideload mock-form ingest embed-catalogue eval-search eval-finder vault-snapshot test lint land build clean

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

setup: ## Install dependencies (backend extras: EXTRAS="pii office"), create .env files
	@test -f $(BACKEND)/.env || (cp $(BACKEND)/.env.example $(BACKEND)/.env && echo "Created $(BACKEND)/.env: add LLM_API_KEY")
	@test -f $(FRONTEND)/.env || cp $(FRONTEND)/.env.example $(FRONTEND)/.env
	cd $(BACKEND) && uv sync --inexact $(foreach e,$(EXTRAS),--extra $(e))
	cd $(FRONTEND) && npm ci
	cd $(DESKTOP) && npm install --no-audit --no-fund

dev: ## Run backend (:8000) and frontend (:5173) together; SNAPSHOT=demo resets the vault first
	SNAPSHOT=$(SNAPSHOT) scripts/dev.sh

dev-mock: ## Same as dev, plus the extension mock form on :8080
	SNAPSHOT=$(SNAPSHOT) scripts/dev.sh --mock

backend: ## Run only the backend with auto-reload
	cd $(BACKEND) && uv run uvicorn app.main:app --reload --port 8000

frontend: ## Run only the frontend dev server
	cd $(FRONTEND) && npm run dev

desktop: ## Open the app in the Electron shell (run `make dev` first); official tràmit sites can load inside it; FRESH=1 clears its cookies and storage first
	cd $(DESKTOP) && (test -d node_modules/electron/dist || npm install --no-audit --no-fund) && AINA_FRESH=$(FRESH) npm start

desktop-full: ## Backend + frontend + Electron shell + Word add-in server (:5174) in one go; closing the window stops everything (SNAPSHOT=demo, FRESH=1 work)
	SNAPSHOT=$(SNAPSHOT) AINA_FRESH=$(FRESH) scripts/dev.sh --desktop --word

word-cert: ## Create and trust the HTTPS certificate for the Word add-in (once; asks for your password)
	scripts/word-cert.sh --trust

dev-word: ## The app over HTTPS on :5174 for the Word add-in (run beside `make dev`)
	cd $(FRONTEND) && VITE_HTTPS=1 npx vite --port 5174 --strictPort --bypass-lock

word-sideload: ## Install the Word add-in in Word for Mac (once; restart Word afterwards)
	mkdir -p ~/Library/Containers/com.microsoft.Word/Data/Documents/wef
	cp src/word-addin/manifest.xml ~/Library/Containers/com.microsoft.Word/Data/Documents/wef/aina-assistent.xml

mock-form: ## Serve the extension mock form on :8080
	python3 -m http.server -d src/extension/mock-form 8080

ingest: ## Load the GenCat catalogue into data/
	cd $(BACKEND) && uv run python -m app.catalogue.ingest

embed-catalogue: ## Embed the procedures for hybrid search (API, ~5 min; only new ones on reruns)
	cd $(BACKEND) && uv run python -m app.catalogue.embed

eval-search: ## Search quality (R@5, R@10, MRR); ARGS=--compare for BM25 vs hybrid vs rerank
	cd $(BACKEND) && uv run python -m app.catalogue.eval_search $(ARGS)

eval-finder: ## Procedure finder vs BM25 top 3 on natural-language and seed queries; calls the model API
	cd $(BACKEND) && uv run python -m app.agents.eval_finder

vault-snapshot: ## Reset the local vault to fixtures/vault/NAME.json (make vault-snapshot NAME=demo)
	cd $(BACKEND) && uv run python -m app.vault.snapshots $(NAME)

test: ## Backend tests
	cd $(BACKEND) && uv run pytest

lint: ## Ruff + TypeScript type-check
	cd $(BACKEND) && uv run ruff check app tests
	cd $(FRONTEND) && npm run typecheck

land: ## Update PR with main, test, lint and merge it (make land PR=123); see scripts/land.sh
	scripts/land.sh $(PR)

build: ## Production build of the frontend
	cd $(FRONTEND) && npm run build

clean: ## Remove build outputs and caches (keeps data/ and dependencies)
	rm -rf $(FRONTEND)/dist $(BACKEND)/.pytest_cache $(BACKEND)/.ruff_cache
	find $(BACKEND) -name __pycache__ -type d -prune -exec rm -rf {} +
