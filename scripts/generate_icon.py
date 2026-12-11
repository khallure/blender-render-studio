from __future__ import annotations

import os
from PIL import Image  # type: ignore

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_ICON = os.path.join(REPO_ROOT, "installer", "app_icon_source.png")
OUT_ICO = os.path.join(REPO_ROOT, "installer", "app_icon.ico")
OUT_PNG_256 = os.path.join(REPO_ROOT, "render_studio", "ui", "icon-256.png")
OUT_PNG_64 = os.path.join(REPO_ROOT, "render_studio", "ui", "icon-64.png")


def render_icon_image(out_size: int = 256) -> Image.Image:
    """Load the canonical Glossy Ribbon master icon and resize cleanly with LANCZOS."""
    if not os.path.isfile(SRC_ICON):
        raise FileNotFoundError(f"Canonical icon source missing: {SRC_ICON}")
    img = Image.open(SRC_ICON).convert("RGBA")
    if img.size != (out_size, out_size):
        return img.resize((out_size, out_size), Image.Resampling.LANCZOS)
    return img


def main() -> None:
    os.makedirs(os.path.dirname(OUT_ICO), exist_ok=True)
    os.makedirs(os.path.dirname(OUT_PNG_256), exist_ok=True)

    hi_res = render_icon_image(1024)
    png_256 = hi_res.resize((256, 256), Image.Resampling.LANCZOS)
    png_64 = hi_res.resize((64, 64), Image.Resampling.LANCZOS)

    png_256.save(OUT_PNG_256, format="PNG")
    png_64.save(OUT_PNG_64, format="PNG")
    hi_res.save(
        OUT_ICO,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Wrote {OUT_ICO}, {OUT_PNG_256}, and {OUT_PNG_64}")


if __name__ == "__main__":
    main()
