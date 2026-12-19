"""Bake the 60 Hz intro artwork. Run with Pillow and NumPy when changing the icon."""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ASSETS = Path(__file__).resolve().parents[1] / "raven" / "assets"
# Shadow, brushed metal range and specular reflection, in RGB.
METALS = {
    "copper": ([113, 65, 40], [130, 121, 103], [117, 130, 138]),
    "atlas": ([15, 30, 32], [55, 64, 61], [112, 120, 119]),
    "signal": ([14, 60, 85], [65, 151, 153], [165, 145, 128]),
}
# Trace the three notches in the 256 px icon, leaving the face stationary.
FEATHERS = [
    [(196, 82), (256, 115), (256, 0), (209, 0), (181, 34), (170, 64)],
    [(204, 152), (256, 202), (256, 115), (196, 82), (170, 64), (160, 87)],
    [(204, 152), (256, 202), (256, 256), (151, 256), (183, 175), (160, 87)],
]


def smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def image(values):
    return Image.fromarray(np.clip(values, 0, 255).astype("uint8"))


def split_mark(alpha):
    face = alpha.point(lambda n: 255 if n else 0)
    parts = [face]
    for polygon in FEATHERS:
        mask = Image.new("L", alpha.size)
        ImageDraw.Draw(mask).polygon(polygon, 255)
        parts.append(Image.composite(face, Image.new("L", alpha.size), mask))
        face.paste(0, mask=mask)
    return parts


def assemble(mark, parts, t):
    canvas = Image.new("RGBA", (384, 384))
    for j, mask in enumerate(parts):
        k = 0 if j == 0 else 1 - smooth((t - 70 - j * 47) / (222 + j * 2))
        piece = Image.composite(mark, Image.new("RGBA", mark.size), mask)
        if k:
            piece = piece.rotate(-k * (3 + j), Image.Resampling.BICUBIC, center=(143, 94))
        offset = (round(k * (9 + 4 * j)), round(k * (j * 13 - 22)))
        canvas.alpha_composite(piece, (64 + offset[0], 64 + offset[1]))
    return canvas.resize((288, 288), Image.Resampling.LANCZOS)


def main():
    with Image.open(ASSETS / "raven-cutout.ico") as source:
        alpha = source.convert("RGBA").getchannel("A")
    if alpha.size != (256, 256):
        raise ValueError("Expected a 256 px brand mark for the feather masks")
    parts = split_mark(alpha)
    rim = np.maximum(0, np.asarray(alpha, float) - np.asarray(alpha.filter(ImageFilter.MinFilter(5))))
    y, x = np.mgrid[:256, :256]
    rng = np.random.default_rng(5)
    grain = rng.normal(0, 3, x.shape) + rng.normal(0, 1.8, (256, 1))
    value = .53 + .22 * np.cos((x + y * .56 - 82) / 43) + .14 * np.cos(y / 32) + .17 * (1 - y / 256)
    for theme, (shadow, mid, highlight) in METALS.items():
        sheet = Image.new("RGBA", (6 * 288, 6 * 288))
        base = shadow + value[..., None] * mid + grain[..., None]
        for n in range(36):
            t = n * 1000 / 60
            z = x * .74 + y * .46 + 55 - 420 * smooth((t - 68) / 492)
            light = .61 * np.exp(-(z / 36) ** 2) + .38 * np.exp(-(z / 5) ** 2)
            mark = image(base + (light + rim * (.48 / 255))[..., None] * highlight)
            mark.putalpha(image(np.asarray(alpha) * (.18 + .82 * smooth((65 - z) / 117))))
            sheet.paste(assemble(mark, parts, t), (n % 6 * 288, n // 6 * 288))
        sheet.save(ASSETS / f"intro-{theme}.png")


if __name__ == "__main__":
    main()
