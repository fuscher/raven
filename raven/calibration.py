"""地图标定数据与坐标换算。"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF


class CalibrationError(ValueError):
    """标定文件缺失、格式错误或退化。"""


@dataclass(frozen=True)
class MapCalibration:
    map_id: str
    floor: str
    basemap_key: str
    basemap_version: str
    logical_size: tuple[float, float]
    affine: tuple[float, float, float, float, float, float]
    yaw_offset_deg: float
    world_bounds: tuple[float, float, float, float]
    map_bounds: tuple[float, float, float, float]
    samples: tuple[dict[str, Any], ...] = ()
    validation: dict[str, Any] = field(default_factory=dict)
    license: dict[str, Any] = field(default_factory=dict)
    game_version: str = ""
    basemap_file: str = ""

    def world_to_map(self, x: float, z: float) -> QPointF | None:
        """世界坐标 (X, Z) → 地图逻辑坐标；越界或非有限值返回 None。"""

        if not (math.isfinite(x) and math.isfinite(z)):
            return None
        xmin, zmin, xmax, zmax = self.world_bounds
        if x < xmin or x > xmax or z < zmin or z > zmax:
            return None
        a, b, c, d, e, f = self.affine
        px = a * x + b * z + c
        py = d * x + e * z + f
        if not (math.isfinite(px) and math.isfinite(py)):
            return None
        mxmin, mymin, mxmax, mymax = self.map_bounds
        if px < mxmin or px > mxmax or py < mymin or py > mymax:
            return None
        return QPointF(px, py)


def _numbers(value: Any, count: int, label: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != count:
        raise CalibrationError(f"{label} 需要 {count} 个数值")
    result: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise CalibrationError(f"{label} 包含非数值")
        number = float(item)
        if not math.isfinite(number):
            raise CalibrationError(f"{label} 包含非有限数值")
        result.append(number)
    return tuple(result)


def parse_calibration(data: Any) -> MapCalibration:
    if not isinstance(data, dict):
        raise CalibrationError("标定数据必须是 JSON 对象")
    schema = data.get("schema", 1)
    if schema != 1:
        raise CalibrationError(f"不支持的标定版本：{schema}")
    basemap = data.get("basemap")
    if not isinstance(basemap, dict):
        raise CalibrationError("缺少 basemap 配置")
    map_id = data.get("map_id")
    if not isinstance(map_id, str) or not map_id:
        raise CalibrationError("缺少 map_id")
    floor = data.get("floor", "")
    if not isinstance(floor, str):
        raise CalibrationError("floor 必须是字符串")
    basemap_key = basemap.get("key", "")
    basemap_file = basemap.get("file", "")
    basemap_version = basemap.get("version", "")
    if not isinstance(basemap_key, str) or not basemap_key:
        raise CalibrationError("缺少 basemap.key")
    if not isinstance(basemap_file, str) or not basemap_file:
        raise CalibrationError("缺少 basemap.file")
    if not isinstance(basemap_version, str):
        raise CalibrationError("basemap.version 必须是字符串")
    logical_size = _numbers(basemap.get("logical_size"), 2, "basemap.logical_size")
    if logical_size[0] <= 0 or logical_size[1] <= 0:
        raise CalibrationError("basemap.logical_size 必须为正数")
    affine = _numbers(data.get("affine"), 6, "affine")
    determinant = affine[0] * affine[4] - affine[1] * affine[3]
    if abs(determinant) < 1e-12:
        raise CalibrationError("affine 变换退化，无法换算坐标")
    yaw_offset = data.get("yaw_offset_deg", 0.0)
    if isinstance(yaw_offset, bool) or not isinstance(yaw_offset, (int, float)):
        raise CalibrationError("yaw_offset_deg 必须是数值")
    yaw_offset = float(yaw_offset)
    if not math.isfinite(yaw_offset):
        raise CalibrationError("yaw_offset_deg 必须是有限数值")
    world_bounds = _numbers(data.get("world_bounds"), 4, "world_bounds")
    if world_bounds[0] >= world_bounds[2] or world_bounds[1] >= world_bounds[3]:
        raise CalibrationError("world_bounds 范围无效")
    map_bounds = _numbers(data.get("map_bounds"), 4, "map_bounds")
    if map_bounds[0] >= map_bounds[2] or map_bounds[1] >= map_bounds[3]:
        raise CalibrationError("map_bounds 范围无效")
    samples = data.get("samples", [])
    if not isinstance(samples, list):
        raise CalibrationError("samples 必须是数组")
    validation = data.get("validation", {})
    if not isinstance(validation, dict):
        raise CalibrationError("validation 必须是对象")
    license_info = data.get("license", {})
    if not isinstance(license_info, dict):
        raise CalibrationError("license 必须是对象")
    game_version = data.get("game_version", "")
    if not isinstance(game_version, str):
        raise CalibrationError("game_version 必须是字符串")
    return MapCalibration(
        map_id=map_id,
        floor=floor,
        basemap_key=basemap_key,
        basemap_version=basemap_version,
        logical_size=(logical_size[0], logical_size[1]),
        affine=(
            affine[0],
            affine[1],
            affine[2],
            affine[3],
            affine[4],
            affine[5],
        ),
        yaw_offset_deg=yaw_offset,
        world_bounds=(
            world_bounds[0],
            world_bounds[1],
            world_bounds[2],
            world_bounds[3],
        ),
        map_bounds=(map_bounds[0], map_bounds[1], map_bounds[2], map_bounds[3]),
        samples=tuple(samples),
        validation=dict(validation),
        license=dict(license_info),
        game_version=game_version,
        basemap_file=basemap_file,
    )


def load_calibration(path: Path) -> MapCalibration:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise CalibrationError(f"无法读取标定文件：{path}") from error
    try:
        data = json.loads(text)
    except ValueError as error:
        raise CalibrationError("标定文件不是有效的 JSON") from error
    return parse_calibration(data)
