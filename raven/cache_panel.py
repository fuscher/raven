from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QVBoxLayout, QWidget,
)

from .theme import active_palette, glyph
from .wiki import WikiCache


class SettingsCheckBox(QCheckBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
            with QPainter(self) as painter:
                glyph("check", active_palette().ink).paint(painter, rect)


class CachePanel(QWidget):
    def __init__(self, cache: WikiCache, parent):
        super().__init__(parent)
        self.cache = cache
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.summary = QLabel()
        self.summary.setObjectName("cacheCount")
        actions.addWidget(self.summary)
        actions.addStretch()
        self.all_button = QPushButton("全选")
        self.all_button.clicked.connect(self.select_all)
        actions.addWidget(self.all_button)
        self.download = QPushButton("更新所选")
        self.download.setObjectName("toggle")
        self.download.clicked.connect(lambda: cache.start(self.selected()))
        actions.addWidget(self.download)
        table = QWidget()
        table.setObjectName("cacheRows")
        # Let the panel shrink below the two-column minimum before reflow.
        table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.grid = QGridLayout(table)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(2)
        layout.addWidget(table)
        self.rows = {}
        for section, group in cache.groups.items():
            box = SettingsCheckBox(f"{section}  ·  {len(group)}")
            box.setChecked(section not in cache.saved or section in cache.failed)
            box.toggled.connect(self.refresh)
            label = QLabel()
            label.setObjectName("cacheState")
            row = QHBoxLayout()
            row.setContentsMargins(0, 3, 0, 3)
            row.addWidget(box)
            row.addStretch()
            row.addWidget(label)
            self.rows[section] = box, label
            self.grid.addLayout(row, len(self.rows) - 1, 0)
        self.columns = 1
        cache.changed.connect(self.refresh)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        columns = 2 if self.width() >= 560 else 1
        if self.columns == columns:
            return
        self.columns = columns
        rows = [self.grid.takeAt(0) for _ in range(self.grid.count())]
        for index, row in enumerate(rows):
            self.grid.addLayout(row, index // columns, index % columns)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, columns - 1)

    def selected(self):
        return [s for s, (box, _) in self.rows.items() if box.isChecked()]

    def select_all(self):
        checked = len(self.selected()) != len(self.rows)
        for box, _ in self.rows.values():
            box.setChecked(checked)

    def refresh(self):
        cache = self.cache
        self.summary.setText(f"已缓存 {len(cache.saved)} / {len(cache.groups)}")
        for section, (box, label) in self.rows.items():
            box.setEnabled(not cache.queue)
            state = cache.saved.get(section, {}).get("updated", "未缓存").replace("T", " ")
            if section in cache.queue:
                state = "正在更新…" if cache.queue[0] == section else "等待更新"
            elif section in cache.failed:
                state = "更新失败 · " + state
            failed = section in cache.failed and section not in cache.queue
            label.setToolTip(state)
            label.setText("更新失败" if failed else state.split(" ")[0])
            name = "cacheFailure" if failed else "cacheState"
            if label.objectName() != name:
                label.setObjectName(name)
                label.style().unpolish(label)
                label.style().polish(label)
        self.all_button.setText("取消全选" if len(self.selected()) == len(self.rows) else "全选")
        self.all_button.setEnabled(not cache.queue)
        self.download.setEnabled(bool(self.selected()) and not cache.queue)
