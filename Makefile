
.PHONY: install test lint fmt run fake-ai up down

install:            ## integration service + dev tools (editable)
	pip install -e "services/integration[dev]"

test:
	cd services/integration && python -m pytest -q

lint:
	cd services/integration && ruff check . && ruff format --check .

fmt:
	cd services/integration && ruff check --fix . && ruff format .

run:                ## Start MedBridge, HIS and RIS
	python -m medbridge &
	cd services/simulators/HIS && python app.py &
	cd services/simulators/RIS && python app.py &
	wait

fake-ai:            ## placeholder inference service on :8000 (no GPU needed)
	cd services/inference/fake && uvicorn app:app --port 8000

up:                 ## Orthanc + HAPI FHIR + OHIF
	docker compose up -d

down:
	docker compose down
