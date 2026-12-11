from __future__ import annotations

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from render_studio.notebook_builder import build_notebook

NB_PATH = os.path.join(REPO_ROOT, "Blender_Render_Studio.ipynb")


def main() -> None:
    nb = build_notebook()
    with open(NB_PATH, "w", encoding="utf-8") as fh:
        json.dump(nb, fh, indent=2, ensure_ascii=False)
    print(f"Wrote {NB_PATH}")


if __name__ == "__main__":
    main()
