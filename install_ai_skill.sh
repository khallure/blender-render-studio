#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
SRC="$REPO_ROOT/.agents/skills/blender-render-studio"
DST="$HOME/.gemini/config/skills/blender-render-studio"

mkdir -p "$(dirname "$DST")"
rm -rf "$DST"
cp -R "$SRC" "$DST"
echo "OK: Skill blender-render-studio terpasang di $DST"
