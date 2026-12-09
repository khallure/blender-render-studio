from __future__ import annotations

import os
import sys

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    meipass = getattr(sys, "_MEIPASS")
    if meipass not in sys.path:
        sys.path.insert(0, meipass)
else:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)

from render_studio.desktop_app import main


if __name__ == "__main__":
    raise SystemExit(main())
