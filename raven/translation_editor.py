import json
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

from .library import Preferences, write_json

BACKUP_FORMAT = "raven-zh-translations"
BACKUP_VERSION = 1


def read_translation_backup(path: Path) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(data, dict) or data.get("format") != BACKUP_FORMAT
            or type(data.get("version")) is not int or data["version"] != BACKUP_VERSION):
        raise ValueError("请选用渡鸦导出的中文资料备份文件。")
    entries = data.get("translations")
    if not isinstance(entries, dict):
        raise ValueError("备份文件缺少中文资料。")
    translations = {}
    for card_id, entry in entries.items():
        if not card_id or not isinstance(entry, dict):
            raise ValueError("备份中存在无效条目。")
        summary, notes, revision = (entry.get(key) for key in ("summary", "notes", "wiki_revision"))
        if not Preferences.valid_translation(summary, notes, revision):
            raise ValueError(f"条目「{card_id}」的简介、补充说明或 Wiki 修订号无效。")
        translations[card_id] = dict(summary=summary, notes=notes, wiki_revision=revision)
    return translations


class TranslationPanel(QWidget):
    def __init__(self, cards, preferences):
        super().__init__()
        self.cards = cards
        self.preferences = preferences
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setAccessibleName("搜索要编辑的条目")
        self.search.setPlaceholderText("搜索中文名、英文名或别名")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.entries = QListWidget()
        self.entries.setObjectName("entries")
        self.entries.setAccessibleName("可编辑条目")
        self.entries.setMinimumHeight(140)
        layout.addWidget(self.entries, 1)
        actions = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("subtitle")
        actions.addWidget(self.status, 1)
        import_button = QPushButton("导入备份")
        import_button.clicked.connect(self.import_backup)
        actions.addWidget(import_button)
        self.export_button = QPushButton("导出备份")
        self.export_button.setEnabled(bool(self.preferences.translations))
        self.export_button.clicked.connect(self.export_backup)
        actions.addWidget(self.export_button)
        self.edit = QPushButton("编辑所选")
        self.edit.setObjectName("toggle")
        actions.addWidget(self.edit)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.refresh)
        self.entries.currentRowChanged.connect(lambda row: self.edit.setEnabled(row >= 0))
        self.entries.itemActivated.connect(self.open_editor)
        self.edit.clicked.connect(self.open_editor)
        self.preferences.translation_changed.connect(
            lambda _: self.export_button.setEnabled(bool(self.preferences.translations))
        )
        self.refresh()

    def refresh(self):
        self.matches = [card for card in self.cards if card.matches(self.search.text())]
        self.entries.clear()
        self.entries.addItems([f"{card.name}  ·  {card.english_name}" for card in self.matches])
        self.entries.setCurrentRow(0)
        self.edit.setEnabled(bool(self.matches))
        self.status.setText(f"{len(self.matches)} 个条目" if self.matches else "未找到条目")

    def open_editor(self):
        row = self.entries.currentRow()
        if row < 0:
            return
        card = self.matches[row]
        dialog = TranslationDialog(card, self.preferences, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.status.setText(f"已保存「{card.name}」")
        dialog.deleteLater()

    def export_backup(self):
        filename, _ = QFileDialog.getSaveFileName(
            self, "导出中文资料备份", f"RAVEN-中文资料-{date.today().isoformat()}.json", "JSON 文件 (*.json)"
        )
        if not filename:
            return
        path = Path(filename)
        try:
            if path.resolve() == self.preferences.path.resolve():
                raise ValueError("请选择其他文件名，避免覆盖渡鸦的用户配置。")
            write_json(path, {
                "format": BACKUP_FORMAT, "version": BACKUP_VERSION,
                "translations": self.preferences.translations,
            })
        except (OSError, ValueError) as error:
            self.show_backup_message("导出失败", str(error))
            return
        self.status.setText(f"已导出 {len(self.preferences.translations)} 条翻译")

    def import_backup(self):
        filename, _ = QFileDialog.getOpenFileName(self, "导入中文资料备份", "", "JSON 文件 (*.json)")
        if not filename:
            return
        try:
            entries = read_translation_backup(Path(filename))
        except (OSError, ValueError) as error:
            self.show_backup_message("导入失败", str(error))
            return
        known = {card.id for card in self.cards}
        skipped = entries.keys() - known
        local = self.preferences.translations
        changes = {key: value for key, value in entries.items()
                   if key in known and local.get(key) != value}
        overwrites = [
            (card, local[card.id], changes[card.id])
            for card in self.cards if card.id in local and card.id in changes
        ]
        additions = {key: value for key, value in changes.items() if key not in local}
        if not changes:
            details = f"没有新增或变更的译文，跳过 {len(skipped)} 条未知条目。"
            self.show_backup_message("没有需要导入的修改", details)
            return
        prompt = ImportConfirmation(len(additions), len(skipped), overwrites, self)
        applied = None
        if prompt.exec() == QDialog.DialogCode.Accepted:
            applied = {**additions, **prompt.selected_overwrites()}
        prompt.deleteLater()
        if not applied:
            return
        if self.preferences.merge_translations(applied):
            self.status.setText(f"已导入 {len(applied)} 条翻译")
        else:
            self.show_backup_message("导入失败", "无法保存，请检查用户配置目录的写入权限。")

    def show_backup_message(self, title, details):
        message = QMessageBox(self)
        message.setWindowTitle(title)
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.setText(details)
        message.exec()


class ImportConfirmation(QDialog):
    def __init__(self, added, skipped, overwrites, parent=None):
        super().__init__(parent)
        self.added = added
        self.skipped = skipped
        self.overwrites = overwrites
        self.setWindowTitle("导入中文资料")
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        if overwrites:
            self.table = QTableWidget(len(overwrites), 3)
            self.table.setObjectName("translationConflicts")
            self.table.setAccessibleName("待确认的冲突条目")
            self.table.setHorizontalHeaderLabels(("勾选要覆盖的条目", "本地 Wiki 修订号", "备份 Wiki 修订号"))
            self.table.verticalHeader().hide()
            self.table.verticalHeader().setDefaultSectionSize(32)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            header = self.table.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            for index, (card, local, backup) in enumerate(overwrites):
                for column, value in enumerate((card.name, str(local["wiki_revision"]), str(backup["wiki_revision"]))):
                    item = QTableWidgetItem(value)
                    if column == 0:
                        item.setCheckState(Qt.CheckState.Unchecked)
                    else:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(index, column, item)
            self.table.setFixedHeight(header.sizeHint().height() + min(len(overwrites), 5) * 32 + 4)
            layout.addWidget(self.table)
            comparison = QHBoxLayout()
            self.local_text = self.add_comparison(comparison, "本地译文")
            self.backup_text = self.add_comparison(comparison, "备份译文")
            layout.addLayout(comparison, 1)
            self.table.currentCellChanged.connect(self.show_comparison)
            self.table.setCurrentCell(0, 0)
            self.resize(780, 480)

        buttons = QDialogButtonBox()
        self.confirm = buttons.addButton("确认导入", QDialogButtonBox.ButtonRole.AcceptRole)
        self.confirm.setAutoDefault(False)
        self.cancel = buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        self.cancel.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if overwrites:
            self.table.itemChanged.connect(self.update_selection)
        self.update_selection()
        self.cancel.setFocus()

    @staticmethod
    def add_comparison(layout, label):
        column = QVBoxLayout()
        column.addWidget(QLabel(label))
        reader = QTextBrowser()
        reader.setAccessibleName(label)
        reader.setObjectName("translationComparison")
        reader.setMinimumHeight(125)
        column.addWidget(reader, 1)
        layout.addLayout(column, 1)
        return reader

    def show_comparison(self, row):
        if row < 0:
            return
        _, local, backup = self.overwrites[row]
        for reader, entry in ((self.local_text, local), (self.backup_text, backup)):
            summary = escape(entry["summary"]).replace("\n", "<br>")
            notes = escape(entry["notes"]).replace("\n", "<br>") or "（无）"
            reader.setHtml(f"<b>中文简介</b><p>{summary}</p><b>补充说明</b><p>{notes}</p>")

    def selected_overwrites(self):
        return {
            card.id: backup for row, (card, _, backup) in enumerate(self.overwrites)
            if self.table.item(row, 0).checkState() == Qt.CheckState.Checked
        }

    def update_selection(self):
        selected = len(self.selected_overwrites())
        self.summary.setText(
            f"将新增 {self.added} 条，覆盖 {selected} / {len(self.overwrites)} 条，"
            f"跳过 {self.skipped} 条未知条目。"
        )
        self.confirm.setEnabled(bool(self.added or selected))


class TranslationDialog(QDialog):
    def __init__(self, card, preferences, parent=None):
        super().__init__(parent)
        self.card = card
        self.preferences = preferences
        current = preferences.translated_card(card)
        self.setWindowTitle(f"编辑中文资料 · {card.name}")
        self.resize(560, 390)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.summary = QPlainTextEdit(current.summary)
        self.summary.setMaximumHeight(100)
        self.notes = QPlainTextEdit(current.notes)
        self.revision = QLineEdit(str(current.wiki_revision))
        self.revision.setMaxLength(20)
        form.addRow("中文简介", self.summary)
        form.addRow("补充说明", self.notes)
        form.addRow("Wiki 修订号", self.revision)
        layout.addLayout(form, 1)
        hint = QLabel("填写本次翻译参考的 Wiki 版本号，即页面固定链接中的 oldid。")
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")
        layout.addWidget(hint)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setObjectName("status")
        self.feedback.hide()
        layout.addWidget(self.feedback)

        actions = QHBoxLayout()
        source = QPushButton("打开 Wiki 编辑历史 ↗")
        page = quote(card.wiki_page)
        source.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(f"https://huntshowdown.wiki.gg/wiki/{page}?action=history")))
        actions.addWidget(source)
        actions.addStretch()
        buttons = QDialogButtonBox()
        cancel = buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setAutoDefault(False)
        save = buttons.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole)
        save.setObjectName("toggle")
        save.setAutoDefault(False)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        actions.addWidget(buttons)
        layout.addLayout(actions)
        self.initial = self.values()

    def values(self):
        return self.summary.toPlainText(), self.notes.toPlainText(), self.revision.text().strip()

    def reject(self):
        if self.values() != self.initial:
            discard = QMessageBox.question(
                self, "放弃修改", "放弃这次尚未保存的修改？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if discard != QMessageBox.StandardButton.Yes:
                return
        super().reject()

    def save(self):
        summary, notes, entered_revision = self.values()
        revision = int(entered_revision) if entered_revision.isascii() and entered_revision.isdecimal() else 0
        if not summary.strip():
            self.feedback.setText("请填写中文简介。")
            self.summary.setFocus()
        elif revision <= 0:
            self.feedback.setText("Wiki 修订号必须是正整数。")
            self.revision.setFocus()
        elif self.preferences.save_translation(self.card, summary, notes, revision):
            self.accept()
            return
        else:
            self.feedback.setText("保存失败，请检查用户配置目录的写入权限。")
        self.feedback.show()
