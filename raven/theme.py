"""Shared Qt palette, widget styles and scalable interface glyphs.

The palettes keep the three established RAVEN identities -- copper, atlas and
signal -- but expose a small set of semantic tokens so widgets never have to
invent one-off colours.  ``radius`` remains the default card radius; the
``radius_sm`` / ``radius_lg`` pair gives controls and large surfaces their own
step in the same scale.
"""
from dataclasses import dataclass, asdict
from functools import lru_cache
from string import Template

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import ASSETS_DIR


@dataclass(frozen=True)
class Palette:
    bg: str
    panel: str
    field: str
    line: str
    text: str
    muted: str
    accent: str
    selected: str
    hover: str
    ink: str
    radius: int
    # Semantic additions.  Defaults keep the dataclass backwards compatible
    # with the original eleven-field positional definition.
    panel_alt: str = "#16181b"
    sunken: str = "#101214"
    line_strong: str = "#44484d"
    accent_soft: str = "#2a2118"
    danger: str = "#cf6f62"
    success: str = "#8fbf8f"
    radius_sm: int = 4
    radius_lg: int = 10


PALETTES = {
    "copper": Palette(
        bg="#0f1113", panel="#17191c", field="#1f2226", line="#2f3338",
        text="#f2ece2", muted="#9b9d9f", accent="#e2ad71", selected="#3a2c1e",
        hover="#232629", ink="#1c1308", radius=7,
        panel_alt="#131518", sunken="#121416", line_strong="#45494f",
        accent_soft="#2b2218", danger="#cf6f62", success="#8fbf8f",
        radius_sm=4, radius_lg=10,
    ),
    "atlas": Palette(
        bg="#ecebe5", panel="#fbfaf6", field="#f4f2eb", line="#d7d6cc",
        text="#1e2b28", muted="#5f6f69", accent="#13695c", selected="#d9ece4",
        hover="#e8ece5", ink="#ffffff", radius=9,
        panel_alt="#f6f4ed", sunken="#f0eee6", line_strong="#b7bcb2",
        accent_soft="#e2efe9", danger="#a5453b", success="#2c7a55",
        radius_sm=5, radius_lg=13,
    ),
    "signal": Palette(
        bg="#070d17", panel="#0e1725", field="#142134", line="#22374a",
        text="#e3f2fb", muted="#90a9c1", accent="#4fd8c6", selected="#10333c",
        hover="#162a3d", ink="#04201f", radius=3,
        panel_alt="#0b1420", sunken="#0a111d", line_strong="#34516a",
        accent_soft="#0d2c30", danger="#e0786b", success="#3ee6a8",
        radius_sm=2, radius_lg=6,
    ),
}

_QSS = Template("""
/* ---------- base ---------- */
QWidget { background: $bg; color: $text; font-family: "Microsoft YaHei UI"; font-size: 14px;
          selection-background-color: $accent; selection-color: $ink; }
QDialog { background: $bg; }
QDialog#ravenDialog { background: transparent; border: none; }
QWidget#dialogHeader { background: $panel; border-bottom: 1px solid $line;
    border-top-left-radius: ${window_radius_inner}px; border-top-right-radius: ${window_radius_inner}px; }
QLabel#dialogTitle { font-size: 13px; font-weight: bold; }
QLabel#dialogMessage { font-size: 14px; }
QLabel#dialogDetail { color: $muted; font-size: 13px; }
QLabel, QCheckBox, QRadioButton, QTabBar { background: transparent; }
QFrame#rule { background: $line; border: none; max-height: 1px; }

/* ---------- window chrome ---------- */
QWidget#headerBar { background: $panel; border-bottom: 1px solid $line;
    border-top-left-radius: ${window_radius_inner}px; border-top-right-radius: ${window_radius_inner}px; }
QWidget#headerBar[maximizedWindow="true"], QFrame#tarkovNav[maximizedWindow="true"] {
    border-top-left-radius: 0; border-top-right-radius: 0; border-bottom-left-radius: 0; }
QWidget#windowBody { background: transparent; }
QWidget#headerBrand, QWidget#headerActions { background: transparent; }
QFrame#appHeader { background: $bg; border-bottom: 1px solid $line; }
QWidget#gameSwitch {
    background: $sunken; border: 1px solid $line_strong; border-radius: ${radius}px;
}
QPushButton#gameSwitchButton {
    background: transparent; color: $muted; border: 1px solid transparent;
    border-radius: ${radius_sm}px; padding: 0 6px; font-size: 12px; font-weight: bold;
}
QPushButton#gameSwitchButton:hover { background: $hover; color: $text; }
QPushButton#gameSwitchButton:checked { background: $selected; color: $accent; }
QPushButton#gameSwitchButton:focus { border-color: $accent; }
QLabel#headerMeta { color: $muted; font-size: 11px; }

/* ---------- type ---------- */
QLabel#name { font-size: 20px; font-weight: bold; }
QLabel#pageTitle { font-size: 17px; font-weight: bold; }
QLabel#mapTitle, QLabel#indexTitle { font-weight: bold; }
QLabel#indexTitle { font-size: 13px; }
QLabel#groupLabel { color: $muted; font-size: 12px; font-weight: bold; }
QLabel#sectionLabel { color: $text; font-size: 13px; font-weight: bold; }
QLabel#subtitle, QLabel#shortcut, QLabel#details, QLabel#indexCount,
QLabel#entrySources, QLabel#fieldHint, QLabel#pageDescription { color: $muted; }
QLabel#shortcut, QLabel#indexCount, QLabel#entrySources, QLabel#fieldHint { font-size: 12px; }
QLabel#pageDescription { font-size: 13px; }
QWidget#statusLine { background: transparent; }
QLabel#statusText { font-size: 12px; }
QLabel#cacheCount { color: $accent; font-size: 12px; font-weight: bold; }
QProgressBar#cacheTrack { background: $line_strong; border: none; border-radius: 2px; }
QProgressBar#cacheTrack::chunk { background: $accent; border-radius: 2px; }
QLabel#emptyTitle { font-size: 15px; font-weight: bold; }
QLabel#emptyHint { color: $muted; font-size: 12px; }
QLabel#badge { background: $accent_soft; color: $accent; border: 1px solid $accent;
               border-radius: ${radius_sm}px; padding: 1px 7px; font-size: 11px; font-weight: bold; }
QLabel#artworkPreview { border: 1px dashed $line_strong; border-radius: ${radius_sm}px;
                        color: $muted; font-size: 12px; padding: 6px; }
QLabel#artworkPreview[cached="true"] { border-style: solid; border-color: $line; }
QLabel#artworkPreview:focus { border-color: $accent; }

/* ---------- buttons ---------- */
QPushButton, QToolButton, QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit, QKeySequenceEdit {
    background: $field; border: 1px solid $line; border-radius: ${radius_sm}px; padding: 6px 11px; }
QLineEdit { placeholder-text-color: $muted; }
QPushButton:hover, QToolButton:hover, QComboBox:hover, QLineEdit:hover, QDoubleSpinBox:hover,
QPlainTextEdit:hover, QKeySequenceEdit:hover { background: $hover; border-color: $line_strong; }
QPushButton:pressed, QToolButton:pressed { background: $sunken; }
QPushButton:checked, QToolButton:checked { background: $accent_soft; color: $accent; border-color: $accent; }
QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QToolButton:focus,
QComboBox:focus, QDoubleSpinBox:focus, QKeySequenceEdit:focus { border-color: $accent; }
QPushButton:disabled, QToolButton:disabled, QLineEdit:disabled, QComboBox:disabled,
QDoubleSpinBox:disabled { color: $muted; background: $sunken; border-color: $line; }

QPushButton#toggle, QPushButton#primary { background: $accent; color: $ink;
    border: 1px solid $accent; font-weight: bold; }
QPushButton#toggle:hover, QPushButton#primary:hover { border-color: $text; }
QPushButton#toggle:focus, QPushButton#primary:focus { border-color: $text; }
QPushButton#toggle:pressed, QPushButton#primary:pressed { border-color: $ink; }
QPushButton#weaponDownload { background: $accent; color: $ink; font-weight: bold;
    border: 1px solid $accent; padding: 4px 8px; margin-right: 6px; font-size: 13px; }
QPushButton#weaponDownload:hover, QPushButton#weaponDownload:focus { border-color: $text; }
QPushButton#weaponDownload:pressed { border-color: $ink; }
QPushButton#weaponDownload:disabled { background: $accent_soft; color: $accent; }

QPushButton#quietButton, QToolButton#quietButton { background: transparent; border-color: transparent;
    color: $muted; padding: 4px 7px; }
QPushButton#quietButton:hover, QToolButton#quietButton:hover { background: $hover; color: $text; }
QPushButton#quietButton:checked, QToolButton#quietButton:checked { background: $accent_soft;
    color: $accent; border-color: transparent; }

QPushButton#mapAction { background: $panel; border-radius: ${radius_sm}px; padding: 0 8px; font-size: 13px; }
QPushButton#mapAction:hover:enabled { background: $hover; }
QPushButton#mapAction:pressed:enabled, QPushButton#mapAction:disabled { background: $sunken; }

QPushButton#dangerButton { background: transparent; border-color: $line; color: $danger; }
QPushButton#dangerButton:hover { border-color: $danger; background: $sunken; }

QPushButton#themeChoice { padding: 0; background: $panel; border: 1px solid $line;
    border-radius: ${radius}px; color: $muted; font-size: 12px; }
QPushButton#themeChoice:hover { border-color: $line_strong; background: $panel; }
QPushButton#themeChoice:checked { border: 2px solid $accent; color: $text; font-weight: bold; }
QLabel#themeLabel { color: $muted; font-size: 12px; }
QLabel#themeLabel[active="true"] { color: $accent; font-weight: bold; }
QPushButton#articleLanguage { padding: 3px 9px; background: transparent; border-color: transparent;
    color: $muted; }
QPushButton#articleLanguage:hover { background: $hover; color: $text; }
QPushButton#articleLanguage:checked { background: $accent_soft; color: $accent; font-weight: bold; }
QPushButton#articleLanguage:focus { border-color: $accent; }
QPushButton#saveEntry, QPushButton#sourceToggle, QPushButton#jumpButton, QToolButton#indexSort {
    padding: 3px 5px; font-size: 12px; color: $muted; border: 1px solid transparent; background: transparent; }
QPushButton#saveEntry:hover, QPushButton#sourceToggle:hover, QPushButton#jumpButton:hover,
QToolButton#indexSort:hover { background: $hover; color: $accent; }
QPushButton#saveEntry:focus, QPushButton#sourceToggle:focus, QPushButton#jumpButton:focus,
QToolButton#indexSort:focus { border-color: $accent; }
QToolButton#indexSort::menu-indicator { image: none; width: 0; }
QPushButton#indexToggle { padding: 0; }
QComboBox#curveAmmo { padding: 3px 7px; font-size: 12px; }
QPushButton#articleLanguage { background: $field; padding: 4px 8px; font-size: 12px; }
QPushButton#articleLanguage:checked { background: $accent_soft; color: $accent; }
QWidget#navigationStage, QWidget#indexListing { background: transparent; }
QPushButton#categorySwitch {
    background: $accent_soft; color: $accent; border: 1px solid $line_strong;
    border-radius: 5px; font-weight: bold; text-align: left; padding: 0 8px;
}
QPushButton#categorySwitch:hover, QPushButton#categorySwitch:focus { border-color: $accent; }
QPushButton#captionButton, QPushButton#captionClose {
    background: transparent; border: 1px solid transparent; border-radius: 0; padding: 0; }
QPushButton#captionButton:hover { background: $hover; }
QPushButton#captionClose:hover { background: #af3342; color: white; }
QPushButton#captionButton:focus, QPushButton#captionClose:focus { border-color: $accent; }

/* ---------- popups ---------- */
QToolTip, QMenu { color: $text; background: $panel_alt; border: 1px solid $line; padding: 5px; }
QMenu::item { padding: 7px 28px 7px 11px; border-radius: ${radius_sm}px; }
QMenu::item:selected { background: $selected; color: $accent; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $line; margin: 4px 6px; }

/* ---------- tabs ---------- */
QTabWidget::pane { border: 0; top: 0; }
QTabWidget::tab-bar { left: 0; }
QTabBar { background: transparent; }
QTabBar::tab { color: $muted; background: transparent; padding: 10px 14px;
    border: none; border-bottom: 2px solid transparent; }
QTabBar#headerTabs::tab, QTabBar#mapTabs::tab { padding: 9px 12px; border: none; }
QTabBar#headerTabs::tab { min-width: 60px; }
QTabBar#mapTabs::tab { min-width: 86px; }
QTabBar::tab:hover { color: $text; }
QTabBar::tab:selected { color: $text; font-weight: bold; }

/* ---------- settings ---------- */
QLabel#settingVersion { font-size: 13px; }
QWidget#settingsPage QLabel#pageTitle { font-size: 20px; }
QWidget#settingsPage QLabel#sectionLabel { color: $accent; font-size: 14px; }
QWidget#settingsPage QLabel#subtitle, QLabel#cacheState { color: $muted; font-size: 12px; }
QLabel#shortcutError, QLabel#cacheFailure { color: $danger; font-size: 12px; }
QWidget#settingsPage QKeySequenceEdit#shortcutEditor {
    min-height: 0; background: $field; padding: 0; border: 1px solid $line_strong; }
QWidget#settingsPage QKeySequenceEdit#shortcutEditor QLineEdit {
    background: transparent; border: none; padding: 0; font-size: 13px; }
QWidget#settingsPage QKeySequenceEdit#shortcutEditor:focus { border-color: $accent; }
QWidget#settingsPage QKeySequenceEdit#shortcutEditor[saved="true"] { border-color: $success; }
QPushButton#settingReset, QPushButton#quietDanger, QPushButton#diagnosticHeader {
    background: transparent; border: 1px solid transparent; color: $muted; padding: 4px 6px; }
QPushButton#settingReset:hover, QPushButton#diagnosticHeader:hover { background: $hover; color: $text; }
QPushButton#quietDanger:hover { background: $hover; color: $danger; }
QPushButton#diagnosticHeader { text-align: left; padding: 7px 0; }
QPushButton#settingReset:focus, QPushButton#quietDanger:focus,
QPushButton#diagnosticHeader:focus { border-color: $accent; }
QTabBar#responseMode::tab { min-width: 46px; padding: 6px 8px; border: none; }
QWidget#cacheRows QCheckBox { font-size: 13px; }
QWidget#settingsPage QLineEdit#cacheLocation { font-size: 12px; padding: 6px; }

/* ---------- inputs & lists ---------- */
QComboBox { min-width: 86px; }
QDoubleSpinBox { min-width: 56px; padding: 4px 6px; }
QComboBox QAbstractItemView { background: $panel_alt; border: 1px solid $line;
    selection-background-color: $selected; selection-color: $accent; padding: 4px; outline: 0; }
QCheckBox { spacing: 9px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid $line_strong;
    border-radius: ${radius_sm}px; background: $field; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }

QTextBrowser { background: transparent; border: 0; }
QTextBrowser#reader { font-size: 16px; }
QTextBrowser#translationComparison { background: $panel; border: 1px solid $line;
    border-radius: ${radius}px; }

QListWidget, QListView#mapSuggestions, QTreeWidget#mapLegend, QTableView {
    background: $panel; border: 1px solid $line; border-radius: ${radius}px; outline: 0; }
QListWidget#results { border: none; background: transparent; }
QListWidget#index { background: transparent; border: none; padding: 4px; }
QTableView#translations { font-size: 13px; border-radius: ${radius_sm}px; }
QTableView#translations:focus { border-color: $accent; }
QTableView#translations QHeaderView::section {
    background: $panel_alt; padding: 0 8px 0 12px; font-weight: bold; }
QTableView#translations QHeaderView::section:hover { background: $hover; color: $text; }
QListWidget::item, QListView#mapSuggestions::item, QTreeWidget#mapLegend::item { padding: 5px 7px; }
QListWidget::item:selected, QListView#mapSuggestions::item:selected, QTreeWidget#mapLegend::item:selected {
    background: $selected; color: $accent; }

QListWidget#settingsNav { background: transparent; border: none; padding: 0; }

QHeaderView::section { background: $panel_alt; color: $muted; border: none;
    border-bottom: 1px solid $line; padding: 6px 8px; font-size: 12px; }
QTableWidget#translationConflicts { selection-background-color: $selected; selection-color: $accent; }
QTableWidget#translationConflicts::indicator { width: 14px; height: 14px; border: 1px solid $muted;
    border-radius: 3px; }
QTableWidget#translationConflicts::indicator:checked { background: $accent; border: 3px solid $selected;
    width: 10px; height: 10px; }

QFrame#index, QWidget#mapTools { background: $panel; border: 1px solid $line;
    border-radius: ${radius}px; }
QTabBar#mapToolTabs::tab { min-width: 64px; padding: 6px 8px; border: none; }
QToolButton#mapFloat { background: $map_float; padding: 0; border: 1px solid $line_strong; }
QToolButton#mapFloat:hover { background: $hover; }
QToolButton#mapFloat:focus { border-color: $accent; }
QTreeWidget#mapLegend::indicator:unchecked, QTreeWidget#markerCategories::indicator:unchecked {
    background: $field; border: 1px solid $line_strong; border-radius: 3px; width: 13px; height: 13px; }
QTreeWidget#mapLegend { background: transparent; border: none; outline: 0; font-size: 13px; }
QTreeWidget#mapLegend::item { padding: 0 2px; height: 32px; }
QTreeWidget#mapLegend::item:hover:!selected { background: $hover; }
QTreeWidget#markerCategories { background: transparent; border: none; outline: 0; font-size: 13px;
    padding-right: 4px; }
QTreeWidget#markerCategories::item { padding: 0; }
QTreeWidget#markerCategories::item:middle, QTreeWidget#mapLegend::item:last { padding-right: 7px; }
QTreeWidget#markerCategories::item:hover:!selected { background: $hover; }
QTreeWidget#markerCategories::item:selected { background: $selected; color: $accent; }
QTreeWidget#markerCategories::item:selected:first { border-left: 2px solid $accent; }
QLabel#markerEmpty, QLabel#markerCount { color: $muted; font-size: 12px; }
QLabel#markerEmpty { padding: 6px 0; }
QFrame#markerActions { border-top: 1px solid $line; }
QToolButton#markerTool, QToolButton#markerDelete { background: transparent; border: 1px solid transparent; padding: 0; }
QToolButton#markerTool:hover, QToolButton#markerDelete:hover { background: $hover; }
QToolButton#markerTool:focus, QToolButton#markerDelete:focus { border-color: $accent; }
QToolButton#markerDelete:hover { border-color: $danger; }
QPushButton#markerAction { background: $accent_soft; color: $accent; padding: 0 6px; }
QPushButton#markerAction:hover, QPushButton#markerAction:focus,
QPushButton#markerAction:checked { border-color: $accent; }
QSlider::groove:horizontal { height: 4px; background: $field; border: 1px solid $line;
    border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -6px 0; border-radius: 7px;
    background: $accent; border: 1px solid $accent; }
QSlider::handle:horizontal:hover { border-color: $text; }
QGraphicsView#mapView { background: $sunken; border: 1px solid $line;
    border-radius: ${radius}px; }
QFrame#card { background: transparent; border: none; }
QFrame#panel { background: $panel; border: 1px solid $line; border-radius: ${radius}px; }

/* ---------- tarkov workspace ---------- */
QWidget#tarkovShell { background: transparent; }
QWidget#tarkovContentWrap { background: transparent; }
QFrame#tarkovNav { background: $panel; border: none; border-right: 1px solid $line;
    border-bottom-left-radius: ${window_radius_inner}px; }
QPushButton#tarkovNavButton { background: transparent; color: $muted;
    border: 0; border-left: 2px solid transparent; border-radius: 0; padding: 0; }
QPushButton#tarkovNavButton:hover { background: $hover; }
QPushButton#tarkovNavButton:checked { background: $accent_soft;
    border-left: 2px solid $accent; }
QPushButton#tarkovNavButton:checked:hover { background: $accent_soft;
    border-left-color: $accent; }
QPushButton#tarkovNavButton:focus { border: 1px solid $accent; }
QStackedWidget#tarkovContent { background: transparent; border: none; }
QWidget#tarkovPage { background: transparent; }
QStackedWidget#tarkovMapStack { background: transparent; border: none; }
QWidget#tarkovGalleryView, QWidget#tarkovMapDetail, QWidget#tarkovMapSide { background: transparent; }
QPushButton#tarkovBackButton, QPushButton#tarkovSideButton { background: $field; color: $text;
    border: 1px solid $line; border-radius: ${radius_sm}px; padding: 0 6px;
    font-size: 12px; }
QPushButton#tarkovBackButton:hover, QPushButton#tarkovSideButton:hover {
    background: $hover; border-color: $line_strong; }
QPushButton#tarkovBackButton:pressed, QPushButton#tarkovSideButton:pressed {
    background: $sunken; }
QPushButton#tarkovBackButton:focus, QPushButton#tarkovSideButton:focus {
    border-color: $accent; }
QFrame#tarkovLegendCard { background: $panel; border: 1px solid $line;
    border-radius: ${radius}px; }
QLabel#tarkovLegendTitle { font-size: 14px; font-weight: bold; }
QTreeWidget#tarkovLegendTree { background: transparent; border: none; outline: 0; }
QTreeWidget#tarkovLegendTree::item { padding: 4px 2px; }
QFrame#tarkovMarkerCard { background: $panel; border: 1px solid $line;
    border-radius: ${radius}px; }
QLabel#tarkovMarkerTitle { font-size: 14px; font-weight: bold; }
QTreeWidget#tarkovMarkerTree { background: $sunken; border: 1px solid $line;
    border-radius: ${radius_sm}px; outline: 0; padding: 2px; }
QTreeWidget#tarkovMarkerTree::item { padding: 4px 2px; }
QTreeWidget#tarkovMarkerTree::item:hover:!selected { background: $hover; }
QTreeWidget#tarkovMarkerTree::item:selected { background: $selected; color: $accent; }
QFrame#tarkovMarkerForm { background: $sunken; border: 1px solid $line;
    border-radius: ${radius_sm}px; }
QPushButton#tarkovMarkerButton { background: $field; color: $text; border: 1px solid $line;
    border-radius: ${radius_sm}px; padding: 0 6px; font-size: 12px; }
QPushButton#tarkovMarkerButton:hover { background: $hover; border-color: $line_strong; }
QPushButton#tarkovMarkerButton:pressed { background: $sunken; }
QPushButton#tarkovMarkerButton:focus { border-color: $accent; }
QPushButton#tarkovMarkerButton:disabled { color: $muted; background: $sunken;
    border-color: $line; }
QPushButton#tarkovMarkerSaveButton { background: $accent; color: $ink; border: 1px solid $accent;
    border-radius: ${radius_sm}px; padding: 0 6px; font-size: 12px; font-weight: bold; }
QPushButton#tarkovMarkerSaveButton:hover { border-color: $text; }
QPushButton#tarkovMarkerSaveButton:pressed { border-color: $ink; }
QPushButton#tarkovMarkerSaveButton:focus { border-color: $text; }
QPushButton#tarkovMarkerSaveButton:disabled { color: $muted; background: $sunken;
    border-color: $line; }
QLabel#tarkovMarkerError { color: $danger; font-size: 11px; }
QLabel#tarkovPageTitle { font-size: 17px; font-weight: bold; }
QLabel#tarkovPageDescription { color: $muted; font-size: 13px; }
QFrame#tarkovEmpty { background: $panel; border: 1px dashed $line_strong;
    border-radius: ${radius}px; }
QLabel#tarkovEmptyTitle { font-size: 15px; font-weight: bold; }
QLabel#tarkovEmptyHint { color: $muted; font-size: 12px; }
QScrollArea#tarkovSettingsScroll { background: transparent; border: none; }
QWidget#tarkovSettingsBody { background: transparent; }
QFrame#tarkovSettingsCard { background: $panel; border: 1px solid $line;
    border-radius: ${radius}px; }
QSpinBox#tarkovSettingSpin { background: $field; color: $text; border: 1px solid $line;
    border-radius: ${radius_sm}px; padding: 4px 8px; min-width: 110px; }
QSpinBox#tarkovSettingSpin:hover { border-color: $line_strong; }
QSpinBox#tarkovSettingSpin:focus { border-color: $accent; }
QLabel#tarkovSettingsHint { color: $muted; font-size: 12px; }

/* ---------- tarkov radar overlay ---------- */
QWidget#radarOverlay { background: transparent; }
QWidget#radarControls { background: rgba(8, 12, 16, 210); border-bottom: 1px solid $line;
    border-top-left-radius: 12px; border-top-right-radius: 12px; }
QPushButton#radarControlButton { background: $field; color: $text; border: 1px solid $line;
    border-radius: ${radius_sm}px; padding: 2px 6px; font-size: 11px; }
QPushButton#radarControlButton:hover { background: $hover; border-color: $line_strong; }
QPushButton#radarControlButton:pressed { background: $sunken; }
QPushButton#radarControlButton:focus { border-color: $accent; }
QLabel#radarZoomLabel { color: $text; font-size: 11px; font-weight: bold; }
QPushButton#radarRetryButton { background: $accent; color: $ink; border: 1px solid $accent;
    border-radius: ${radius_sm}px; padding: 4px 10px; font-size: 12px; font-weight: bold; }
QPushButton#radarRetryButton:hover { border-color: $text; }
QPushButton#radarRetryButton:pressed { border-color: $ink; }
QPushButton#radarRetryButton:focus { border-color: $text; }

QProgressBar { background: $sunken; border: 1px solid $line; border-radius: 3px;
    min-height: 6px; max-height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 2px; }

/* ---------- scrollbars ---------- */
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $line_strong; min-height: 28px; border-radius: 3px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $line_strong; min-width: 28px; border-radius: 3px; }
QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QAbstractScrollArea::corner { background: transparent; }
QSizeGrip { background: transparent; }
""")


_ACTIVE_THEME = "copper"


def window_radius(palette: Palette) -> int:
    """Outer window corner radius: subtle, clamped to each theme's scale."""
    return min(8, palette.radius_lg)


def stylesheet(key: str) -> str:
    global _ACTIVE_THEME
    _ACTIVE_THEME = key
    palette = PALETTES[key]
    values = asdict(palette)
    values["map_float"] = "#e6" + palette.panel[1:]
    radius = window_radius(palette)
    values["window_radius"] = radius
    values["window_radius_inner"] = max(0, radius - 1)
    return _QSS.substitute(values)


def active_palette() -> Palette:
    return PALETTES[_ACTIVE_THEME]


_PATHS = {
    "lock": "M5 10H19V21H5ZM8 10V7a4 4 0 0 1 8 0V10M12 14V17",
    "eye-off": "M3 3L21 21M9 5.5Q16 3 22 12L19 16M15 18.5Q8 21 2 12L5 8M10 10a3 3 0 0 0 4 4",
    "grip": "M8 5h.6M15 5h.6M8 12h.6M15 12h.6M8 19h.6M15 19h.6",
    "download": "M12 3V15M7 10L12 15L17 10M4 15V20H20V15",
    "sidebar": "M3 4h18v16H3ZM9 4v16M5.5 8h1M5.5 12h1",
    "book": "M12 6Q7 3 2 5V20Q7 18 12 21Q17 18 22 20V5Q17 3 12 6V21",
    "map": "M3 6L9 3L15 6L21 3V18L15 21L9 18L3 21ZM9 3V18M15 6V21",
    "tarkov-map": "M3 6.5L9 4L15 6.5L21 4V17.5L15 20L9 17.5L3 20ZM9 4V17.5M15 6.5V20",
    "tarkov-tasks": "M4.5 7l1.7 1.7L9.5 5.5M4.5 12l1.7 1.7L9.5 10.5M4.5 17l1.7 1.7L9.5 15.5M12.5 7.5H19.5M12.5 12.5H19.5M12.5 17.5H19.5",
    "tarkov-reference": "M12 6.5C10 4.8 7 4.2 4 5V19C7 18.2 10 18.8 12 20.5C14 18.8 17 18.2 20 19V5C17 4.2 14 4.8 12 6.5ZM12 6.5V20.5",
    "tarkov-settings": "M10.5 3H13.5L14.2 5.4L16.2 6L17.8 4.4L19.6 6.2L18 7.8L18.6 9.8L21 10.5V13.5L18.6 14.2L18 16.2L19.6 17.8L17.8 19.6L16.2 18L14.2 18.6L13.5 21H10.5L9.8 18.6L7.8 18L6.2 19.6L4.4 17.8L6 16.2L5.4 14.2L3 13.5V10.5L5.4 9.8L6 7.8L4.4 6.2L6.2 4.4L7.8 6L9.8 5.4ZM12 8.5A3.5 3.5 0 1 0 12 15.5A3.5 3.5 0 0 0 12 8.5Z",
    "search": "M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0M15 15L21 21",
    "star": "M12 2L15 8.5L22 9.5L17 14.4L18.2 21.5L12 18L5.8 21.5L7 14.4L2 9.5L9 8.5Z",
    "boss": "M8 21V18Q2 17 3 10Q4 3 12 3Q20 3 21 10Q22 17 16 18V21ZM7 10L10 12L7 13ZM17 10L14 12L17 13ZM12 18V21",
    "beast": "M3 4L9 7H15L21 4L19 14L12 21L5 14ZM8 11L10 13M16 11L14 13M10 16H14L12 18Z",
    "trait": "M2 12Q12-2 22 12Q12 26 2 12ZM15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0",
    "item": "M12 2L22 7V17L12 22L2 17V7ZM2 7L12 12L22 7M12 12V22M7 5L17 10",
    "diamond": "M12 2L21 12L12 22L3 12ZM12 8L15 12L12 16L9 12Z",
    "layers": "M12 3L22 8L12 13L2 8ZM2 12L12 17L22 12M2 16L12 21L22 16",
    "pin": "M12 21S5 14.2 5 9a7 7 0 0 1 14 0c0 5.2-7 12-7 12ZM14.6 9a2.6 2.6 0 1 1-5.2 0a2.6 2.6 0 0 1 5.2 0",
    "camera": "M3 7h4l2-3h6l2 3h4v13H3ZM16 13.5a4 4 0 1 1-8 0a4 4 0 0 1 8 0",
    "compass": "M12 2a10 10 0 1 1 0 20a10 10 0 0 1 0-20M15.5 8.5L13 13l-4.5 2.5L11 11Z",
    "chevron": "M9 5l7 7-7 7",
    "chevron-down": "M6 9l6 6 6-6",
    "check": "M5 12.5l4.5 4.5L19 7.5",
    "close": "M6 6l12 12M18 6L6 18",
    "reset": "M4 4v6h6M4 10a8 8 0 1 1 1 7",
    "plus": "M12 5v14M5 12h14",
    "more": "M5 12h.7M11.65 12h.7M18.3 12h.7",
    "edit": "M4 16L16 4l4 4L8 20H4ZM13 7l4 4",
    "trash": "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7",
    "fit": "M3 9V4H8M16 4H21V9M21 15V20H16M8 20H3V15",
    "collapseRight": "M3 4H21V20H3ZM15 4V20M7 9L10 12L7 15",
    "expandRight": "M3 4H21V20H3ZM15 4V20M10 9L7 12L10 15",
    "refresh": "M20 10A8 8 0 1 0 19 16M20 4V10H14",
    "minus": "M5 12h14",
    "sliders": "M4 7h10M18 7h2M4 17h4M12 17h8M16 4v6M9 14v6",
    "keyboard": "M3 6h18v12H3ZM7 10h2M11 10h2M15 10h2M7 14h10",
    "info": "M12 2a10 10 0 1 1 0 20a10 10 0 0 1 0-20M12 11V17M12 7.5V8",
    "warning": "M12 3L22 20H2ZM12 9V14M12 17V17.2",
    "question": "M12 2a10 10 0 1 1 0 20a10 10 0 0 1 0-20M9.5 9.2a2.6 2.6 0 1 1 4 2.2c-.9.5-1.5 1-1.5 2.1M12 16.8V17",
}


@lru_cache(maxsize=96)
def glyph(name: str, color: str, filled: bool = False) -> QIcon:
    fill = color if filled else "none"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{_PATHS[name]}" fill="{fill}" stroke="{color}" stroke-width="1.65" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    icon = QIcon()
    renderer = QSvgRenderer(svg.encode())
    for size in (16, 18, 20, 24, 32, 40, 48):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


@lru_cache(maxsize=8)
def raven_mark(height: int = 22) -> QPixmap:
    """Preserve the transparent brand artwork and its copper gradient at 2x."""
    icon = QIcon(str(ASSETS_DIR / "raven-cutout.ico"))
    pixmap = icon.pixmap(QSize(256, 256), 1.0)
    if pixmap.isNull():
        return pixmap
    scale = 2
    scaled = pixmap.scaledToHeight(height * scale, Qt.TransformationMode.SmoothTransformation)
    scaled.setDevicePixelRatio(scale)
    return scaled


@lru_cache(maxsize=8)
def wordmark(color: str, height: int = 17) -> QPixmap:
    """The RAVEN logotype from ``assets``, tinted to ``color``.

    The PNG keeps the drawn outline in its alpha channel, so recolouring it
    lets the wordmark follow all three palettes instead of staying cream.
    """
    source = QImage(str(ASSETS_DIR / "raven-logo.png"))
    if source.isNull():
        return QPixmap()
    scale = 2
    image = source.scaledToHeight(height * scale, Qt.TransformationMode.SmoothTransformation)
    pixmap = QPixmap(image.size())
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.drawImage(0, 0, image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap
