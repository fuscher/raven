"""塔科夫底图解析：随包底图优先，其次读取缓存目录。"""

from __future__ import annotations

from pathlib import Path

from .calibration import MapCalibration
from .tarkov_map_view import interchange_map_dir


def basemap_cache_path(cache_root: Path, calibration: MapCalibration) -> Path:
    """底图缓存位置：<cache_root>/tarkov/basemaps/<map_id>/<version>/<file>。"""

    return (
        Path(cache_root)
        / "tarkov"
        / "basemaps"
        / calibration.map_id
        / (calibration.basemap_version or "default")
        / (calibration.basemap_file or f"{calibration.basemap_key}.svg")
    )


def resolve_basemap(calibration: MapCalibration, cache_root: Path | None) -> Path | None:
    """返回可用底图路径；随包底图存在则优先，否则尝试缓存，均不存在返回 None。"""

    filename = calibration.basemap_file or f"{calibration.basemap_key}.svg"
    bundled = interchange_map_dir() / filename
    if bundled.is_file():
        return bundled
    if cache_root is not None:
        cached = basemap_cache_path(cache_root, calibration)
        if cached.is_file():
            return cached
    return None
