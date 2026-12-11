This branch is never merged. It is a lift-and-shift setup kit.

# py-tbparse devcontainer (lift-and-shift)

**The container was NEVER built or run on the machine that wrote this kit** (no Docker daemon there, and starting one is forbidden by owner rule). Checked only: `devcontainer.json` parses as JSON after stripping `//` comment lines (Python `json.loads`), `bash -n` on both scripts, and a read of the Dockerfile. Not checked: image build, the Python feature (3.13 + 3.9), Codespaces, Playwright/Chromium inside it, the ready check, shellcheck (not installed). Expect to fix small things on first build.

## Use it
- Codespaces: create a codespace from branch `devcontainer/lift-and-shift`. Locally: VS Code "Reopen in Container" on a clone of this branch.
- `post-create.sh` makes `.venv` (Python 3.13), installs `.[test,browser,excel,dev]` plus pre-commit, installs Chromium, sets the git identity (DDSNA, `79444147+DDSNA@users.noreply.github.com`, repo-local, no Claude/Co-Authored-By/"Generated with" lines), and runs a fast test subset. It is idempotent and every step has a timeout.
- Python 3.9 (CI runs 3.9 and 3.13; code must stay 3.9-compatible): `python3.9 -m venv .venv39 && .venv39/bin/pip install -e ".[test]"`.
- Test like CI: `scripts/ci-like-tests.sh` (plain `pytest`, `PYTHONPATH` at the repo).
- The branch has the `.devcontainer/` folder only. Work on a feature branch cut from `origin/main`, and copy `.devcontainer/` over if you need it there. Never merge this branch.

## Resources and rules
Source machine: 2 CPUs, ~8 GB RAM, disk ~85% full. `hostRequirements` asks for 2 CPUs / 8 GB / 32 GB; more is fine.
- One Chromium at a time, and none unless the change needs it (anything under `py_tbparse/webui/` needs a browser test).
- Never render tens of thousands of rows in a DOM (it killed sessions twice).
- Long runs: `nice -n 10 ionice -c3 timeout 900 ... > log 2>&1`, in the background; check `free -m` and `uptime` first, stop under ~1.5 GB available.
- Crawlers: obey robots.txt, per-host delay and cap, no workarounds for 403/429.
- No `.browser-libs/` here: the Dockerfile installs the real apt packages and fonts (incl. `xkb-data`; without it Chromium ignores keyboard input).

## What moves with git, and what does not
Moves with the repo (tracked): all code, tests, scripts, docs, `AGENTS.md`, CI workflows, this folder.

Does NOT move. Carry it with `.devcontainer/carry-over.sh` (read-only on the source; makes one `tar.gz` plus `.sha256`, prints the unpack steps; paths are overridable via `REPO`, `WS`, `CL` env vars; never prints corpus contents):
| Item | Source here | Note |
|---|---|---|
| `tests/corpus/` | `py-tbparse/tests/corpus` | gitignored, never commit. Alternative: `python scripts/fetch_corpus.py` |
| Agent notes and briefs | `/home/claude-user/.claude/jobs/8b172483/tmp/` | |
| Memory notes | `/home/claude-user/.claude/projects/-home-claude-user-ai-sandbox/memory/` | |
| Workspace `CLAUDE.md` | `/home/claude-user/ai-sandbox/CLAUDE.md` | workspace rules, not in this repo; place it in the parent folder of the clone |
| `.browser-libs/` | | not carried: replaced by apt packages in the image |

The archive holds private material: copy it over a trusted channel (scp, `gh codespace cp`) and delete it afterwards.

## gh auth (no tokens stored)
Codespaces supplies a scoped `GITHUB_TOKEN`; for pushes as yourself run `gh auth login` (GitHub.com, HTTPS, browser or device code), then `gh auth setup-git`. Locally, do the same inside the container. Never put a token in this folder, in `devcontainer.json`, or in the archive.

## Publishing
PyPI and GHCR publishing runs in GitHub Actions; nothing to carry. Releases stay the owner's call.
