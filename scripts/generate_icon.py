from __future__ import annotations

import os
from PIL import Image, ImageDraw  # type: ignore

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ICO = os.path.join(REPO_ROOT, "installer", "app_icon.ico")


def main() -> None:
    os.makedirs(os.path.dirname(OUT_ICO), exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # After Effects matte dark grey rounded square body + crisp border
    pad = 12
    radius = 48
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(30, 30, 30, 255),
        outline=(64, 64, 64, 255),
        width=6,
    )

    # Subtle inner recessed bezel
    pad2 = 24
    draw.rounded_rectangle(
        [pad2, pad2, size - pad2, size - pad2],
        radius=38,
        fill=(22, 22, 22, 255),
        outline=(48, 48, 48, 255),
        width=2,
    )

    # Outer accent ring segment (render aperture feel)
    draw.arc(
        [52, 52, size - 52, size - 52],
        start=-35,
        end=295,
        fill=(45, 140, 235, 255),
        width=16,
    )

    # Crisp render play triangle inside ring
    tri = [
        (104, 86),
        (104, 170),
        (174, 128),
    ]
    draw.polygon(tri, fill=(224, 224, 224, 255))

    # Accent dot in top-right quadrant
    draw.ellipse([172, 66, 192, 86], fill=(90, 181, 104, 255))

    img.save(OUT_ICO, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"Wrote {OUT_ICO}")


if __name__ == "__main__":
    main()
