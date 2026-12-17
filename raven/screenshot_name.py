"""解析《逃离塔科夫》截图文件名中的位置与朝向信息。

只解析文件名，不读取、不解码 PNG 内容。
文件名格式示例：
    2026-08-21[23-41]_-309.03, 24.75, -86.53_-0.04450, 0.24634, -0.01259, -0.96808_16.82 (0).png
    2026-08-21[23-24]_14.28 (0).png
    2026-12-15[17-06] (0).png
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime

_NAME_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})\[(?P<hour>\d{2})-(?P<minute>\d{2})\]"
    r"(?:_(?P<body>.+?))?(?: \((?P<index>\d+)\))?\.png$"
)


@dataclass(frozen=True)
class ParsedScreenshot:
    name: str
    taken_at: datetime
    x: float
    y: float
    z: float
    qx: float
    qy: float
    qz: float
    qw: float
    tod: float
    index: int | None = None

    @property
    def yaw(self) -> float:
        """由相机四元数推算的水平朝向角（度，0~360）。"""

        return math.degrees(2.0 * math.atan2(self.qy, self.qw)) % 360.0


@dataclass(frozen=True)
class NoPosition:
    name: str
    taken_at: datetime | None = None


@dataclass(frozen=True)
class InvalidName:
    name: str


def _finite(value: float) -> bool:
    return math.isfinite(value)


def _parse_floats(text: str, count: int) -> list[float] | None:
    parts = text.split(",")
    if len(parts) != count:
        return None
    values: list[float] = []
    for part in parts:
        try:
            value = float(part.strip())
        except ValueError:
            return None
        if not _finite(value):
            return None
        values.append(value)
    return values


def parse_screenshot_name(name: str) -> ParsedScreenshot | NoPosition | InvalidName:
    """解析截图文件名，返回位置截图、无位置截图或格式异常。"""

    if not isinstance(name, str):
        return InvalidName(str(name))
    match = _NAME_RE.match(name)
    if not match:
        return InvalidName(name)
    try:
        taken_at = datetime.strptime(
            f"{match.group('date')} {match.group('hour')}:{match.group('minute')}",
            "%Y-%m-%d %H:%M",
        )
    except ValueError:
        return InvalidName(name)
    raw_index = match.group("index")
    index = int(raw_index) if raw_index is not None else None
    body = match.group("body")
    if body is None:
        return NoPosition(name, taken_at)

    parts = body.split("_")
    if len(parts) == 3:
        coords = _parse_floats(parts[0], 3)
        quat = _parse_floats(parts[1], 4)
        try:
            tod = float(parts[2].strip())
        except ValueError:
            tod = float("nan")
        if coords is not None and quat is not None and _finite(tod):
            norm_sq = sum(component * component for component in quat)
            if norm_sq > 1e-8:
                return ParsedScreenshot(
                    name=name,
                    taken_at=taken_at,
                    x=coords[0],
                    y=coords[1],
                    z=coords[2],
                    qx=quat[0],
                    qy=quat[1],
                    qz=quat[2],
                    qw=quat[3],
                    tod=tod,
                    index=index,
                )
        return InvalidName(name)

    if len(parts) == 1:
        try:
            tod = float(body.strip())
        except ValueError:
            return InvalidName(name)
        if _finite(tod):
            return NoPosition(name, taken_at)
    return InvalidName(name)
