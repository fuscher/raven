from PySide6.QtWidgets import QCheckBox, QWidget, QGridLayout, QLabel, QPushButton, QHBoxLayout, QVBoxLayout

from .wiki import WikiCache


class CachePanel(QWidget):
    def __init__(self, cache: WikiCache, parent):
        super().__init__(parent)
        self.cache = cache
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        self.summary = QLabel()
        self.summary.setObjectName("subtitle")
        layout.addWidget(self.summary)
        grid = QGridLayout()
        grid.setVerticalSpacing(12)
        layout.addLayout(grid)
        self.rows = {}
        for i, (section, group) in enumerate(cache.groups.items()):
            box = QCheckBox(f"{section}  ·  {len(group)}")
            box.setChecked(section not in cache.saved or section in cache.failed)
            label = QLabel()
            grid.addWidget(box, i, 0)
            grid.addWidget(label, i, 1)
            self.rows[section] = box, label
            box.toggled.connect(self.refresh)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.all_button = QPushButton("全选")
        self.all_button.clicked.connect(self.select_all)
        actions.addWidget(self.all_button)
        actions.addStretch()
        self.download = QPushButton("更新所选")
        self.download.setObjectName("toggle")
        self.download.clicked.connect(lambda: cache.start(self.selected()))
        actions.addWidget(self.download)
        cache.changed.connect(self.refresh)
        self.refresh()

    def selected(self):
        return [s for s, (box, _) in self.rows.items() if box.isChecked()]

    def select_all(self):
        checked = len(self.selected()) != len(self.rows)
        for box, _ in self.rows.values():
            box.setChecked(checked)

    def refresh(self):
        cache = self.cache
        self.summary.setText(f"Wiki 英文简介已缓存 {len(cache.saved)} / {len(cache.groups)} 个板块")
        for section, (box, label) in self.rows.items():
            box.setEnabled(not cache.queue)
            state = cache.saved.get(section, {}).get("updated", "未缓存").replace("T", " ")
            if section in cache.queue:
                state = "正在更新…" if cache.queue[0] == section else "等待更新"
            elif section in cache.failed:
                state = "更新失败 · " + state
            label.setText(state)
        self.all_button.setText("取消全选" if len(self.selected()) == len(self.rows) else "全选")
        self.all_button.setEnabled(not cache.queue)
        self.download.setEnabled(bool(self.selected()) and not cache.queue)
