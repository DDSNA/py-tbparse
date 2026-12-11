This branch is never merged. It is a lift-and-shift setup kit.

# py-tbparse devcontainer (lift-and-shift)

**Status:** the first real build of this container is the GitHub Actions run `devcontainer-ci` on this branch (ubuntu-24.04 runner; it was never built on the machine that wrote the kit, which has no Docker daemon). See the run's log for what it proved: image build with features, Python 3.13/3.9 paths, `post-create.sh` incl. smoke test, Chromium launch and typing (`chromium-check.py`), the 3.9 venv. NOT covered by it: Codespaces itself, a local VS Code reopen, a real `carry-over.sh` run against the real sources, shellcheck. Earlier local checks: `devcontainer.json` parses as JSON after stripping `//` comment lines, `bash -n` on the scripts, `carry-over.sh` on a fake workspace.

## Use it
- Codespaces: create a codespace from branch `devcontainer/lift-and-shift`. Locally: VS Code "Reopen in Container" on a clone of this branch.
- `post-create.sh` makes `.venv` (Python 3.13), installs `.[test,browser,excel,dev]`, installs Chromium, sets `core.hooksPath scripts/git-hooks` (the pre-push guard refuses main/master; there is no pre-commit config), sets the git identity (DDSNA, `79444147+DDSNA@users.noreply.github.com`, repo-local, no Claude/Co-Authored-By/"Generated with" lines), and runs a fast test subset (a failing smoke test does not abort setup). It is idempotent and every step has a timeout.
- Python 3.9 (CI runs 3.9 and 3.13; code must stay 3.9-compatible): the python feature builds it from source, so the first container build is slow. `post-create.sh` prints where `python3.13` and `python3.9` live (`command -v python3.9`, else `ls /usr/local/python/*/bin/`) and builds `.venv39` from the path it found; run `.venv39/bin/pytest` for the 3.9 leg.
- `CI_REQUIRE_BROWSER=1` is exported in the container (as CI's gui job does), so a missing browser fails the browser tests instead of skipping them.
- Test like CI: `scripts/ci-like-tests.sh` (plain `pytest`, `PYTHONPATH` at the repo).
- The branch has the `.devcontainer/` folder only. Work on a feature branch cut from `origin/main`, and copy `.devcontainer/` over if you need it there. Never merge this branch.

## Resources and rules
Source machine: 2 CPUs, ~8 GB RAM, disk ~85% full. `hostRequirements` asks for 4 CPUs / 16 GB / 32 GB, because Codespaces has no 8 GB tier (2/8, 4/16, 8/32); locally 2 CPUs / 8 GB is what this work has run on.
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
| `tests/corpus/files/` | `py-tbparse/tests/corpus/files` | only this folder is gitignored (`/tests/corpus/files`); licenses and README under `tests/corpus` are tracked and arrive with git. Never commit it. Alternative: `python scripts/fetch_corpus.py` |
| Agent notes and briefs | `/home/claude-user/.claude/jobs/8b172483/tmp/` | |
| Memory notes | `/home/claude-user/.claude/projects/-home-claude-user-ai-sandbox/memory/` | |
| Workspace `CLAUDE.md` | `/home/claude-user/ai-sandbox/CLAUDE.md` | workspace rules, not in this repo; place it in the PARENT of the clone (`/workspaces/` in a Codespace), not `~` |
| `.browser-libs/` | | not carried: replaced by apt packages in the image |

WARNING: the agent-tmp and memory folders were NOT scanned for secrets. `carry-over.sh` only leaves out files named `*.env`, `.env*`, `*token*`, `*.pem`, `*.key` (and prints them); read through the folders yourself before moving them off this machine. Memory goes to `~/.claude/projects/<folder>/memory`: Claude derives `<folder>` from the workspace path with `/` replaced by `-` (here `-home-claude-user-ai-sandbox`), so start Claude once in the container and check `ls ~/.claude/projects/` for the real name instead of guessing. Unpack steps use `cp -a src/. dst/`, so re-running them is safe.

The archive holds private material: copy it over a trusted channel (scp, `gh codespace cp`) and delete it afterwards.

## gh auth (no tokens stored)
Codespaces supplies a scoped `GITHUB_TOKEN`; for pushes as yourself run `gh auth login` (GitHub.com, HTTPS, browser or device code), then `gh auth setup-git`. Locally, do the same inside the container. Never put a token in this folder, in `devcontainer.json`, or in the archive.

## Publishing
PyPI and GHCR publishing runs in GitHub Actions; nothing to carry. Releases stay the owner's call.
