#!/usr/bin/env bash
# Copy this skill to where Claude Code or Antigravity looks for it. Run again after editing the skill.
#   install.sh claude | antigravity          for all projects
#   install.sh workspace <project folder>    for one project, both tools
set -euo pipefail
src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

put() {
  local dest="$1/research-paper"
  if [ -e "$dest" ] && [ "$(cd "$dest" && pwd -P)" = "$(cd "$src" && pwd -P)" ]; then
    echo "Already in place: $dest"
    return
  fi
  rm -rf "$dest/stages" "$dest/scripts" "$dest/checklists"
  mkdir -p "$dest/stages" "$dest/scripts" "$dest/checklists"
  cp "$src"/SKILL.md "$src"/NOTICE.md "$src"/install.sh "$dest/"
  cp "$src"/stages/*.md "$dest/stages/"
  cp "$src"/scripts/*.py "$dest/scripts/"
  if compgen -G "$src/checklists/*.md" > /dev/null; then
    cp "$src"/checklists/*.md "$dest/checklists/"
  fi
  echo "Installed: $dest"
}

case "${1:-}" in
  claude) put "$HOME/.claude/skills" ;;
  antigravity) put "$HOME/.gemini/config/skills" ;;
  workspace)
    [ -d "${2:-}" ] || { echo "Give an existing project folder" >&2; exit 1; }
    put "$2/.claude/skills"
    put "$2/.agents/skills"
    ;;
  *) sed -n '2,4p' "${BASH_SOURCE[0]}"; exit 1 ;;
esac
