"""Test-only Hunt telemetry. Store timings and map IDs, never screen or keyboard data."""
import csv
from dataclasses import dataclass, field
from datetime import datetime
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from . import __version__
from .instance import OVERLAY_TITLE, windows_with_title

LAYER_COLUMNS = ["悬浮窗实例ID", "上次图层地图", "提交图层地图", "提交图层版本", "提交图注数",
                 "首绘图层地图", "首绘图层版本", "首绘图注数", "进程内可见图层窗数", "桌面可见图层窗数"]


BATCH = "环境ID,批次ID,组别,轮次,日期,游戏版本,渡鸦版本,CPU,GPU,显卡驱动,内存GB,分辨率,DPI百分比,刷新率Hz,显示模式,帧率上限,同步设置,画质,屏幕配置,图层,快捷键,模式,就绪模板数,测量方式,录像帧率,阶段,开图请求数,P50毫秒,P95毫秒,P99毫秒,最慢帧毫秒,超两倍预算帧数,总帧数,备注".split(",")
REQUEST = "批次ID,对局ID,请求ID,样本类别,场景,地图真值,真值依据,初始选图,本局首开,是否遮挡采样区,游戏是否开图,预测地图,地标对齐,曾闪错图,按键帧K,游戏地图帧F,图注帧O,关闭帧R,图注消失帧X,地图消失帧Y,实拍开图毫秒,图层出现偏差毫秒,实拍隐藏毫秒,残留毫秒,实际抓取次数,按键派发毫秒,提交耗时毫秒,内部首绘毫秒,内部隐藏毫秒,结果,备注".split(",")
SAMPLE = "请求ID,尝试序号,计划时隙毫秒,相对控制器开始毫秒,采样宽px,采样高px,抓屏毫秒,处理毫秒,合计毫秒,中心或偏移,候选地图,最佳分,次高分,有效块数,需要复核,结果,失败原因".split(",")


def ms(end, start):
    return round((end - start) * 1000, 4) if end is not None and start is not None else None


@dataclass(slots=True)
class Sample:
    slot: int
    start: float | None = None
    grabbed: float | None = None
    end: float | None = None
    width: int | None = None
    height: int | None = None
    path: str = ""
    candidate: str = ""
    best: float | None = None
    second: float | None = None
    blocks: int | None = None
    confirm: bool = False
    result: str = ""
    reason: str = ""

    interface: str = "不确定"
    left: int | None = None
    bottom: int | None = None
    prepared: float | None = None
    center_end: float | None = None
    offset_end: float | None = None

    def deviation(self, request):
        return ms(self.start, request.dispatch + self.slot / 1000)

    def row(self, request, index):
        return [request.id, index, self.slot, ms(self.start, request.dispatch),
                self.width, self.height, ms(self.grabbed, self.start), ms(self.end, self.grabbed),
                ms(self.end, self.start), self.path, self.candidate, self.best, self.second,
                self.blocks, "是" if self.confirm else "否", self.result, self.reason,
                self.interface, self.left, self.bottom, self.deviation(request),
                ms(self.prepared, self.grabbed), ms(self.center_end, self.prepared),
                ms(self.offset_end, self.center_end)]


@dataclass(slots=True)
class Request:
    id: str
    key_down: float | None
    dispatch: float
    initial: str
    mode: str
    templates: int
    resolution: str
    dpi: int
    refresh: float
    samples: list[Sample] = field(default_factory=list)
    prediction: str = ""
    outcome: str = "等待"
    reason: str = ""
    commit: float | None = None
    committed: float | None = None
    painted: float | None = None
    close_key: float | None = None
    hidden: float | None = None
    previous_layer: str = ""
    window_id: str = ""
    submitted: tuple = (None, None, None)
    rendered: tuple = (None, None, None)
    local_windows: int | None = None
    desktop_windows: int | None = None

    interface: str = "未判断"
    negative_frames: int = 0
    auto_reset: bool = False
    shortcut: str = ""
    wheel_status: str = "未尝试"
    wheel_error: int | None = None
    memory_maps: str = ""
    selection_result: str = "未提交"
    final_map: str = ""
    restored: bool = False
    transitions: list[tuple] = field(default_factory=list)

    def transition(self, event, old, new):
        self.transitions.append((self.id, len(self.transitions) + 1, ms(perf_counter(), self.dispatch),
                                 event, old.name, new.name))

    def record_layer(self, overlay):
        self.window_id = overlay.instance_id
        self.submitted = overlay.layer_map_id, overlay.layer_version, overlay.marker_count

    def record_paint(self, overlay):
        from PySide6.QtWidgets import QApplication

        self.rendered = overlay.layer_map_id, overlay.layer_version, overlay.marker_count
        self.local_windows = sum(isinstance(w, type(overlay)) and w.isVisible()
                                 for w in QApplication.topLevelWidgets())
        if QApplication.platformName() == "windows":
            try:
                self.desktop_windows = sum(1 for _ in windows_with_title(OVERLAY_TITLE))
            except OSError:
                pass

    def painted_once(self):
        if self.painted is None:
            self.painted = perf_counter()
            self.outcome = "已首绘"

    def row(self, batch):
        fields = {"批次ID": batch, "请求ID": self.id, "初始选图": self.initial,
                  "预测地图": self.prediction, "实际抓取次数": len(self.samples),
                  "按键派发毫秒": ms(self.dispatch, self.key_down),
                  "提交耗时毫秒": ms(self.committed, self.commit),
                  "内部首绘毫秒": ms(self.painted, self.key_down),
                  "内部隐藏毫秒": ms(self.hidden, self.close_key),
                  "备注": self.reason}
        return [fields.get(k) for k in REQUEST] + [
            self.outcome, self.mode, self.templates, self.resolution, self.dpi, self.refresh,
            ms(self.painted, self.dispatch), ms(self.painted, self.committed),
            self.window_id, self.previous_layer, *self.submitted, *self.rendered,
            self.local_windows, self.desktop_windows,
            self.interface, self.negative_frames, "是" if self.auto_reset else "否",
            self.shortcut, self.wheel_status, self.wheel_error, self.memory_maps, self.selection_result,
            self.final_map or self.initial, "是" if self.restored else "否"]


class DiagnosticBatch:
    limit = 5000

    def __init__(self, receiver):
        self.receiver = receiver
        self.date = datetime.now()
        self.id = self.date.strftime("Hunt-%Y%m%d-%H%M%S-") + uuid4().hex[:8]
        self.requests = []
        self.skipped = 0
        self.registration_failures = 0

    def begin(self, dispatch, initial, mode, count, screen):
        if len(self.requests) >= self.limit:
            self.skipped += 1
            return None
        rect = screen.geometry()
        scale = screen.devicePixelRatio()
        resolution = f"{round(rect.width()*scale)}x{round(rect.height()*scale)}"
        req = Request(f"{self.id}-R{len(self.requests)+1:04}", self.receiver.edge_time,
                      dispatch, initial, mode, count, resolution, round(scale*100), screen.refreshRate())
        self.requests.append(req)
        return req

    def summary(self):
        samples = [s for r in self.requests for s in r.samples]
        for label, values in (
            ("按键派发", [ms(r.dispatch, r.key_down) for r in self.requests]),
            ("采样绝对偏差", [abs(s.deviation(r)) for r in self.requests for s in r.samples if s.start is not None]),
            ("采样预处理", [ms(s.prepared, s.grabbed) for s in samples]),
            ("中心匹配", [ms(s.center_end, s.prepared) for s in samples]),
            ("偏移追加匹配", [ms(s.offset_end, s.center_end) for s in samples]),
            ("局部抓屏", [ms(s.grabbed, s.start) for s in samples]),
            ("图像处理", [ms(s.end, s.grabbed) for s in samples]),
            ("中心识别合计", [ms(s.end, s.start) for s in samples if s.path == "中心"]),
            ("偏移识别合计", [ms(s.end, s.start) for s in samples if s.path == "偏移"]),
            ("提交", [ms(r.committed, r.commit) for r in self.requests]),
            ("首个时隙成功首绘", [ms(r.painted, r.key_down) for r in self.requests
                                   if len(r.samples) == 1 and r.samples[0].slot == 50]),
            ("全部成功首绘", [ms(r.painted, r.key_down) for r in self.requests]),
            ("切图首绘", [ms(r.painted, r.key_down) for r in self.requests if r.initial != r.prediction]),
            ("同图首绘", [ms(r.painted, r.key_down) for r in self.requests if r.initial == r.prediction]),
            ("隐藏", [ms(r.hidden, r.close_key) for r in self.requests]),
        ):
            data = sorted(v for v in values if v is not None)
            yield [label, len(data)] + [data[ceil(p*len(data))-1] if data else None
                                        for p in (.5, .95, .99, 1)]

    def export(self, parent: Path):
        # Publish the folder only after all tables are complete.
        target = parent / (self.id + "-" + uuid4().hex[:6])
        with TemporaryDirectory(dir=parent) as tmp:
            folder = Path(tmp)

            def table(name, header, rows):
                with (folder / f"猎杀实测-{name}.csv").open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow(header)
                    writer.writerows(rows)

            info = {"批次ID": self.id, "日期": self.date.date(), "组别": "B", "渡鸦版本": __version__,
                    "测量方式": "渡鸦内部计时", "开图请求数": len(self.requests),
                    "备注": f"超限未记录 {self.skipped} 次"}
            for title, attr in (("分辨率", "resolution"), ("DPI百分比", "dpi"), ("刷新率Hz", "refresh"),
                                ("模式", "mode"), ("就绪模板数", "templates")):
                values = {getattr(r, attr) for r in self.requests}
                if values:
                    info[title] = values.pop() if len(values) == 1 else "多种"
            table("批次", BATCH + ["记录期间快捷键注册失败次数"],
                  [[info.get(k) for k in BATCH] + [self.registration_failures]])
            table("请求", REQUEST + ["内部状态", "模式", "就绪模板数", "分辨率", "DPI百分比", "刷新率Hz",
                                   "派发至首绘毫秒", "提交返回至首绘毫秒"] + LAYER_COLUMNS +
                  ["末次界面判断", "连续非地图低分次数", "非地图自动复位", "快捷键状态", "滚轮监听", "滚轮系统错误码",
                   "仅内存指纹地图", "选图提交结果", "提交后地图", "已恢复原选图"],
                  (r.row(self.id) for r in self.requests))
            table("状态流转", ["请求ID", "序号", "相对请求毫秒", "事件", "原状态", "新状态"],
                  (row for r in self.requests for row in r.transitions))
            table("采样", SAMPLE + ["界面判断", "左框对比度", "底框对比度", "采样偏差毫秒",
                                "预处理毫秒", "中心匹配毫秒", "偏移追加匹配毫秒"], (s.row(r, i) for r in self.requests for i, s in enumerate(r.samples, 1)))
            table("汇总", ["阶段", "有效计时数", "P50毫秒", "P95毫秒", "P99毫秒", "最大毫秒"], self.summary())
            folder.rename(target)
        return target
