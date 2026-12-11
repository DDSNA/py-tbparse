#!/usr/bin/env bash
# Runs once after the container is created. Idempotent, bounded (every step has a timeout).
# NEVER RUN on the machine that wrote it; first real run is the owner's.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Git identity: DDSNA, set locally for this repo (no secrets). No attribution lines: do not add any.
git config user.name "DDSNA"
git config user.email "79444147+DDSNA@users.noreply.github.com"

# Venv on Python 3.13 (CI also runs 3.9: use `python3.9 -m venv .venv39` for a 3.9 check).
PY="$(command -v python3.13 || command -v python3)"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
timeout 600 nice -n 10 .venv/bin/python -m pip install --quiet --upgrade pip
# CI installs ".[test]" (+ browser for the gui job); "dev" adds build/twine.
timeout 900 nice -n 10 .venv/bin/python -m pip install --quiet -e ".[test,browser,excel,dev]" pre-commit

# Chromium only; system libraries come from the Dockerfile (no --with-deps, no sudo here).
timeout 900 nice -n 10 .venv/bin/python -m playwright install chromium

# Repo hooks, if the repo ships an installer; ignore failure, it is optional.
[ -f .pre-commit-config.yaml ] && .venv/bin/pre-commit install || true

echo "== ready check =="
.venv/bin/python --version
python3.9 --version || echo "python3.9 missing"
gh --version | head -1
# Fast non-browser subset, CI style (plain pytest, PYTHONPATH at the repo).
PYTHONPATH="$PWD" timeout 300 nice -n 10 .venv/bin/pytest -q -x -m "not corpus and not slow" \
  tests/test_api_doc.py tests/test_exit_codes.py
echo "ready. Next: gh auth login   (see .devcontainer/README.md)"
