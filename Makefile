.PHONY: build test demo lake
build:
	go build -o gateway gateway.go
	rustc -O engine.rs -o engine
test:
	python -m unittest -v
demo:
	python main.py
lake:
	python lake/run.py
	@set -eu; root=$$(mktemp -d); trap 'rm -rf "$$root"' EXIT; \
	python pop_data.py "$$root/data" --train 3000 && \
	PYTHONPATH=. python checks/evidence_stress.py "$$root/data" && \
	python fleet.py "$$root/fleet" --generate 1000 --block 300 && \
	python pop_pipeline.py lake "$$root/data" "$$root/lake" && \
	python pop_fidelity.py "$$root/data/train.jsonl" "$$root/profile.json"

.PHONY: test-medplum
test-medplum:
	bash checks/medplum_fixture.sh
