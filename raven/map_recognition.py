"""Bounded local sampling. Optional diagnostics retain scalar metrics only."""
from dataclasses import dataclass
from time import perf_counter

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage

from .map_overlay import map_frame_geometry
from .map_signature import REGION, choose_map, score, signature


def sample_rect(frame):
    x, y, w, h = REGION
    return QRect(frame.x() + round(frame.width()*x/1000),
                 frame.y() + round(frame.height()*y/1000),
                 round(frame.width()*w/1000), round(frame.height()*h/1000))


@dataclass(slots=True)
class InterfaceEvidence:
    verdict: str = "不确定"
    left: int | None = None
    bottom: int | None = None
    weak_identity: bool = False


def _line_depth(profile, center):
    # A dark rule flanked by brighter paper. Allow a few pixels of DPI rounding.
    background = min(sum(profile[center-7:center-3]), sum(profile[center+4:center+8])) // 4
    return background - min(profile[center-3:center+4])


def inspect_frame(image, evidence):
    """Two independent paper edges, normalized to the 1080p reference crop."""
    if image.width() < 75 or image.height() < 66:
        return
    if image.width() != 139 or image.height() != 123:
        image = image.scaled(139, 123)
    gray = image if image.format() == QImage.Format_Grayscale8 else image.convertToFormat(QImage.Format_Grayscale8)
    # Collapse along the rules in Qt, avoiding a Python pixel loop over the image.
    left = gray.copy(0, 6, 42, 62).scaled(42, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    bottom = gray.copy(65, 81, 65, 42).scaled(1, 42, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    vertical = bytes(left.constBits()[:42])
    horizontal = bytes(bottom.constBits()[::bottom.bytesPerLine()])
    a, b = (_line_depth(vertical, n) for n in (9, 30))
    c, d = (_line_depth(horizontal, n) for n in (11, 32))
    evidence.left, evidence.bottom = min(a, b), min(c, d)
    if min(a, b, c, d) >= 9:
        evidence.verdict = "地图"
    elif max(a, b, c, d) < 6 and all(
            20 <= sum(p)/len(p) <= 235 and max(p)-min(p) >= 5
            for p in (vertical, horizontal)):
        evidence.verdict = "非地图"


def recognize(screen, templates, retry=False, *, sample_record=None, interface=None):
    """Return (candidate, requires confirmation), including offset-only matches."""
    if not templates:
        return None, False
    bounds = screen.geometry()
    frame = map_frame_geometry(bounds)
    center = sample_rect(frame)
    pad = max(1, round(2 * frame.width()/740))
    area = center.adjusted(-pad, -pad, pad, pad)
    identity_area = QRect(area)
    if interface is not None:
        scale = frame.width()/740
        area.setLeft(frame.x() - round(33*scale))
        area.setBottom(frame.y() + frame.height() + round(32*scale) - 1)
    if not bounds.contains(area):
        return None, False
    if sample_record is not None:
        sample_record.start = perf_counter()
    pixmap = screen.grabWindow(0, area.x()-bounds.x(), area.y()-bounds.y(),
                              area.width(), area.height())
    if sample_record is not None:
        sample_record.grabbed = perf_counter()
        sample_record.width, sample_record.height = pixmap.width(), pixmap.height()
    image = pixmap.toImage()
    ratio = pixmap.devicePixelRatio()
    if (image.isNull() or abs(image.width() - area.width()*ratio) > 1
            or abs(image.height() - area.height()*ratio) > 1):
        if sample_record is not None:
            sample_record.reason = "空图或采样尺寸异常"
        return None, False
    # All windows share one grayscale capture. Qt's crop still owns its pixels,
    # including padded scanlines at fractional display scales.
    if image.format() != QImage.Format_Grayscale8:
        image = image.convertToFormat(QImage.Format_Grayscale8)
    origin = 0
    if interface is not None:
        inspect_frame(image, interface)
        w, h = round(identity_area.width()*ratio), round(identity_area.height()*ratio)
        origin = image.width() - w
    else:
        w, h = image.width(), image.height()
    dx = round(pad * w/identity_area.width())
    dy = round(pad * h/identity_area.height())
    width, height = w-2*dx, h-2*dy

    scores = {}
    counts = {} if sample_record is not None else None

    def evaluate(x, y):
        sample = signature(image.copy(origin+x, y, width, height))
        for key, template in templates.items():
            value = score(sample, template)
            if key not in scores or value > scores[key]:
                scores[key] = value
                if counts is not None:
                    counts[key] = sum(a is not None and b is not None for a, b in zip(sample, template))

    if sample_record is not None:
        sample_record.prepared = perf_counter()
    evaluate(dx, dy)
    if sample_record is not None:
        sample_record.center_end = perf_counter()
    offset = retry and 0.4 <= max(scores.values()) < 0.6
    if offset:
        for x in (0, dx, 2*dx):
            for y in (0, dy, 2*dy):
                if (x, y) != (dx, dy):
                    evaluate(x, y)
        if sample_record is not None:
            sample_record.offset_end = perf_counter()
    if interface is not None:
        interface.weak_identity = -1 < max(scores.values()) < 0.4
    key = choose_map(scores)
    confirm = offset or len(templates) == 1
    if sample_record is not None:
        sample_record.end = perf_counter()
        ranked = sorted(scores, key=scores.get, reverse=True)
        top = ranked[0]
        sample_record.path = "偏移" if offset else "中心"
        sample_record.candidate = top
        sample_record.best = round(scores[top], 6)
        sample_record.second = round(scores[ranked[1]], 6) if len(ranked) > 1 else None
        sample_record.blocks = counts[top]
        sample_record.confirm = bool(key and confirm)
        if not key:
            if sample_record.blocks < 5:
                sample_record.reason = "有效块不足"
                sample_record.candidate = ""
            elif scores[top] < 0.60:
                sample_record.reason = "得分不足"
            else:
                sample_record.reason = "领先不足"
    return key, confirm
