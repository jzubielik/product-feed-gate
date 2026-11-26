CI_IMAGE ?= $(notdir $(CURDIR))-ci
CI_BASE ?= $(shell git rev-parse -q --verify origin/main)

.PHONY: setup ci

# Enables the containerized commit hooks in this clone.
setup:
	git config core.hooksPath .ci/hooks

ci:
	docker build --target ci -f .ci/Dockerfile -t $(CI_IMAGE) .
	docker run --rm -e CI_BASE=$(CI_BASE) $(CI_IMAGE)
