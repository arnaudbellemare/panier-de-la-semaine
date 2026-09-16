#!/bin/sh
# Installs the `panier` skill for Claude Code and Codex:  curl -fsSL https://panier.gestionvelora.com/install.sh | sh
set -e
SRC="${PANIER_SITE:-https://panier.gestionvelora.com}/skill"
for dir in "$HOME/.claude/skills/panier" "$HOME/.codex/skills/panier"; do
  mkdir -p "$dir"
  curl -fsSL "$SRC/SKILL.md" -o "$dir/SKILL.md"
  curl -fsSL "$SRC/panier.py" -o "$dir/panier.py"
  echo "installed → $dir"
done
echo
echo "Done. In Claude Code or Codex, say:  plan mes épiceries pour 120 \$   (or /panier 120)"
