#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if command -v git >/dev/null 2>&1 && [ -d ".git" ]; then
  git pull --ff-only origin main >/dev/null 2>&1 || true
fi

python3 -m render_studio.cli ui
