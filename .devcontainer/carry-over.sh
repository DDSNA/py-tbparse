#!/usr/bin/env bash
# Pack the UNTRACKED things a lift-and-shift needs into one tar.gz plus a sha256 file.
# Read-only on the sources. Never prints corpus contents (only file counts and sizes).
# Usage: .devcontainer/carry-over.sh [output-dir]      (default: $HOME)
# Missing sources are skipped with a note. Does not include .browser-libs or any token.
set -euo pipefail
OUT_DIR="${1:-$HOME}"
REPO="${REPO:-/home/claude-user/ai-sandbox/py-tbparse}"
WS="${WS:-/home/claude-user/ai-sandbox}"
CL="${CL:-/home/claude-user/.claude}"
STAMP="$(date +%Y%m%d-%H%M%S)"
ARCHIVE="$OUT_DIR/tbparse-carry-over-$STAMP.tar.gz"

# archive path inside the tar  <-  source on this machine
declare -a NAMES=(corpus agent-tmp memory workspace-CLAUDE.md)
declare -A SRC=(
  [corpus]="$REPO/tests/corpus"
  [agent-tmp]="$CL/jobs/8b172483/tmp"
  [memory]="$CL/projects/-home-claude-user-ai-sandbox/memory"
  [workspace-CLAUDE.md]="$WS/CLAUDE.md"
)
stage="$(mktemp -d)"; trap 'rm -rf "$stage"' EXIT
for n in "${NAMES[@]}"; do
  s="${SRC[$n]}"
  if [ -e "$s" ]; then
    ln -s "$s" "$stage/$n"
    echo "include: $n  ($(du -sh "$s" 2>/dev/null | cut -f1), $(find "$s" -type f 2>/dev/null | wc -l) files)"
  else
    echo "skip (not found): $n -> $s"
  fi
done
# -h follows the symlinks; the corpus is stored as-is, never listed or printed.
tar -C "$stage" -chzf "$ARCHIVE" --exclude='.browser-libs' --exclude='.venv' .
( cd "$OUT_DIR" && sha256sum "$(basename "$ARCHIVE")" > "$ARCHIVE.sha256" )
cat <<MSG

Created: $ARCHIVE
Checksum: $ARCHIVE.sha256
Copy both to the container (scp, gh codespace cp, or the VS Code file explorer), then there:
  sha256sum -c $(basename "$ARCHIVE").sha256
  mkdir -p ~/carry && tar -xzf $(basename "$ARCHIVE") -C ~/carry
  mkdir -p /workspaces/py-tbparse/tests && cp -r ~/carry/corpus /workspaces/py-tbparse/tests/corpus
  mkdir -p ~/.claude/jobs/8b172483 && cp -r ~/carry/agent-tmp ~/.claude/jobs/8b172483/tmp
  mkdir -p ~/.claude/projects/-home-vscode-ai-sandbox && cp -r ~/carry/memory ~/.claude/projects/-home-vscode-ai-sandbox/memory
  cp ~/carry/workspace-CLAUDE.md ~/CLAUDE.md     # the parent folder of the repo clone
Adjust the target paths to where you clone the repo. Treat the archive as private.
MSG
