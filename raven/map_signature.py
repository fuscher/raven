"""Small, contrast-normalized signatures. No screen or file access."""
from math import hypot
from operator import mul
from statistics import median

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

REGION = (44, 880, 96, 96)
VERSION = 2


def signature(image, min_std=2):
    if min(image.width(), image.height()) < 24:
        return [None] * 9
    if image.format() != QImage.Format_Grayscale8:
        image = image.convertToFormat(QImage.Format_Grayscale8)
    gray = image.scaled(
        24, 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    pixels = bytes(gray.constBits())
    stride = gray.bytesPerLine()
    blocks = []
    for y in range(0, 24, 8):
        for x in range(0, 24, 8):
            values = b"".join(pixels[j*stride+x:j*stride+x+8] for j in range(y, y+8))
            mean = sum(values) / 64
            vector = [v - mean for v in values]
            norm = hypot(*vector)
            blocks.append([v / norm for v in vector] if norm >= min_std * 8 else None)
    return blocks


def build_template(image):
    if min(image.width(), image.height()) < 250:
        return [None] * 9
    scaled = image.scaled(1000, 1000, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return signature(scaled.copy(*REGION), 3)


def valid_blocks(blocks):
    if not isinstance(blocks, list) or len(blocks) != 9:
        return False
    for block in blocks:
        if block is None:
            continue
        if not (isinstance(block, list) and len(block) == 64
                and all(type(x) in (float, int) and -1 <= x <= 1 for x in block)
                and abs(hypot(*block) - 1) < 1e-6 and abs(sum(block)) < 1e-6):
            return False
    return sum(b is not None for b in blocks) >= 5


def score(sample, template):
    dots = [sum(map(mul, a, b)) for a, b in zip(sample, template) if a and b]
    return median(dots) if len(dots) >= 5 else -1.0


def choose_map(scores):
    ranked = sorted(scores, key=scores.get, reverse=True)
    if not ranked:
        return None
    best = scores[ranked[0]]
    second = scores[ranked[1]] if len(ranked) > 1 else -1
    return ranked[0] if best >= 0.60 and best - second >= 0.25 else None
