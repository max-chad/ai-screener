SHELL := /usr/bin/env bash

.PHONY: lint test build check

lint:
	./scripts/lint.sh

test:
	./scripts/test.sh

build:
	./scripts/build.sh

check: lint test build
