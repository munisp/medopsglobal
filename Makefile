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
	python pop_pipeline.py lake "$$root/data" "$$root/lake" && \
	python pop_fidelity.py "$$root/data/train.jsonl" "$$root/profile.json"
