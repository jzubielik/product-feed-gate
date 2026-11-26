#!/bin/sh
set -eu

uv sync --frozen
uv run --frozen pytest
