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
