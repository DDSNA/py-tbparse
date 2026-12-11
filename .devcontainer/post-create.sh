#!/usr/bin/env bash
# Runs once after the container is created. Idempotent, bounded (every step has a timeout).
# NEVER RUN on the machine that wrote it; first real run is the owner's.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Git identity: DDSNA, set locally for this repo (no secrets). No attribution lines: do not add any.
git config user.name "DDSNA"
git config user.email "79444147+DDSNA@users.noreply.github.com"

# Where the interpreters live (the python feature builds 3.9 from source; the first build is slow).
PY39="$(command -v python3.9 || true)"
if [ -z "$PY39" ]; then PY39="$(ls /usr/local/python/*/bin/python3.9 2>/dev/null | head -1 || true)"; fi
echo "python3.13: $(command -v python3.13 || echo MISSING)"
echo "python3.9:  ${PY39:-MISSING}"

# Venv on Python 3.13.
PY="$(command -v python3.13 || command -v python3)"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
timeout 600 nice -n 10 .venv/bin/python -m pip install --quiet --upgrade pip
# CI installs ".[test]" (+ browser for the gui job); "dev" adds build/twine.
timeout 900 nice -n 10 .venv/bin/python -m pip install --quiet -e ".[test,browser,excel,dev]"

# Chromium only; system libraries come from the Dockerfile (no --with-deps, no sudo here).
timeout 900 nice -n 10 .venv/bin/python -m playwright install chromium

# Repo git hooks (the pre-push guard refuses main/master; docs/development.md).
git config core.hooksPath scripts/git-hooks

# Python 3.9 venv for the 3.9 CI leg, built from the interpreter found above.
if [ -n "$PY39" ]; then
  [ -x .venv39/bin/python ] || "$PY39" -m venv .venv39
  timeout 900 nice -n 10 .venv39/bin/python -m pip install --quiet -e ".[test]" || echo ".venv39 install failed"
fi

echo "== ready check =="
.venv/bin/python --version
[ -n "$PY39" ] && "$PY39" --version || echo "python3.9 missing"
gh --version | head -1
# Fast non-browser subset, CI style (plain pytest, PYTHONPATH at the repo).
PYTHONPATH="$PWD" timeout 300 nice -n 10 .venv/bin/pytest -q -x -m "not corpus and not slow" \
  tests/test_api_doc.py tests/test_exit_codes.py || echo "smoke test failed (setup itself finished)"
echo "ready. Next: gh auth login   (see .devcontainer/README.md)"
