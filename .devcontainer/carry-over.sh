#!/usr/bin/env bash
# Pack the UNTRACKED things a lift-and-shift needs into one tar.gz plus a sha256 file.
# Read-only on the sources. Never prints corpus contents (only counts and sizes).
# Usage: .devcontainer/carry-over.sh [output-dir]      (default: $HOME)
# Missing sources are skipped with a note. Excludes .browser-libs, .venv and obvious secret files
# (*.env, *token*, *.pem, *.key) from the copies, and prints what it excluded. It does NOT scan file
# contents for secrets: look through the agent-tmp and memory folders yourself before moving them.
set -euo pipefail
OUT_DIR="${1:-$HOME}"
REPO="${REPO:-/home/claude-user/ai-sandbox/py-tbparse}"
WS="${WS:-/home/claude-user/ai-sandbox}"
CL="${CL:-/home/claude-user/.claude}"
ARCHIVE="$OUT_DIR/tbparse-carry-over-$(date +%Y%m%d-%H%M%S).tar.gz"

NAMES=(corpus-files agent-tmp memory workspace-CLAUDE.md)
declare -A SRC=(
  [corpus-files]="$REPO/tests/corpus/files"   # only this folder is gitignored; the rest of tests/corpus is tracked
  [agent-tmp]="$CL/jobs/8b172483/tmp"
  [memory]="$CL/projects/-home-claude-user-ai-sandbox/memory"
  [workspace-CLAUDE.md]="$WS/CLAUDE.md"
)
SECRETS=( -iname '*.env' -o -iname '.env*' -o -iname '*token*' -o -iname '*.pem' -o -iname '*.key' )
stage="$(mktemp -d)"; trap 'rm -rf "$stage"' EXIT
excl="$stage/.excludes"; : > "$excl"
for n in "${NAMES[@]}"; do
  s="${SRC[$n]}"
  if [ ! -e "$s" ]; then echo "skip (not found): $n -> $s"; continue; fi
  ln -s "$s" "$stage/$n"
  echo "include: $n  ($(du -sh "$s" 2>/dev/null | cut -f1), $(find "$s" -type f 2>/dev/null | wc -l) files)"
  if [ -d "$s" ]; then
    # exclusions as tar patterns relative to the archive root
    find "$s" -type f \( "${SECRETS[@]}" \) -print 2>/dev/null | while read -r f; do
      echo "$n${f#"$s"}" >> "$excl"; echo "EXCLUDED (secret-looking name): $f"
    done
  fi
done
tar -C "$stage" -chzf "$ARCHIVE" --exclude='.browser-libs' --exclude='.venv' --exclude-from="$excl" --exclude='./.excludes' .
( cd "$OUT_DIR" && sha256sum "$(basename "$ARCHIVE")" > "$ARCHIVE.sha256" )
cat <<MSG

Created: $ARCHIVE
Checksum: $ARCHIVE.sha256
Not scanned for secrets by content: review agent-tmp and memory before sending the archive anywhere.
Copy both files to the container (scp, gh codespace cp), then there. Adjust CLONE to your clone:
  CLONE=/workspaces/py-tbparse          # Codespace; its parent /workspaces is the "workspace" folder
  sha256sum -c $(basename "$ARCHIVE").sha256
  mkdir -p ~/carry && tar -xzf $(basename "$ARCHIVE") -C ~/carry
  mkdir -p "\$CLONE/tests/corpus/files" && cp -a ~/carry/corpus-files/. "\$CLONE/tests/corpus/files/"
  mkdir -p ~/.claude/jobs/8b172483/tmp && cp -a ~/carry/agent-tmp/. ~/.claude/jobs/8b172483/tmp/
  cp -a ~/carry/workspace-CLAUDE.md "\$(dirname "\$CLONE")/CLAUDE.md"   # PARENT of the clone, not ~
  # Memory: Claude names the folder after the workspace path with / replaced by -, so the folder here was
  # -home-claude-user-ai-sandbox. Start Claude once in the container, then run: ls ~/.claude/projects/
  # and use the real folder name (do not guess):
  MEM=~/.claude/projects/<folder-from-ls>/memory ; mkdir -p "\$MEM" && cp -a ~/carry/memory/. "\$MEM/"
Re-running these steps is safe (cp -a src/. dst/ overwrites in place). Treat the archive as private.
MSG
