import ctypes
import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from ctypes import wintypes
from dataclasses import replace
from datetime import datetime
from unittest.mock import Mock, patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QGraphicsEllipseItem, QLabel, QLineEdit, QPushButton
from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPoint, QPointF, QRect, QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QImage, QKeySequence, QMouseEvent, QPixmap
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtTest import QTest

from raven.basemap import basemap_cache_path, resolve_basemap
from raven.cache_panel import CachePanel
from raven.calibration import CalibrationError, load_calibration, parse_calibration
from raven.dialogs import MessageDialog
from raven.foreground import ForegroundGuard, current_process_name
from raven.hotkey import (
    OVERLAY_HOTKEY_LABEL, TARKOV_SHORTCUTS, HotkeyReceiver,
    KeyboardHookEvent, hooked_key, shortcut_codes,
)
from raven.images import ImageCache, image_info_url, image_stem, image_url, png_bytes
from raven.library import (
    CATEGORY_TREE,
    DEFAULT_MARKER_COLOR,
    MARKER_COLORS,
    MARKER_SHAPES,
    MarkerCategory,
    Preferences,
    custom_layer_key,
    load_cards,
)
from raven.radar_model import RadarModel, RadarState, WARNING_TEXT
from raven.radar_overlay import (
    BADGE_TEXTS,
    LOCKED_FLAGS,
    MISSING_BASEMAP_TEXT,
    RadarOverlay,
    default_radar_geometry,
    format_minutes,
    resolve_remembered_geometry,
)
from raven.screenshot_name import InvalidName, NoPosition, ParsedScreenshot, parse_screenshot_name
from raven.watcher import ScreenshotFile, ScreenshotWatcher, default_screenshot_directory
from raven.map_page import MAP_BOUNDS, CategoryDialog, MapPage, shape_path
from raven.map_overlay import MapOverlay, default_overlay_geometry
from raven.titlebar import SegmentedTabBar
from raven.wiki import WikiCache, extract, introduction, validate
from raven.wiki_map import (
    WIKI_BOUNDS,
    WikiMapCache,
    background_info,
    is_png,
    load_local_points,
    map_identity,
    parse_markers,
)
from raven.windows import ReferenceWindow, STYLE
from raven.theme import PALETTES, glyph, stylesheet
from raven.tarkov_shell import NAV_ITEMS
from raven.tarkov_map_view import INTERCHANGE_MAPS, MARKER_STORE_VERSION, MapMarker, TarkovMapView, interchange_map_dir
from raven.translation_editor import ImportConfirmation, TranslationDialog, TranslationPanel, read_translation_backup


def make_png(width=2, height=2):
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(0xFF000000)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    data = bytes(buffer.data())
    buffer.close()
    return data


def json_reply(payload):
    reply = Mock()
    reply.error.return_value = QNetworkReply.NetworkError.NoError
    reply.readAll.return_value = json.dumps(payload).encode()
    return reply


def click_message_button(text, prompts=None):
    def respond(dialog):
        if prompts is not None:
            prompts.append(dialog.message.text())
        next(button for button in dialog.buttons() if button.text() == text).click()

    return patch.object(MessageDialog, "exec", respond)


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.cards = load_cards()
        self.cache = WikiCache(self.folder, self.cards)

    def test_catalog(self):
        self.assertEqual(len({c.id for c in self.cards}), len(self.cards))
        self.assertEqual(len({c.wiki_key for c in self.cards}), len(self.cards))
        self.assertEqual(len(self.cache.groups), 18)
        self.assertEqual(sum("武器" in card.filter_sections for card in self.cards), 152)
        self.assertEqual(len(self.cache.groups["弹药"]), 43)
        self.assertEqual(len(self.cache.groups["工具"]), 24)
        self.assertEqual(len(self.cache.groups["消耗品"]), 40)
        tools = self.cache.groups["工具"]
        self.assertTrue(all(card.wiki_image.startswith("File:Tool ") and card.wiki_image.endswith(".png")
                            for card in tools))
        self.assertEqual(len({card.wiki_image for card in tools}), 24)
        consumables = self.cache.groups["消耗品"]
        illustrated = [card for card in consumables if card.wiki_image]
        self.assertEqual(len(illustrated), 39)
        self.assertTrue(all(card.wiki_image.startswith("File:Consumable ")
                            and card.wiki_image.endswith(".png") for card in illustrated))
        self.assertEqual(len({card.wiki_image for card in illustrated}), 39)
        legacy = next(card for card in consumables if card.id == "consumable-wormseed-shot")
        self.assertEqual(legacy.wiki_image, "")
        self.assertEqual(sum("消耗品" in card.filter_sections for card in self.cards), 40)
        self.assertFalse(any("消耗品" in card.filter_sections for card in self.cards
                             if card.section == "塔罗牌"))
        self.assertEqual([len(self.cache.groups[key]) for key in ("猎人特质", "活动特质", "历史特质")],
                         [65, 12, 10])
        self.assertTrue({"doctor", "necromancer", "silent-killer", "serpent", "greyhound",
                         "packmule", "resilience", "lightfoot"} <=
                        {card.id for card in self.cache.groups["猎人特质"]})
        tarot = self.cache.groups["塔罗牌"]
        self.assertEqual(len(tarot), 16)
        self.assertEqual(len({card.wiki_image for card in tarot if card.wiki_image.startswith("File:")}), 16)
        traits = [card for section in ("猎人特质", "活动特质", "历史特质")
                  for card in self.cache.groups[section]]
        self.assertEqual(len(traits), 87)
        self.assertTrue(all(card.wiki_image.startswith("File:") for card in traits))
        self.assertTrue(all(card.wiki_image.endswith(" Small.png") for card in traits))
        # Blazeborne and Fire Eater intentionally share the same wiki icon.
        self.assertEqual(len({card.wiki_image for card in traits}), 86)
        self.assertEqual(
            sum(card.wiki_image == "File:Trait Fire Eater Small.png" for card in traits), 2
        )
        for query in ("月亮", "The Moon", "地图集", "The Temperance"):
            with self.subTest(query=query):
                self.assertEqual(sum(card.matches(query) for card in tarot), 1)
        self.assertTrue(self.cards[0].matches("ＢＯＳＳ 屠戶"))
        self.assertEqual([card.id for card in self.cards if card.matches("腐鳄")], ["rotjaw"])

    def test_weapon_image_metadata(self):
        weapons = [card for card in self.cards if card.wiki_page.startswith("Weapons/")]
        illustrated = [card for card in weapons if card.wiki_image]
        self.assertEqual(len(illustrated), 150)
        self.assertEqual(len({card.wiki_image for card in illustrated}), 150)
        self.assertTrue(all(card.wiki_image.startswith("File:Weapon ")
                            and card.wiki_image.endswith(".png")
                            for card in illustrated))
        self.assertEqual({card.id for card in weapons if not card.wiki_image},
                         {"weapon-lancaster", "weapon-lancaster-cleaver"})
        self.assertEqual(ReferenceWindow.image_group(illustrated[0]), "weapons")
        self.assertEqual(ReferenceWindow.group_text("weapons"), ("武器", "图像"))

    def test_weapon_classification_and_metadata(self):
        weapons = [card for card in self.cards if card.wiki_page.startswith("Weapons/")]
        self.assertEqual(len(weapons), 152)
        expected = {
            "紧凑弹药": 34, "中型弹": 37, "长型弹药": 18, "特殊长型弹药": 21,
            "霰弹枪": 22, "特殊弹药": 14, "近战武器": 6,
        }
        self.assertEqual({ammo: sum(card.ammo_type == ammo for card in weapons)
                          for ammo in expected}, expected)
        self.assertTrue(all(card.section and card.weapon_type_en for card in weapons))
        self.assertTrue(all(card.ammo_type and card.ammo_type_en for card in weapons))
        self.assertTrue(all(1 <= card.slot_size <= 5 for card in weapons))
        self.assertTrue(all(card.weapon_stats for card in weapons))
        self.assertEqual(sum(bool(card.weapon_stats.get("damage_by_distance")) for card in weapons), 141)
        by_id = {card.id: card for card in weapons}
        nitro = by_id["weapon-nitro-express"]
        self.assertEqual((nitro.ammo_type, nitro.section, nitro.slot_size, nitro.price),
                         ("特殊弹药", "步枪", 5, 715))
        lemat = by_id["weapon-lemat"]
        self.assertEqual((lemat.ammo_type, lemat.section, lemat.slot_size, lemat.price),
                         ("紧凑弹药", "组合武器", 1, 83))
        self.assertIsNone(by_id["weapon-wildland"].price)
        self.assertTrue(nitro.matches("步枪"))
        self.assertTrue(nitro.matches("Rifle"))
        self.assertTrue(nitro.matches("特殊弹药"))
        self.assertTrue(nitro.matches("Special ammo"))
        carbine = by_id["weapon-1865-carbine"]
        self.assertEqual(
            carbine.weapon_stats["damage_by_distance"]["rows"][0],
            {"ammo": "Standard", "values": [145, 145, 145, 124, 98, 85]},
        )
        self.assertEqual(
            ReferenceWindow.weapon_stat_rows(carbine)["Drop range"], "115 m"
        )
        self.assertEqual(
            ReferenceWindow.stat_lines(carbine)[6:],
            ["伤害衰减（躯干，0 / 10 / 25 / 50 / 75 / 100 米）",
             "标准：145 / 145 / 145 / 124 / 98 / 85",
             "全金属被甲弹：145 / 145 / 145 / 135 / 108 / 89",
             "亚音速弹：145 / 145 / 145 / 124 / 98 / 85"],
        )
        self.assertEqual(
            ReferenceWindow.stat_lines(nitro)[:6],
            ["弹药　特殊弹药　　栏位　5 格　　价格　$715",
             "伤害　364　　射速　21 发/分　　循环　0.7 秒",
             "装填　4.8 秒　　初速　550 米/秒　　下坠　45 米",
             "后坐力　40°　　腰射扩散　62.5　　瞄准晃动　77",
             "弹容　2　　备弹　6",
             "近战　轻击 27 · 重击 54（重击体力 25）"],
        )
        self.assertEqual(
            ReferenceWindow.stat_lines(nitro, True)[:6],
            ["Ammo　Special ammo　　Slots　5　　Price　$715",
             "Damage　364　　Rate of fire　21 rpm　　Cycle time　0.7 s",
             "Reload　4.8 s　　Velocity　550 m/s　　Drop range　45 m",
             "Recoil　40°　　Spread　62.5　　Sway　77",
             "Loaded　2　　Reserve　6",
             "Melee　Light 27 · Heavy 54 (Heavy stamina 25)"],
        )
        bat = by_id["weapon-baseball-bat"]
        self.assertEqual(
            ReferenceWindow.stat_lines(bat),
            ["栏位　1 格　　价格　$40",
             "近战　轻击 90 · 重击 200（轻击体力 7 · 重击体力 10）"],
        )

    def test_library_sort_inline_favorite_and_index_toggle(self):
        prefs = Preferences(self.folder / "library-actions.json")
        window = ReferenceWindow(self.cards, prefs, hunt_only=True)
        self.addCleanup(window.close)
        window.resize(660, 480)
        window.show()
        window.section.set_category("全部武器")
        self.app.processEvents()
        original = window.active_card
        for key in ("price", "Damage", "Velocity", "name", "english_name", "default"):
            window.sort_choices[key].trigger()
            self.assertEqual(window.active_card, original)
            if key == "price":
                prices = [card.price for card in window.matches if card.price is not None]
                self.assertEqual(prices, sorted(prices))
            elif key in ("Damage", "Velocity"):
                values = [window.weapon_stat_rows(card).get(key) for card in window.matches]
                numbers = [float(value.split()[0]) for value in values if value]
                self.assertEqual(numbers, sorted(numbers, reverse=True))
            elif key == "english_name":
                names = [card.english_name.casefold() for card in window.matches]
                self.assertEqual(names, sorted(names))
        window.entries.scrollToTop()
        other = window.matches[1]
        rect = window.entries.visualItemRect(window.entries.item(1))
        QTest.mouseClick(window.entries.viewport(), Qt.LeftButton, pos=QPoint(rect.right() - 14, rect.center().y()))
        self.assertIn(other.id, prefs.favorites)
        self.assertEqual(window.active_card, original)
        before = window.reader.width()
        window.index_toggle.click()
        self.app.processEvents()
        self.assertTrue(window.index_panel.isHidden())
        self.assertGreater(window.reader.width(), before)
        window.focus_search()
        self.assertTrue(window.index_panel.isVisible())
        window.section.set_category("弹药")
        window.search.setText("全金属被甲弹")
        self.assertIn("1865 卡宾枪", window.reader.toPlainText())
        self.assertFalse(window.sort_choices["Damage"].isVisible())

    def cards_with_sample_weapon_stats(self):
        # Synthetic weapon data keeps renderer coverage independent of the release data.
        samples = {
            "weapon-1865-carbine": {
                "columns": ["Standard", "FMJ"],
                "groups": [{"name": "Firing", "rows": [
                    {"label": "Damage", "values": ["100", "100"]},
                    {"label": "Rate of fire", "values": ["10 rpm", "12 rpm"]},
                    {"label": "Velocity", "values": ["200 m/s", "210 m/s"]},
                    {"label": "Drop range", "values": ["70 m", "75 m"]},
                    {"label": "Loaded", "values": ["3", "3"]},
                    {"label": "Reserve", "values": ["10", "10"]},
                    {"label": "Cycle time", "values": ["2 s", "2 s"]},
                    {"label": "Reload", "values": ["4 s", "4 s"]},
                    {"label": "Recoil", "values": ["10°", "10°"]},
                    {"label": "Spread", "values": ["30", "30"]},
                    {"label": "Sway", "values": ["50", "50"]},
                    {"label": "Light melee", "values": ["20", "20"]},
                    {"label": "Heavy melee", "values": ["40", "40"]},
                ]}],
                "damage_by_distance": {
                    "distances": [0, 10, 25, 50, 75, 100],
                    "rows": [
                        {"ammo": "Standard", "values": [100, 90, 80, 70, 60, 50]},
                        {"ammo": "FMJ", "values": [100, 95, 90, 85, 80, 75]},
                    ],
                },
            },
            "weapon-baseball-bat": {
                "columns": ["Standard"],
                "groups": [{"name": "Melee", "rows": [
                    {"label": "Light melee", "values": ["20"]},
                    {"label": "Heavy melee stamina", "values": ["30"]},
                ]}],
            },
        }
        return [replace(card, weapon_stats=samples[card.id]) if card.id in samples else card
                for card in self.cards]

    def test_weapon_chart_uses_offline_samples_and_scrolls_with_table(self):
        prefs = Preferences(self.folder / "library-chart.json")
        window = ReferenceWindow(self.cards_with_sample_weapon_stats(), prefs, hunt_only=True)
        self.addCleanup(window.close)
        window.show()
        window.search.setText("1865 卡宾枪")
        chart = window.reader.chart
        for theme, size in (("copper", (1120, 740)), ("atlas", (660, 480)), ("signal", (900, 620))):
            prefs.set_option("theme", theme)
            window.setStyleSheet(stylesheet(theme))
            window.resize(*size)
            self.app.processEvents()
            window.jump_buttons[2][1].trigger()
            self.app.processEvents()
            self.assertTrue(chart.isVisible())
            self.assertEqual(chart.distances, [0, 10, 25, 50, 75, 100])
            chart.ammo.setCurrentIndex(1)
            self.assertEqual(chart.ammo.currentText(), "全金属被甲弹")
            self.assertEqual(chart.ammo.currentData()[3], 85)
            point = QPointF(chart.sample_x(3), chart.plot().center().y())
            self.app.sendEvent(chart, QMouseEvent(
                QEvent.Type.MouseMove, point, chart.mapToGlobal(point),
                Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertEqual(chart.sample, 3)
            self.assertFalse(chart.grab().isNull())
            self.assertEqual(window.reader.horizontalScrollBar().maximum(), 0)
            window.jump_to("overview")
            self.assertTrue(chart.isHidden())
        window.search.setText("棒球棒")
        self.assertIsNone(window.reader.chart_cursor)
        self.assertFalse(window.jump_buttons[2][1].isVisible())
        self.assertIn("重击体力", window.reader.toPlainText())

    def test_weapon_stats_render_as_tables(self):
        prefs = Preferences(self.folder / "weapon-table-preferences.json")
        window = ReferenceWindow(self.cards_with_sample_weapon_stats(), prefs, cache=self.cache)
        window.show()
        window.section.set_category("中型弹")
        window.search.setText("1865 卡宾枪")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "weapon-1865-carbine")
        text = window.reader.toPlainText()
        self.assertIn("基础参数", text)
        self.assertIn("伤害", text)
        self.assertIn("100", text)
        self.assertIn("伤害衰减（躯干，距离：米）", text)
        self.assertIn("全金属被甲弹", text)
        self.assertIn("85", text)
        html = window.weapon_stats_html(window.active_card)
        self.assertGreaterEqual(html.count("<table"), 2)
        self.assertIn("bgcolor=", html)
        self.assertIn(">标准<", html)

        window.english.click()
        self.app.processEvents()
        text = window.reader.toPlainText()
        self.assertIn("Weapon stats", text)
        self.assertIn("Damage falloff (chest, distance in m)", text)
        self.assertIn("FMJ", text)
        html_en = window.weapon_stats_html(window.active_card, True)
        self.assertIn("Weapon stats", html_en)
        self.assertIn("Damage falloff", html_en)

        window.search.setText("Baseball Bat")
        window.section.set_category("近战武器")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "weapon-baseball-bat")
        melee_html = window.weapon_stats_html(window.active_card, True)
        self.assertEqual(melee_html.count("<table"), 1)
        self.assertIn("Light melee", melee_html)
        self.assertIn("Heavy melee stamina", melee_html)

    def test_target_stats_and_variants(self):
        targets = [card for card in self.cards
                   if card.section in ("首领", "野外目标", "怪物")]
        self.assertEqual(len(targets), 20)
        self.assertTrue(all(card.health > 0 for card in targets))
        self.assertTrue(all(card.xp or card.banish_xp for card in targets))
        self.assertFalse(any(card.section in ("首领", "野外目标") and not card.banish_xp
                             for card in targets))
        illustrated = [card for card in targets if card.wiki_image]
        self.assertEqual(len(illustrated), 20)
        self.assertEqual(len({card.wiki_image for card in illustrated}), 20)
        self.assertNotIn("leech", {card.id for card in targets})

        butcher = next(card for card in targets if card.id == "butcher")
        self.assertEqual((butcher.health, butcher.banish_xp), (2000, 350))
        self.assertEqual(butcher.multipliers,
                         {"head": 0, "chest": 0.75, "arms": 0.5, "legs": 0.5})

        variants = {card.id: card for card in targets
                    if card.id in ("weaver", "bileweaver", "bloodweaver")}
        self.assertEqual(set(variants), {"weaver", "bileweaver", "bloodweaver"})
        self.assertEqual(variants["bileweaver"].wiki_key, "Monsters/Weaver#Bileweaver")
        self.assertEqual(variants["bloodweaver"].wiki_key, "Monsters/Weaver#Bloodweaver")
        self.assertEqual(set(card.wiki_image for card in variants.values()), {
            "File:Wallpaper Web of the Empress Bileweaver Swarm.jpg",
            "File:Lore Bileweavers Mastery.jpg",
            "File:Wallpaper Flame Rifle Bileweavers.jpg",
        })
        for card in variants.values():
            self.assertEqual(card.multipliers, {})
            self.assertEqual((card.health, card.xp), (30, 10))

    def test_library_categories(self):
        self.assertEqual([label for label, _ in CATEGORY_TREE],
                         ["武器", "弹药", "装备", "目标", "特质", "基础机制"])
        offered = {label for label, children in CATEGORY_TREE if not children}
        offered.update(section for _, children in CATEGORY_TREE
                       for _, sections in children for section in sections)
        used = {section for card in self.cards for section in card.filter_sections}
        self.assertEqual(offered, used)

        window = ReferenceWindow(self.cards, Preferences(self.folder / "category-preferences.json"))
        self.addCleanup(window.close)
        self.assertEqual(window.section.text(), "全部分类")
        self.assertIsNone(window.section.selected_sections)
        self.assertEqual(len(window.matches), len(self.cards))

        counts = {
            "全部武器": 152, "紧凑弹药": 34, "中型弹": 37, "长型弹药": 18,
            "特殊长型弹药": 21, "霰弹枪": 22, "特殊弹药": 14, "近战武器": 6,
            "弹药": 43,
            "全部装备": 80, "工具": 24, "消耗品": 40, "塔罗牌": 16,
            "全部目标": 20, "首领": 5, "野外目标": 2, "怪物": 13,
            "全部特质": 87, "猎人特质": 65, "活动特质": 12, "历史特质": 10,
            "基础机制": 7,
        }
        for label, expected in counts.items():
            with self.subTest(label=label):
                window.section.set_category(label)
                self.assertEqual(window.section.text(), label)
                self.assertEqual([card.id for card in window.matches],
                                 [card.id for card in self.cards
                                  if any(section in card.filter_sections
                                         for section in window.section.selected_sections)])
                self.assertEqual(len(window.matches), expected)

        window.section.set_category("基础机制")
        self.assertEqual(window.section.text(), "全部分类")
        self.assertIsNone(window.section.selected_sections)
        self.assertEqual(len(window.matches), len(self.cards))
        with self.assertRaises(ValueError):
            window.section.set_category("全部资料")

    def test_sidebar_navigation_and_detail_selection(self):
        window = ReferenceWindow(self.cards, Preferences(self.folder / "sidebar.json"))
        self.addCleanup(window.close)
        window.resize(1120, 780)
        window.show()
        nav = window.section
        nav.set_category("中型弹")
        self.app.processEvents()
        original = window.active_card
        bounds = window.card.geometry()
        QTest.mouseClick(nav.toggle, Qt.MouseButton.LeftButton)
        QTest.qWait(300)
        tree = nav.tree
        self.assertTrue(tree.isVisible())
        self.assertFalse(window.entries.isVisible())
        self.assertEqual(tree.expanded, "武器")
        self.assertTrue(tree.buttons["中型弹"].hasFocus())
        QTest.mouseClick(tree.buttons["装备"], Qt.MouseButton.LeftButton)
        QTest.qWait(300)
        self.assertEqual(tree.groups["武器"].height(), 0)
        self.assertEqual(tree.expanded, "装备")
        self.assertEqual(window.active_card, original)
        self.assertEqual(window.card.geometry(), bounds)
        QTest.mouseClick(tree.buttons["工具"], Qt.MouseButton.LeftButton)
        QTest.qWait(280)
        self.assertEqual(nav.selected_label, "工具")
        self.assertEqual(len(window.matches), 24)
        self.assertEqual(window.active_card.section, "工具")
        self.assertTrue(window.entries.hasFocus())
        self.assertTrue(tree.isHidden())
        self.assertEqual(nav.listing.size(), nav.stage.size())

    def test_sidebar_reversal_keyboard_and_empty_results(self):
        window = ReferenceWindow(self.cards, Preferences(self.folder / "sidebar-keys.json"))
        self.addCleanup(window.close)
        window.resize(700, 500)
        window.show()
        nav = window.section
        nav.set_category("近战武器")
        self.app.processEvents()
        for _ in range(3):
            nav.toggle.click()
            QTest.qWait(45)
        QTest.qWait(300)
        tree = nav.tree
        self.assertTrue(nav.opened)
        self.assertEqual(nav.progress, 1.)
        self.assertGreater(tree.verticalScrollBar().maximum(), 0)
        self.assertTrue(tree.buttons["近战武器"].hasFocus())
        QTest.keyClick(tree.buttons["近战武器"], Qt.Key.Key_Left)
        self.assertTrue(tree.buttons["武器"].hasFocus())
        QTest.keyClick(tree.buttons["武器"], Qt.Key.Key_Right)
        QTest.keyClick(tree.buttons["全部武器"], Qt.Key.Key_Down)
        self.assertTrue(tree.buttons["紧凑弹药"].hasFocus())
        QTest.keyClick(tree.buttons["紧凑弹药"], Qt.Key.Key_Return)
        self.assertEqual(nav.selected_label, "紧凑弹药")
        nav.toggle.click()
        QTest.keyClick(tree.buttons["紧凑弹药"], Qt.Key.Key_Escape)
        self.assertFalse(nav.opened)
        self.assertEqual(nav.selected_label, "紧凑弹药")
        nav.toggle.click()
        window.focus_search()
        window.search.setText("no-such-entry-123")
        self.assertFalse(nav.opened)
        self.assertTrue(window.search.hasFocus())
        self.assertFalse(window.matches)
        self.assertTrue(nav.toggle.isVisible())
        window.clear_filters()
        self.assertEqual(window.matches, self.cards)

    def test_translation_backup_round_trip(self):
        source = Preferences(self.folder / "source.json")
        destination = Preferences(self.folder / "destination.json")
        backup = self.folder / "backup.json"
        first, second, third = self.cards[:3]
        source.save_translation(first, "迁移的简介", "保留的说明", 12345)
        source.save_translation(second, "备份中的第二条", "第二条说明", 200)
        source.save_translation(third, "新增译文", "", 300)
        destination.save_translation(first, "旧译文", "", 100)
        destination.save_translation(second, "本机编辑", "", 200)
        source_panel = TranslationPanel(self.cards, source)
        target_panel = TranslationPanel(self.cards, destination)
        source_panel.search.setText(first.english_name)
        target_panel.state.setCurrentText("已修改")
        self.assertEqual(target_panel.proxy.rowCount(), 2)
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(backup), "")):
            source_panel.export_button.click()
        self.assertEqual(read_translation_backup(backup), source.translations)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(backup), "")):
            def cancel_import(prompt):
                self.assertIn("新增 1 条，覆盖 0 / 2 条", prompt.summary.text())
                self.assertEqual(prompt.table.rowCount(), 2)
                self.assertEqual([prompt.table.item(0, col).text() for col in range(3)],
                                 [first.name, "100", "12345"])
                self.assertTrue(prompt.cancel.isDefault())
                self.assertFalse(prompt.confirm.autoDefault())
                self.assertFalse(prompt.selected_overwrites())
                self.assertIn("旧译文", prompt.local_text.toPlainText())
                self.assertIn("保留的说明", prompt.backup_text.toPlainText())
                prompt.table.setCurrentCell(1, 0)
                self.assertIn("本机编辑", prompt.local_text.toPlainText())
                self.assertIn("第二条说明", prompt.backup_text.toPlainText())
                prompt.cancel.click()
                return prompt.result()

            def confirm_import(prompt):
                prompt.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
                self.assertIn("覆盖 1 / 2 条", prompt.summary.text())
                prompt.confirm.click()
                return prompt.result()

            with patch.object(ImportConfirmation, "exec", cancel_import):
                target_panel.import_backup()
            self.assertEqual(destination.translated_card(first).summary, "旧译文")
            with patch.object(ImportConfirmation, "exec", confirm_import):
                target_panel.import_backup()
            self.assertEqual(target_panel.proxy.rowCount(), 3)
            self.assertEqual(destination.translated_card(first), source.translated_card(first))
            self.assertEqual(destination.translated_card(second).summary, "本机编辑")
            self.assertEqual(destination.translated_card(third), source.translated_card(third))
            self.assertEqual(Preferences(destination.path).translations, destination.translations)
            backup.write_text("{}", encoding="utf-8")
            with patch.object(target_panel, "show_backup_message") as error:
                target_panel.import_backup()
            self.assertEqual(error.call_args.args[0], "导入失败")
            self.assertEqual(destination.translated_card(first).wiki_revision, 12345)

    def test_translation_table_sort_filter_and_edit(self):
        prefs = Preferences(self.folder / "table.json")
        panel = TranslationPanel(self.cards, prefs)
        self.addCleanup(panel.close)
        panel.resize(760, 560)
        panel.show()
        self.app.processEvents()
        table = panel.entries
        proxy = panel.proxy
        panel.category.setCurrentText("步枪")
        self.assertGreater(proxy.rowCount(), 0)
        self.assertTrue(all(proxy.index(i, 2).data() == "步枪" for i in range(proxy.rowCount())))
        panel.category.setCurrentText("首领")
        panel.state.setCurrentText("默认资料")
        self.assertEqual(proxy.rowCount(), 5)
        header = table.horizontalHeader()
        for column in range(4):
            point = QPoint(header.sectionViewportPosition(column) + 15, 12)
            QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=point)
            self.assertEqual(proxy.sortColumn(), column)
            order = proxy.sortOrder()
            QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=point)
            self.assertNotEqual(proxy.sortOrder(), order)
        table.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        names = [proxy.index(i, 1).data() for i in range(5)]
        self.assertEqual(names, sorted(names, reverse=True))
        target = next(card for card in self.cards if card.english_name == names[1])
        pos = table.visualRect(proxy.index(1, 1)).center()
        with patch("raven.translation_editor.TranslationDialog") as dialog:
            QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=pos)
            QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=pos)
            dialog.assert_called_once_with(target, prefs, panel)
            dialog.reset_mock()
            QTest.keyClick(table, Qt.Key_Return)
            dialog.assert_called_once_with(target, prefs, panel)
        self.assertTrue(prefs.save_translation(target, "自定义译文", "", 1))
        self.assertEqual(proxy.rowCount(), 4)
        panel.state.setCurrentText("已修改")
        self.assertEqual(proxy.rowCount(), 1)
        self.assertEqual(proxy.card_at(table.currentIndex()), target)
        panel.search.setText("无匹配条目")
        self.assertFalse(panel.edit.isEnabled())
        self.assertTrue(panel.export_button.isEnabled())
        panel.search.clear()
        self.assertTrue(panel.edit.isEnabled())
        self.assertEqual(proxy.index(0, 3).data(), "已修改")

    def test_translation_editor_updates_reader_and_reloads(self):
        prefs = Preferences(self.folder / "preferences.json")
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        panel = main.settings.translations
        panel.search.setText("Butcher")
        self.assertEqual(panel.proxy.rowCount(), 1)
        card = panel.proxy.card_at(panel.entries.currentIndex())
        dialog = TranslationDialog(card, prefs)
        dialog.summary.setPlainText("手动翻译测试")
        dialog.notes.setPlainText("补充说明测试")
        dialog.revision.setText("0")
        dialog.save()
        self.assertIn("正整数", dialog.feedback.text())
        self.assertFalse(prefs.path.exists())
        dialog.revision.setText("12345")
        dialog.save()
        self.assertIn("手动翻译测试", main.reader.toPlainText())
        self.assertIn("补充说明测试", main.reader.toPlainText())
        self.assertIn("Targets/Butcher?oldid=12345", main.sources.text())
        self.assertEqual(Preferences(prefs.path).translated_card(card).wiki_revision, 12345)
        self.assertNotEqual(load_cards()[0].summary, "手动翻译测试")
        self.cache.changed.emit()
        self.assertIn("手动翻译测试", main.reader.toPlainText())
        main.close()

    def test_single_key_listening(self):
        """裸键走键盘钩子：滤掉注入和长按重复，输入框聚焦时不切图层。"""
        if sys.platform != "win32":
            self.skipTest("单键监听依赖 Win32 键盘钩子")
        pressed = []
        receiver = HotkeyReceiver(lambda: pressed.append(1))
        self.addCleanup(receiver.deleteLater)
        receiver.user32 = ctypes.WinDLL("user32", use_last_error=True)
        call_next = receiver.user32.CallNextHookEx
        call_next.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        call_next.restype = ctypes.c_ssize_t
        receiver.hook_key = ord("M")

        def tap(flags=0, message=receiver.WM_KEYDOWN):
            event = KeyboardHookEvent(ord("M"), 0, flags, 0, 0)
            receiver._on_key(0, message, ctypes.addressof(event))

        def pump():
            QTest.qWait(60)

        tap(flags=receiver.KEY_INJECTED)
        pump()
        self.assertEqual(pressed, [], "注入事件不应触发")
        tap()
        tap()
        pump()
        self.assertEqual(pressed, [1], "长按的重复消息只触发一次")
        tap(message=receiver.WM_KEYUP)
        tap()
        pump()
        self.assertEqual(pressed, [1, 1])

        edit = QLineEdit()
        edit.show()
        edit.setFocus()
        self.addCleanup(edit.deleteLater)
        pump()
        self.assertTrue(receiver.typing(), "输入框应拿到焦点")
        receiver.pressed.clear()
        tap()
        pump()
        self.assertEqual(pressed, [1, 1], "输入框聚焦时不应触发")
        edit.close()

    def test_shortcuts(self):
        self.assertEqual(shortcut_codes("Ctrl+Alt+F9"), (3, 0x78))
        self.assertEqual(shortcut_codes("Ctrl+Shift+K"), (6, ord("K")))
        self.assertEqual(shortcut_codes("F8"), (0, 0x77))
        self.assertEqual(shortcut_codes("M"), (0, ord("M")))
        self.assertEqual(shortcut_codes("7"), (0, ord("7")))
        self.assertEqual(shortcut_codes("Tab"), (0, 0x09))
        self.assertEqual(shortcut_codes("Mouse X1"), (8, 1))
        self.assertEqual(shortcut_codes("Mouse X2"), (8, 2))
        self.assertEqual(shortcut_codes("Ctrl+Alt+Shift+F10"), (7, 0x79))
        self.assertTrue(hooked_key(*shortcut_codes("M")))
        self.assertTrue(hooked_key(*shortcut_codes("Tab")))
        self.assertFalse(hooked_key(*shortcut_codes("F8")))
        self.assertFalse(hooked_key(*shortcut_codes("Ctrl+M")))
        for label in ("", "Shift+R", "F12", "Ctrl+K, Ctrl+S", "Meta+J", "Ctrl+Tab"):
            with self.assertRaises(ValueError, msg=label):
                shortcut_codes(label)

    def test_settings(self):
        path = self.folder / "preferences.json"
        path.write_text(json.dumps({
            "favorites": ["butcher"],
            "windows": {"floating": "old", "main": "saved"},
            "options": {"hotkey": "Ctrl+Alt+F9", "topmost": True, "show_on_start": True},
        }))
        prefs = Preferences(path)
        obsolete = {"hotkey", "topmost", "show_on_start"}
        self.assertTrue(obsolete.isdisjoint(prefs.options))
        self.assertEqual(prefs.windows, {"main": "saved"})
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        page = main.settings
        settings_index = main.tabs.indexOf(page)
        self.assertEqual(settings_index, 2)
        self.assertTrue(main.tabs.isTabVisible(settings_index))
        self.assertEqual(main.header.tabs.tabText(settings_index), "设置")
        main.tabs.setCurrentWidget(main.map_page)
        main.header.tabs.setCurrentIndex(settings_index)
        self.assertIs(main.tabs.currentWidget(), page)
        main.header.tabs.setCurrentIndex(0)
        self.assertEqual(main.tabs.currentIndex(), 0)
        self.assertFalse(any(button.text() == "应用" for button in page.findChildren(QPushButton)))
        self.assertLessEqual(page.shortcut_editors["quick_mark_hotkey"].maximumWidth(), 430)
        page.boxes["auto_cache"].click()
        overlay_requested = []
        page.overlay_shortcut_requested.connect(overlay_requested.append)
        overlay_editor = page.shortcut_editors["overlay_hotkey"]
        self.assertEqual(overlay_editor.keySequence().toString(), "Tab")
        hint = page.shortcut_notes["overlay_hotkey"]
        self.assertEqual(hint.text(), "建议与游戏内地图快捷键一致")
        self.assertEqual(hint.objectName(), "subtitle")
        overlay_editor.setKeySequence(QKeySequence(prefs.options["overlay_edit_hotkey"]))
        page.apply("overlay_hotkey")
        self.assertIn("重复", page.shortcut_feedback["overlay_hotkey"].text())
        self.assertEqual(overlay_requested, [])
        overlay_editor.setKeySequence(QKeySequence("Ctrl+Shift+L"))
        page.apply("overlay_hotkey")
        self.assertEqual(overlay_requested, ["Ctrl+Shift+L"])
        page.reset("overlay_hotkey")
        self.assertEqual(overlay_requested[-1], "Tab")
        overlay_editor.setKeySequence(QKeySequence("Ctrl+Alt+F9"))
        page.apply("overlay_hotkey")
        self.assertEqual(overlay_requested[-1], "Ctrl+Alt+F9")
        overlay_editor.setFocus()
        focused = overlay_editor.hasFocus()
        QTest.keyClick(overlay_editor, Qt.Key.Key_Tab)
        self.assertEqual(overlay_editor.hasFocus(), focused)
        page.apply("overlay_hotkey")
        self.assertEqual(overlay_requested[-1], "Tab")
        page.reset("overlay_hotkey")
        edit_requested = []
        page.overlay_edit_shortcut_requested.connect(edit_requested.append)
        edit_editor = page.shortcut_editors["overlay_edit_hotkey"]
        self.assertEqual(edit_editor.keySequence().toString(), "Ctrl+Shift+F10")
        edit_editor.setKeySequence(QKeySequence("J"))
        page.apply("overlay_edit_hotkey")
        self.assertIn("重复", page.shortcut_feedback["overlay_edit_hotkey"].text())
        self.assertEqual(edit_requested, [])
        edit_editor.setKeySequence(QKeySequence("Ctrl+Shift+M"))
        page.apply("overlay_edit_hotkey")
        self.assertEqual(edit_requested, ["Ctrl+Shift+M"])
        page.reset("overlay_edit_hotkey")
        self.assertEqual(edit_requested[-1], "Ctrl+Shift+F10")
        map_requested = []
        page.map_shortcut_requested.connect(lambda key, label: map_requested.append((key, label)))
        mark_editor = page.shortcut_editors["quick_mark_hotkey"]
        self.assertEqual(mark_editor.shortcut_label(), "Mouse X2")
        mark_editor.setKeySequence(QKeySequence("J"))
        page.apply("quick_mark_hotkey")
        self.assertIn("重复", page.shortcut_feedback["quick_mark_hotkey"].text())
        self.assertEqual(map_requested, [])
        self.assertEqual(mark_editor.shortcut_label(), "Mouse X2")
        mark_editor.setKeySequence(QKeySequence("Ctrl+Shift+L"))
        page.apply("quick_mark_hotkey")
        self.assertEqual(map_requested, [("quick_mark_hotkey", "Ctrl+Shift+L")])
        mark_editor.set_shortcut_label("Mouse X1")
        self.assertEqual(mark_editor.shortcut_label(), "Mouse X1")
        self.assertEqual(mark_editor.findChild(QLineEdit).text(), "Mouse X1")
        page.apply("quick_mark_hotkey")
        self.assertIn("重复", page.shortcut_feedback["quick_mark_hotkey"].text())
        self.assertEqual(mark_editor.shortcut_label(), "Mouse X2")
        self.assertTrue(prefs.set_option("quick_mark_remove_hotkey", "Ctrl+Shift+R"))
        mark_editor.set_shortcut_label("Mouse X1")
        page.apply("quick_mark_hotkey")
        self.assertEqual(map_requested[-1], ("quick_mark_hotkey", "Mouse X1"))
        page.reset("quick_mark_hotkey")
        self.assertEqual(map_requested[-1], ("quick_mark_hotkey", "Mouse X2"))
        QTest.mouseClick(mark_editor.findChild(QLineEdit), Qt.MouseButton.XButton1)
        self.assertEqual(mark_editor.shortcut_label(), "Mouse X1")
        QTest.qWait(80)
        self.assertEqual(map_requested[-1], ("quick_mark_hotkey", "Mouse X1"))
        mark_editor.clearFocus()
        self.app.processEvents()
        self.assertEqual(mark_editor.findChild(QLineEdit).text(), "Mouse X1")
        self.assertTrue(prefs.set_option("overlay_hotkey", overlay_requested[0]))
        restored = Preferences(path)
        self.assertFalse(restored.options["auto_cache"])
        saved = json.loads(path.read_text(encoding="utf8"))
        self.assertTrue(obsolete.isdisjoint(saved["options"]))
        self.assertNotIn("floating", saved["windows"])
        self.assertEqual(restored.options["overlay_hotkey"], "Ctrl+Shift+L")
        self.assertEqual(restored.favorites, {"butcher"})
        main.close()

    def test_cache_directory_preference(self):
        prefs = Preferences(self.folder / "cache-prefs" / "preferences.json")
        self.assertEqual(prefs.default_cache_root, self.folder / "cache-prefs" / "wiki")
        self.assertEqual(prefs.cache_root, prefs.default_cache_root)
        self.assertEqual(prefs.options["cache_dir"], "")
        self.assertTrue(prefs.set_option("cache_dir", "relative/path"))
        self.assertEqual(prefs.cache_root, prefs.default_cache_root)
        target = self.folder / "external-cache"
        self.assertTrue(prefs.set_option("cache_dir", str(target)))
        self.assertEqual(prefs.cache_root, target)
        self.assertEqual(Preferences(prefs.path).cache_root, target)
        self.assertTrue(prefs.set_option("cache_dir", ""))
        self.assertEqual(Preferences(prefs.path).cache_root, prefs.default_cache_root)

    def test_settings_switches_cache_directory(self):
        prefs = Preferences(self.folder / "switch-prefs" / "preferences.json")
        images = ImageCache(self.folder / "switch-prefs" / "wiki" / "images")
        maps = WikiMapCache(self.folder / "switch-prefs" / "wiki" / "maps")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=images, maps=maps)
        page = window.settings
        self.assertEqual(page.cache_path.text(), str(prefs.default_cache_root))
        self.assertFalse(page.reset_cache_button.isEnabled())

        images.pending.add("sentinel")
        self.assertFalse(page.apply_cache_dir(self.folder / "blocked-cache"))
        self.assertIn("正在进行", page.folder_feedback.text())
        self.assertEqual(prefs.options["cache_dir"], "")
        images.pending.clear()

        target = self.folder / "custom-cache"
        self.assertTrue(page.apply_cache_dir(target))
        resolved = target.resolve()
        self.assertEqual(prefs.cache_root, resolved)
        self.assertEqual(self.cache.folder, resolved)
        self.assertEqual(images.folder, resolved / "images")
        self.assertEqual(maps.folder, resolved / "maps")
        self.assertEqual(page.cache_path.text(), str(resolved))
        self.assertTrue(page.reset_cache_button.isEnabled())
        self.assertIn("已切换", page.folder_feedback.text())
        self.assertEqual(Preferences(prefs.path).options["cache_dir"], str(resolved))

        self.assertTrue(page.apply_cache_dir(prefs.default_cache_root))
        self.assertEqual(prefs.options["cache_dir"], "")
        self.assertEqual(self.cache.folder, prefs.default_cache_root)
        self.assertFalse(page.reset_cache_button.isEnabled())
        window.close()

    def test_settings_migrates_and_deletes_downloaded_files(self):
        prefs = Preferences(self.folder / "preferences.json")
        source = prefs.cache_root
        wiki = WikiCache(source, self.cards)
        images = ImageCache(source / "images")
        maps = WikiMapCache(source / "maps")
        tarot = wiki.groups["塔罗牌"][0]
        weapon = next(card for card in wiki.groups["步枪"] if card.wiki_image)
        paths = {
            wiki.path("首领"): json.dumps({
                "updated": "2026-12-12T12:00",
                "items": {card.wiki_key: {"revision": 1, "text": "A cached wiki introduction."}
                          for card in wiki.groups["首领"]},
            }).encode("utf-8"),
            wiki.path("地图"): b"{}",
            images.path(tarot): make_png(),
            images.path(weapon): make_png(),
            images.path(wiki.groups["首领"][0]): b"cached target JPEG",
            images.folder / f"{tarot.id}.png": make_png(),
            maps.data_path(): json.dumps({
                "schema": 1, "revision": 1, "markers": {"Compounds": [[10, 20, {"label": "Farm"}]]},
            }).encode("utf-8"),
            maps.image_path(): make_png(),
        }
        for path, data in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        private = [Path("notes.json"), Path("images/personal.png"), Path("images/personal.jpg"),
                   Path("maps/personal.json")]
        for path in private:
            (source / path).write_bytes(b"personal")
        prefs.toggle_favorite(tarot.id)
        personal_category = prefs.add_category("Personal")
        prefs.add_marker(personal_category.id, "Personal", 0, 0)
        self.assertTrue(prefs.save_translation(tarot, "个人译文", "", 1))

        window = ReferenceWindow(self.cards, prefs, cache=wiki, images=images, maps=maps)
        self.addCleanup(window.close)
        page = window.settings
        target = self.folder / "离线副本"
        target.mkdir()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(target)):
            with click_message_button("取消"):
                page.choose_cache_dir()
            self.assertEqual(prefs.cache_root, source)
            self.assertEqual(list(target.iterdir()), [])
            with click_message_button("迁移并切换"):
                page.choose_cache_dir()
        self.assertEqual(Preferences(prefs.path).cache_root, target.resolve())
        self.assertIn("首领", wiki.saved)
        self.assertTrue(images.has(tarot))
        self.assertTrue(maps.loaded)
        for path, data in paths.items():
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual((target / path.relative_to(source)).read_bytes(), data)
        for path in private:
            self.assertFalse((target / path).exists())
            (target / path).write_bytes(b"personal")

        images.pending.add(tarot.id)
        page.delete_cache_button.click()
        self.assertIn("正在进行", page.folder_feedback.text())
        images.pending.clear()
        with click_message_button("取消"):
            page.delete_cache_button.click()
        self.assertTrue(maps.image_path().exists())
        preferences_before = prefs.path.read_bytes()
        with click_message_button("删除缓存"):
            page.delete_cache_button.click()
        self.assertEqual(prefs.path.read_bytes(), preferences_before)
        self.assertFalse(wiki.saved)
        self.assertFalse(images.has(tarot))
        self.assertFalse(maps.loaded)
        for path in paths:
            self.assertTrue(path.exists())
            self.assertFalse((target / path.relative_to(source)).exists())
        for path in private:
            self.assertEqual((target / path).read_bytes(), b"personal")

    def test_settings_migration_conflict_and_save_failure(self):
        prefs = Preferences(self.folder / "preferences.json")
        source = prefs.cache_root
        wiki = WikiCache(source, self.cards)
        source.mkdir()
        wiki.path("首领").write_bytes(b"source")
        wiki.path("怪物").write_bytes(b"extra")
        target = self.folder / "destination"
        target.mkdir()
        conflict = target / wiki.path("首领").name
        extra = target / wiki.path("怪物").name
        conflict.write_bytes(b"destination")
        window = ReferenceWindow(self.cards, prefs, cache=wiki)
        self.addCleanup(window.close)
        page = window.settings
        self.assertFalse(page.apply_cache_dir(target, migrate=True))
        self.assertIn("同名缓存", page.folder_feedback.text())
        self.assertEqual(conflict.read_bytes(), b"destination")
        self.assertFalse(extra.exists())

        conflict.write_bytes(b"source")
        with patch.object(prefs, "save", return_value=False):
            self.assertFalse(page.apply_cache_dir(target, migrate=True))
        self.assertEqual(prefs.cache_root, source)
        self.assertEqual(wiki.folder, source)
        self.assertEqual(conflict.read_bytes(), b"source")
        self.assertFalse(extra.exists())
        self.assertTrue(page.apply_cache_dir(target, migrate=True))
        self.assertEqual(extra.read_bytes(), b"extra")
        with click_message_button("仅切换"):
            page.reset_cache_button.click()
        self.assertEqual(Preferences(prefs.path).cache_root, source)

    def test_intro(self):
        raw = """{{Infobox Trait
|Type={{Trait_Type|Regular}}
}}
[[File:Test.png|right]]
Earn {{XP}} in {{Hunt}} with [[Hunters|friends]].
== Lore ==
Other text"""
        self.assertEqual(introduction(raw), "Earn XP in Hunt: Showdown 1896 with friends.")
        tarot = """[[Tarot Cards|← Tarot Cards]]
{{Display Title|Sample Card}}
{{See_Also|{{Trait|Example}}}}
{{Infobox Consumable
|Price=Scarce {{Scarce}}
}}
[[File:Sample.png|192px]]

Example effect with {{Ammo Icon|Bolt|size=16px}} bolts.
"""
        self.assertEqual(introduction(tarot), "Example effect with bolts.")
        equipment = """{{Infobox Tool
|Title=Sample
}}
== Description ==
Describes the usable equipment.
== Effect ==
Additional information.
"""
        self.assertEqual(introduction(equipment), "Describes the usable equipment.")
        with self.assertRaises(ValueError):
            introduction("#REDIRECT [[Other]]")

    def test_trait_cache_commits_only_after_all_batches(self):
        section = "猎人特质"
        group = self.cache.groups[section][:21]
        cache = WikiCache(self.folder, group)

        def response(cards):
            items = [
                {"title": card.wiki_page, "revisions": [{
                    "revid": card.wiki_revision, "slots": {"main": {"content": "Offline effect description."}}
                }]}
                for card in cards
            ]
            reply = Mock()
            reply.error.return_value = QNetworkReply.NetworkError.NoError
            reply.readAll.return_value = json.dumps({"query": {"pages": items}}).encode()
            return reply

        legacy_card = next(card for card in group if card.id == "doctor")
        legacy = extract(json.loads(response([legacy_card]).readAll()), [legacy_card])
        cache.path("常用特质").write_text(json.dumps(legacy), encoding="utf-8")
        upgraded = WikiCache(self.folder, group)
        self.assertNotIn(section, upgraded.saved)
        self.assertEqual(upgraded.cached_item(legacy_card), legacy["items"][legacy_card.wiki_page])

        cache.queue = [section]
        with patch("raven.wiki.QTimer.singleShot"):
            cache._finish(response(group[:20]))
        self.assertFalse(cache.path(section).exists())
        self.assertEqual(cache._batch(), group[20:])
        cache._finish(response(group[20:]))
        self.assertFalse(cache.queue)
        self.assertEqual(len(WikiCache(self.folder, group).saved[section]["items"]), len(group))

    def test_ammo_uses_one_page_and_caches_each_heading(self):
        ammo = self.cache.groups["弹药"]
        self.cache.queue = ["弹药"]
        self.assertEqual(self.cache._batch(), ammo)
        page = {"query": {"pages": [{"title": "Ammo", "revisions": [{
            "revid": 100, "slots": {"main": {"content":
                "== Regular Ammo ==\n=== {{Ammo_Icon|Compact}}Compact Ammo ===\n* Compact game effect\n"
                "=== {{Ammo_Icon|Medium|}Medium Ammo}}Medium Ammo ===\n* Medium game effect\n"
            }},
        }]}]}}
        data = extract(page, ammo[:2])
        validate(data, ammo[:2])
        self.assertEqual(data["items"]["Ammo#Compact_Ammo"]["text"], "* Compact game effect")
        self.assertEqual(data["items"]["Ammo#Medium_Ammo"]["text"], "* Medium game effect")

    def test_variant_anchors_keep_page_introduction(self):
        group = [card for card in self.cache.groups["怪物"]
                 if card.id in ("bileweaver", "bloodweaver")]
        pages = [{"title": card.wiki_page, "revisions": [{
            "revid": card.wiki_revision,
            "slots": {"main": {"content": "Weavers are little spider-like creatures found at the nest."}},
        }]} for card in group]
        data = extract({"query": {"pages": pages}}, group)
        validate(data, group)
        self.assertEqual(len(data["items"]), 2)
        for card in group:
            self.assertEqual(data["items"][card.wiki_key]["text"],
                             "Weavers are little spider-like creatures found at the nest.")

    def test_target_stats_render_in_both_languages(self):
        prefs = Preferences(self.folder / "stats-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache)
        window.show()
        window.section.set_category("首领")
        window.search.setText("屠夫")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "butcher")
        text = window.reader.toPlainText()
        self.assertIn("基础数据", text)
        self.assertIn("生命值", text)
        self.assertIn("2,000", text)
        self.assertIn("驱逐 350", text)
        self.assertIn("头部\n×0\n胸部\n×0.75\n手臂\n×0.5\n腿部\n×0.5", text)
        self.assertIn("<table", window.reader.property("content"))
        self.assertEqual(ReferenceWindow.stat_lines(window.active_card)[-4:],
                         ["头部 ×0", "胸部 ×0.75", "手臂 ×0.5", "腿部 ×0.5"])

        window.english.click()
        self.app.processEvents()
        text = window.reader.toPlainText()
        self.assertIn("HP", text)
        self.assertIn("Banish 350", text)
        self.assertIn("Head\n×0\nChest\n×0.75\nArms\n×0.5\nLegs\n×0.5", text)
        self.assertEqual(ReferenceWindow.stat_lines(window.active_card, True)[-4:],
                         ["Head ×0", "Chest ×0.75", "Arms ×0.5", "Legs ×0.5"])
        next(button for button in window.english.group().buttons()
             if button.text() == "中文").click()
        self.app.processEvents()
        window.section.set_category("全部目标")

        window.search.setText("肉瘤怪")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "meathead")
        self.assertIn("头部\n—", window.reader.toPlainText())
        window.search.setText("胆汁织网者")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "bileweaver")
        text = window.reader.toPlainText()
        self.assertIn("生命值", text)
        self.assertIn("30", text)
        self.assertNotIn("头部", text)
        self.assertNotIn("手臂", text)
        window.close()

    def test_partial_and_corrupt_cache(self):
        group = self.cache.groups["首领"]
        pages = [{"title": c.wiki_page, "revisions": [{
            "revid": c.wiki_revision,
            "slots": {"main": {"content": "An offline entry."}},
        }]} for c in group]
        data = extract({"query": {"pages": pages}}, group)
        self.cache.path("首领").write_text(json.dumps(data), encoding="utf-8")
        self.cache.path("怪物").write_text("{", encoding="utf-8")
        restored = WikiCache(self.folder, self.cards)
        self.assertEqual(list(restored.saved), ["首领"])
        dialog = CachePanel(restored, None)
        self.assertNotIn("首领", dialog.selected())
        self.assertIn("怪物", dialog.selected())
        with self.assertRaises(KeyError):
            extract({"query": {"pages": pages[:-1]}}, group)
        reply = Mock()
        reply.error.return_value = QNetworkReply.NetworkError.HostNotFoundError
        reply.errorString.return_value = "offline"
        restored.queue = ["首领"]
        with self.assertLogs(level="WARNING"):
            restored._finish(reply)
        self.assertEqual(restored.failed, {"首领"})
        self.assertEqual(restored.saved["首领"], data)
        self.assertEqual(WikiCache(self.folder, self.cards).saved, restored.saved)
        prefs = Preferences(self.folder / "preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=restored)
        chinese = window.reader.toPlainText()
        self.assertIn(group[0].summary, chinese)
        restored.saved["首领"]["items"][group[0].wiki_page]["revision"] += 1
        restored.changed.emit()
        self.assertEqual(window.reader.toPlainText(), chinese)
        self.assertIn(f"Targets/Butcher?oldid={group[0].wiki_revision}", window.sources.text())
        window.english.click()
        self.assertIn("An offline entry.", window.reader.toPlainText())
        self.assertNotIn(group[0].summary, window.reader.toPlainText())
        self.assertIn(f"Targets/Butcher?oldid={group[0].wiki_revision + 1}", window.sources.text())
        window.search.setText("Spider")
        self.assertIn("Targets/Spider?action=history", window.sources.text())
        window.search.setText("Grunt")
        self.assertIn("还没有英文缓存", window.reader.toPlainText())
        window.english.group().buttons()[0].click()
        self.assertIn(window.active_card.summary, window.reader.toPlainText())
        window.close()

    def test_appearance_persists_and_preserves_selection(self):
        path = self.folder / "preferences.json"
        path.write_text('{"options": {"theme": "unknown"}}', encoding="utf-8")
        prefs = Preferences(path)
        self.assertEqual(prefs.options["theme"], "copper")
        self.addCleanup(self.app.setStyleSheet, STYLE)
        prefs.option_changed.connect(
            lambda key: self.app.setStyleSheet(stylesheet(prefs.options[key])) if key == "theme" else None
        )
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        self.addCleanup(main.close)
        main.resize(main.minimumSize())
        main.show()
        main.search.setText("Boss")
        main.navigate(1)
        self.app.processEvents()
        card = main.active_card
        main.favorite_button.click()
        heights = {}
        for key in ("atlas", "signal", "copper"):
            main.settings.themes[key].click()
            self.app.processEvents()
            self.assertEqual(Preferences(path).options["theme"], key)
            heights[key] = main.entries.sizeHintForRow(0)
            self.assertEqual(main.theme, key)
            self.assertEqual(main.search.text(), "Boss")
            self.assertEqual(main.active_card, card)
            self.assertTrue(main.favorite_button.isChecked())
            self.assertIn(card.name, main.banner.accessibleName())
            self.assertGreater(main.reader.height(), 50)
            self.assertFalse(main.grab().isNull())
        self.assertLess(heights["signal"], heights["atlas"])

    def test_search_navigation_and_reset(self):
        prefs = Preferences(self.folder / "preferences.json")
        window = ReferenceWindow(self.cards, prefs, images=ImageCache(self.folder / "images"))
        self.addCleanup(window.close)
        window.resize(window.minimumSize())
        window.show()
        self.app.processEvents()
        QTest.keyClick(window, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(window.search.hasFocus())
        window.search.setText("Boss")
        first = window.active_card
        QTest.keyClick(window.search, Qt.Key.Key_Down)
        self.assertNotEqual(first, window.active_card)
        QTest.keyClick(window.search, Qt.Key.Key_Up)
        self.assertEqual(first, window.active_card)
        QTest.keyClick(window.search, Qt.Key.Key_Escape)
        self.assertFalse(window.search.text())
        window.section.set_category("塔罗牌")
        self.app.processEvents()
        self.assertTrue(window.preview.isVisible())
        top = window.preview.mapTo(window, QPoint(0, 0)).y()
        self.assertEqual(top, window.reader.mapTo(window, QPoint(0, 0)).y())
        self.assertLessEqual(window.preview.height(), window.reader.height())
        self.assertLess(top + window.preview.height(),
                        window.source_toggle.mapTo(window, QPoint(0, 0)).y())
        self.assertTrue(window.sources.isHidden())
        window.source_toggle.click()
        self.assertTrue(window.sources.isVisible())
        self.assertIn("CC BY-SA 4.0", window.sources.text())
        window.source_toggle.click()
        window.favorites_only.click()
        window.search.setText("无结果")
        self.assertTrue(window.reset_filters.isVisible())
        window.reset_filters.click()
        self.assertEqual(window.matches, self.cards)
        self.assertTrue(window.search.hasFocus())
        self.assertTrue(window.preview_column.isHidden())
        self.assertTrue(window.cache_art.isVisible())

    def test_main_window_library_filters(self):
        prefs = Preferences(self.folder / "preferences.json")
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        main.resize(main.minimumSize())
        main.show()
        self.app.processEvents()
        self.assertIsInstance(main.map_page, MapPage)
        main.section.set_category("首领")
        self.assertEqual(len(main.matches), 5)
        main.search.setText("SCRAPBEAK")
        main.favorite_button.click()
        main.favorites_only.click()
        self.assertEqual(main.active_card.id, "scrapbeak")
        main.favorite_button.click()
        self.assertTrue(main.empty.isVisible())
        main.search.setText("无匹配")
        self.assertIsNone(main.active_card)
        main.favorites_only.setChecked(False)
        main.section.set_category("消耗品")
        main.search.setText("弹药箱")
        self.assertEqual(main.active_card.id, "consumable-ammo-box")
        main.section.set_category("工具")
        self.assertIsNone(main.active_card)
        main.search.setText("急救包")
        self.assertEqual(main.active_card.id, "tool-first-aid-kit")
        main.section.set_category("特殊长型弹药")
        main.search.setText("Mosin-Nagant")
        self.assertTrue(main.matches)
        main.section.set_category("全部武器")
        main.search.setText("棒球棍")
        self.assertEqual(main.active_card.id, "weapon-baseball-bat")
        main.section.set_category("弹药")
        main.search.setText("达姆弹")
        self.assertEqual(main.active_card.wiki_key, "Ammo#Dumdum_Ammo")
        self.assertIn("Ammo?oldid=15590#Dumdum_Ammo", main.sources.text())
        self.assertTrue(main.artwork.isHidden())
        main.section.set_category("塔罗牌")
        main.search.setText("愚者")
        self.assertFalse(main.artwork.isHidden())
        self.assertIn("File:Tarot_Card_The_Fool.png", main.artwork.text())
        main.search.setText("地图集")
        self.assertIn("File:Consumable_Tarot_Card_The_Atlas.png", main.artwork.text())
        main.close()

    def test_tarot_image_cache(self):
        card = next(card for card in self.cards if card.id == "tarot-fool")
        thumb = ("https://huntshowdown.wiki.gg/images/thumb/Tarot_Card_The_Fool.png/"
                 "240px-Tarot_Card_The_Fool.png")
        payload = {"query": {"pages": [{"title": card.wiki_image, "imageinfo": [{
            "mime": "image/png",
            "thumburl": thumb,
            "url": "https://huntshowdown.wiki.gg/images/Tarot_Card_The_Fool.png",
        }]}]}}
        info_url = image_info_url(card.wiki_image)
        self.assertIn("prop=imageinfo", info_url)
        self.assertIn("iiurlwidth=240", info_url)
        self.assertIn("File%3ATarot+Card+The+Fool.png", info_url)
        self.assertEqual(image_url(payload, card.wiki_image), thumb)
        jpeg_payload = {"query": {"pages": [{"title": card.wiki_image, "imageinfo": [{
            "mime": "image/jpeg",
            "thumburl": thumb,
            "url": "https://huntshowdown.wiki.gg/images/Target.jpg",
        }]}]}}
        self.assertEqual(image_url(jpeg_payload, card.wiki_image), thumb)

        invalid = [
            {"query": {"pages": [{"title": card.wiki_image, "missing": True}]}},
            {"query": {"pages": [{"title": card.wiki_image, "imageinfo": [{
                "mime": "text/plain", "url": thumb}]}]}},
            {"query": {"pages": [{"title": card.wiki_image, "imageinfo": [{
                "mime": "image/png", "url": "https://example.com/card.png"}]}]}},
        ]
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                image_url(data, card.wiki_image)

        image = QImage(2, 2, QImage.Format.Format_ARGB32)
        image.fill(0xFF000000)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        png = bytes(buffer.data())
        buffer.close()
        jpeg_buffer = QBuffer()
        jpeg_buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(image.save(jpeg_buffer, "JPEG"))
        jpeg = bytes(jpeg_buffer.data())
        jpeg_buffer.close()
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        self.assertTrue(png_bytes(jpeg).startswith(b"\x89PNG"))

        images = ImageCache(self.folder / "images")
        self.assertFalse(images.has(card))
        images.path(card).parent.mkdir(parents=True, exist_ok=True)
        images.path(card).write_bytes(png)
        self.assertTrue(images.has(card))
        self.assertEqual((images.pixmap(card).width(), images.pixmap(card).height()), (2, 2))

        images.path(card).unlink()
        images.pixmaps.clear()
        changed, failed = [], []
        images.changed.connect(changed.append)
        images.failed.connect(lambda card_id, message: failed.append((card_id, message)))
        info_reply = Mock()
        info_reply.error.return_value = QNetworkReply.NetworkError.NoError
        info_reply.readAll.return_value = json.dumps(payload).encode()
        images.pending.add(card.id)
        with patch.object(images, "_request_image") as request_image:
            images._info_finished(info_reply, card)
        request_image.assert_called_once_with(card, thumb)

        image_reply = Mock()
        image_reply.error.return_value = QNetworkReply.NetworkError.NoError
        image_reply.url.return_value = QUrl(thumb)
        image_reply.readAll.return_value = png
        images._image_finished(image_reply, card)
        self.assertEqual(changed, [card.id])
        self.assertEqual(failed, [])
        self.assertTrue(images.has(card))

        images.path(card).unlink()
        images.pixmaps.clear()
        changed.clear()
        jpeg_reply = Mock()
        jpeg_reply.error.return_value = QNetworkReply.NetworkError.NoError
        jpeg_reply.url.return_value = QUrl(thumb)
        jpeg_reply.readAll.return_value = jpeg
        images.pending.add(card.id)
        images._image_finished(jpeg_reply, card)
        self.assertEqual(changed, [card.id])
        self.assertTrue(images.path(card).read_bytes().startswith(b"\x89PNG"))
        self.assertTrue(images.has(card))

        images.path(card).unlink()
        images.pixmaps.clear()
        offline = Mock()
        offline.error.return_value = QNetworkReply.NetworkError.HostNotFoundError
        offline.errorString.return_value = "offline"
        images.pending.add(card.id)
        with self.assertLogs(level="WARNING"):
            images._info_finished(offline, card)
        self.assertEqual(failed[-1][0], card.id)
        self.assertIn("offline", failed[-1][1])
        self.assertFalse(images.is_fetching(card))

        images.path(card).parent.mkdir(parents=True, exist_ok=True)
        images.path(card).write_bytes(png)
        images.pixmaps.clear()
        prefs = Preferences(self.folder / "image-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=images)
        window.show()
        window.section.set_category("塔罗牌")
        window.search.setText("愚者")
        self.app.processEvents()
        self.assertFalse(window.preview.isHidden())
        self.assertFalse(window.preview.pixmap().isNull())
        self.assertEqual(window.preview.width(), 156)
        self.assertEqual(window.preview.mapTo(window, QPoint(0, 0)).y(),
                         window.reader.mapTo(window, QPoint(0, 0)).y())
        window.close()

        empty = ImageCache(self.folder / "empty-images")
        placeholder = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        placeholder.show()
        placeholder.section.set_category("塔罗牌")
        placeholder.search.setText("愚者")
        self.app.processEvents()
        self.assertFalse(placeholder.preview.isHidden())
        self.assertEqual(placeholder.preview.text(), "点击获取全部塔罗牌牌面")
        self.assertEqual(placeholder.preview.mapTo(placeholder, QPoint(0, 0)).y(),
                         placeholder.reader.mapTo(placeholder, QPoint(0, 0)).y())
        with patch.object(empty, "request_group") as request_group:
            placeholder.preview.clicked.emit()
            request_group.assert_called_once()
            cards, group = request_group.call_args.args
            self.assertEqual(group, "tarot")
            self.assertEqual([card.id for card in cards],
                             [card.id for card in self.cache.groups["塔罗牌"]])
        placeholder.close()

    def test_image_cache_path_tracks_wiki_file(self):
        card = self.cache.groups["塔罗牌"][0]
        images = ImageCache(self.folder / "source-images")
        self.assertEqual(images.path(card), images.path(card))
        other = replace(card, wiki_image="File:Tarot Card Changed.png")
        self.assertNotEqual(images.path(card), images.path(other))
        self.assertLessEqual(len(images.path(card).stem), 64)

    def test_trait_image_batch_click(self):
        empty = ImageCache(self.folder / "trait-images")
        prefs = Preferences(self.folder / "trait-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        window.show()
        window.section.set_category("全部特质")
        window.search.setText("医生")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "doctor")
        self.assertTrue(window.preview_column.isHidden())
        self.assertTrue(window.banner.item.isHidden())
        self.assertTrue(window.cache_art.isVisible())
        self.assertEqual(window.cache_art.toolTip(), "缓存全部特质图标")
        with patch.object(empty, "request_group") as request_group:
            window.cache_art.click()
            request_group.assert_called_once()
            cards, group = request_group.call_args.args
            self.assertEqual(group, "traits")
            self.assertEqual(len(cards), 87)
            self.assertTrue(all(card.wiki_image for card in cards))
        window.close()

    def test_target_image_batch_click(self):
        empty = ImageCache(self.folder / "target-images")
        prefs = Preferences(self.folder / "target-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        window.show()
        window.section.set_category("全部目标")
        window.search.setText("屠夫")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "butcher")
        self.assertTrue(window.preview_column.isHidden())
        self.assertTrue(window.banner.item.isHidden())
        self.assertTrue(window.cache_art.isVisible())
        self.assertEqual(window.cache_art.toolTip(), "缓存全部目标图像")
        with patch.object(empty, "request_group") as request_group:
            window.cache_art.click()
            request_group.assert_called_once()
            cards, group = request_group.call_args.args
            self.assertEqual(group, "target")
            self.assertEqual(len(cards), 20)
            self.assertTrue(all(card.wiki_image for card in cards))
            self.assertNotIn("leech", {card.id for card in cards})
        window.close()

    def test_equipment_image_batch_click(self):
        cases = (
            ("工具", "tool-first-aid-kit", "急救包", "tools", "工具图标", 24),
            ("消耗品", "consumable-ammo-box", "弹药箱", "consumables", "消耗品图标", 39),
        )
        for category, card_id, query, group, label, expected in cases:
            with self.subTest(category=category):
                empty = ImageCache(self.folder / f"{group}-images")
                prefs = Preferences(self.folder / f"{group}-preferences.json")
                window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
                window.show()
                window.section.set_category(category)
                window.search.setText(query)
                self.app.processEvents()
                self.assertEqual(window.active_card.id, card_id)
                self.assertTrue(window.preview_column.isHidden())
                self.assertEqual(window.cache_art.toolTip(), f"缓存全部{label}")
                self.assertEqual(window.image_group(window.active_card), group)
                with patch.object(empty, "request_group") as request_group:
                    window.cache_art.click()
                    request_group.assert_called_once()
                    cards, sent_group = request_group.call_args.args
                    self.assertEqual(sent_group, group)
                    self.assertEqual(len(cards), expected)
                    self.assertTrue(all(card.wiki_image for card in cards))
                    self.assertNotIn("consumable-wormseed-shot", {card.id for card in cards})
                window.close()

    def test_weapon_image_batch_click(self):
        empty = ImageCache(self.folder / "weapon-images")
        prefs = Preferences(self.folder / "weapon-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        window.show()
        window.section.set_category("全部武器")
        window.search.setText("1865 卡宾枪")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "weapon-1865-carbine")
        self.assertTrue(window.preview_column.isHidden())
        window.resize(1120, 740)
        self.assertEqual(window.weapon_download.text(), "缓存预览图")
        self.assertIn("缓存全部武器原图", window.weapon_download.toolTip())
        self.assertTrue(window.weapon_download.isVisible())
        self.assertTrue(window.banner.item.isHidden())
        with patch.object(empty, "request_group") as request_group:
            window.weapon_download.click()
            request_group.assert_called_once()
            cards, group = request_group.call_args.args
            self.assertEqual(group, "weapons")
            self.assertEqual(len(cards), 150)
            self.assertTrue(all(card.wiki_image for card in cards))
            self.assertNotIn("ammo-compact-ammo", {card.id for card in cards})
            self.assertNotIn("weapon-lancaster", {card.id for card in cards})
        window.batch_progress("weapons", 30, 150)
        self.assertIn("30/150", window.weapon_download.text())
        self.assertFalse(window.weapon_download.isEnabled())
        window.batch_finished("weapons", 148, 2)
        self.assertTrue(window.weapon_download.isEnabled())
        self.assertIn("重试", window.weapon_download.text())
        window.close()

    def test_weapon_original_upgrade_keeps_thumbnail_until_success(self):
        card = next(c for c in self.cards if c.id == "weapon-1865-carbine")
        images = ImageCache(self.folder)
        legacy = self.folder / f"{image_stem(card)}.png"
        legacy.write_bytes(make_png(240, 60))
        self.assertEqual(images.pixmap(card).width(), 240)
        with patch.object(images.network, "get", return_value=Mock()) as get:
            images.request_group([card], "weapons")
            self.assertNotIn("iiurlwidth", get.call_args.args[0].url().query())
        with self.assertLogs(level="WARNING"):
            images._fail(card, "offline")
        self.assertEqual(images.pixmap(card).width(), 240)
        with patch.object(images, "_request_info"):
            images.request_group([card], "weapons")
        url = "https://huntshowdown.wiki.gg/images/Weapon_1865_Carbine.png"
        info = {"url": url, "mime": "image/png", "thumburl": url + "?small"}
        reply = json_reply({"query": {"pages": [{"imageinfo": [info]}]}})
        with patch.object(images, "_request_image") as fetch:
            images._info_finished(reply, card)
            fetch.assert_called_once_with(card, url)
        reply = Mock()
        reply.error.return_value = QNetworkReply.NetworkError.NoError
        reply.url.return_value = QUrl(url)
        reply.readAll.return_value = make_png(512, 128)
        images._image_finished(reply, card)
        self.assertEqual(images.pixmap(card).width(), 512)
        self.assertTrue(legacy.exists())
        with patch.object(images, "_request_info") as request:
            images.request_group([card], "weapons")
            request.assert_not_called()

    def test_weapon_without_wiki_image_hides_preview(self):
        empty = ImageCache(self.folder / "missing-weapon-images")
        prefs = Preferences(self.folder / "missing-weapon-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        window.show()
        window.section.set_category("全部武器")
        window.search.setText("Lancaster")
        self.app.processEvents()
        row = next(index for index, card in enumerate(window.matches)
                   if card.id == "weapon-lancaster")
        window.entries.setCurrentRow(row)
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "weapon-lancaster")
        self.assertTrue(window.preview.isHidden())
        self.assertTrue(window.preview_column.isHidden())
        self.assertTrue(window.artwork.isHidden())
        with patch.object(empty, "request_group") as request_group:
            window.preview.clicked.emit()
            request_group.assert_not_called()
        window.close()

    def test_target_banner_upgrade_and_legacy_fallback(self):
        card = next(c for c in self.cards if c.id == "assassin")
        images = ImageCache(self.folder)
        old = replace(card, wiki_image="File:Assassin.jpg")
        legacy = self.folder / f"{image_stem(old)}.png"
        legacy.write_bytes(make_png(240, 135))
        window = ReferenceWindow(self.cards, Preferences(self.folder / "prefs.json"), images=images)
        self.addCleanup(window.close)
        window.resize(1120, 740)
        window.show()
        window.section.set_category("全部目标")
        window.search.setText("变异刺客")
        self.app.processEvents()
        self.assertTrue(window.preview_column.isHidden())
        self.assertEqual(window.banner.item.kind, "scene")
        self.assertEqual(window.banner.item.pixmap.width(), 240)
        self.assertIn("File:Assassin.jpg", window.artwork.text())
        self.assertGreaterEqual(window.banner.height(), 150)
        self.assertGreater(window.reader.width(), window.banner.width() - 60)
        with patch.object(images.network, "get", return_value=Mock()) as get:
            images.request_group([card], "target")
            self.assertIn("iiurlwidth=1920", get.call_args.args[0].url().query())
        reply = Mock()
        reply.error.return_value = QNetworkReply.NetworkError.NoError
        reply.url.return_value = QUrl("https://huntshowdown.wiki.gg/images/test.jpg")
        reply.readAll.return_value = b"bad"
        with self.assertLogs(level="WARNING"):
            images._image_finished(reply, card)
        self.assertEqual(window.banner.item.pixmap.width(), 240)
        self.assertFalse(images.path(card).exists())
        picture = QImage(1920, 1080, QImage.Format.Format_RGB32)
        picture.fill(Qt.GlobalColor.black)
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        self.assertTrue(picture.save(buffer, "JPEG"))
        reply.readAll.return_value = bytes(buffer.data())
        with patch.object(images, "_request_info"):
            images.request_group([card], "target")
        images._image_finished(reply, card)
        self.assertEqual(window.banner.item.pixmap.width(), 1920)
        self.assertTrue(images.path(card).read_bytes().startswith(b"\xff\xd8"))
        self.assertTrue(legacy.exists())
        self.assertIn("Winter_Solstice_Assassin", window.artwork.text())
        with patch.object(images, "_request_info") as fetch:
            images.request_group([card], "target")
            fetch.assert_not_called()
        monster = next(c for c in self.cards if c.id == "grunt")
        with patch.object(images.network, "get", return_value=Mock()) as get:
            images.request(monster)
            if images.requests.queue:
                images.requests._next()  # simulate the next permitted dispatch under the network mock
            self.assertIn("iiurlwidth=960", get.call_args.args[0].url().query())
        images._image_finished(reply, monster)
        self.assertEqual(images.pixmap(monster).size(), QSize(960, 540))
        images.path(card).write_bytes(b"broken JPEG")
        reopened = ImageCache(self.folder)
        self.assertEqual(reopened.pixmap(card).width(), 240)
        self.assertFalse(reopened._ready(card))
        window.resize(window.minimumSize())
        self.app.processEvents()
        self.assertTrue(window.banner.rect().contains(window.banner.item.geometry()))
        self.assertTrue(window.preview_column.isHidden())

    def test_trait_badges_keep_source_size_and_hide_side_column(self):
        images = ImageCache(self.folder)
        window = ReferenceWindow(self.cards, Preferences(self.folder / "prefs.json"), images=images)
        self.addCleanup(window.close)
        window.show()
        for section in ("猎人特质", "活动特质", "历史特质"):
            card = next(c for c in self.cards if c.section == section)
            images.path(card).write_bytes(make_png(64, 64))
            window.section.set_category(section)
            self.app.processEvents()
            self.assertEqual(window.banner.item.kind, "badge")
            self.assertTrue(window.banner.item.isVisible())
            self.assertEqual(window.banner.item.pixmap.width(), 64)
            self.assertLess(window.banner.item.x(), 30)
            self.assertTrue(window.preview_column.isHidden())
            self.assertIn("特质效果", window.reader.toPlainText())
        window.section.set_category("塔罗牌")
        self.assertTrue(window.banner.item.isHidden())
        self.assertFalse(window.preview_column.isHidden())

    def test_weapon_art_uses_banner_and_full_width_reader(self):
        card = next(card for card in self.cards if card.id == "weapon-1865-carbine")
        images = ImageCache(self.folder / "wide-weapon-images")
        images.path(card).parent.mkdir(parents=True, exist_ok=True)
        images.path(card).write_bytes(make_png(512, 128))
        prefs = Preferences(self.folder / "wide-weapon-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=images)
        window.resize(1120, 740)
        window.show()
        window.section.set_category("全部武器")
        window.search.setText("1865 卡宾枪")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "weapon-1865-carbine")
        art = window.banner.item
        self.assertTrue(art.isVisible())
        self.assertTrue(window.preview_column.isHidden())
        self.assertGreater(art.width(), 360)
        self.assertAlmostEqual(art.width() / art.height(), 4, delta=.05)
        self.assertGreater(window.reader.width(), window.banner.width() - 60)
        self.assertEqual(window.reader.horizontalScrollBar().maximum(), 0)
        art.click()
        dialog = self.app.activeModalWidget()
        self.assertIsNotNone(dialog)
        dialog.close()
        window.resize(window.minimumSize())
        self.app.processEvents()
        self.assertTrue(window.banner.rect().contains(art.geometry()))
        self.assertGreater(art.x(), window.banner.width() * .35)
        self.assertTrue(window.preview_column.isHidden())
        window.search.clear()
        window.section.set_category("弹药")
        self.app.processEvents()
        self.assertTrue(art.isHidden())
        self.assertTrue(window.cache_art.isHidden())
        self.assertIsNone(art.pixmap)
        window.close()

    def test_banner_item_cache_updates_and_category_sizes(self):
        images = ImageCache(self.folder / "banner-items")
        prefs = Preferences(self.folder / "banner-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=images)
        self.addCleanup(window.close)
        window.resize(1120, 740)
        window.show()
        for category, size, limit in (
            ("手枪", (480, 120), 408),
            ("近战武器", (100, 400), 124),
            ("工具", (128, 128), 104),
            ("消耗品", (128, 128), 104),
        ):
            with self.subTest(category=category):
                card = next(c for c in self.cards if c.section == category and c.wiki_image)
                window.search.setText(card.english_name)
                window.entries.setCurrentRow(window.matches.index(card))
                self.app.processEvents()
                art = window.banner.item
                self.assertTrue(art.isHidden())
                self.assertTrue(window.preview_column.isHidden())
                images.pixmaps[card.id] = QPixmap(*size)
                images.pixmaps[card.id].fill(Qt.GlobalColor.white)
                images.changed.emit(card.id)
                self.app.processEvents()
                self.assertTrue(art.isVisible())
                self.assertLessEqual(max(art.width(), art.height()), limit)
                self.assertAlmostEqual(art.width() / art.height(), size[0] / size[1], delta=.05)
                self.assertTrue(window.banner.rect().contains(art.geometry()))

    def test_leech_search_and_favorite_open_meathead_details(self):
        path = self.folder / "leech-preferences.json"
        path.write_text(json.dumps({"favorites": ["leech"]}), encoding="utf-8")
        prefs = Preferences(path)
        self.assertEqual(prefs.favorites, {"meathead"})
        window = ReferenceWindow(self.cards, prefs, cache=self.cache)
        self.addCleanup(window.close)
        window.show()
        window.section.set_category("全部目标")
        window.favorites_only.setChecked(True)
        for query in ("水蛭", "蚂蟥", "Leech"):
            with self.subTest(query=query):
                window.search.setText(query)
                self.app.processEvents()
                self.assertEqual([card.id for card in window.matches], ["meathead"])
                self.assertEqual(window.active_card.id, "meathead")
        text = window.reader.toPlainText()
        self.assertIn("10 点生命值", text)
        self.assertIn("10 点经验", text)
        window.english.click()
        text = window.reader.toPlainText()
        self.assertIn("10 HP", text)
        self.assertIn("10 XP", text)

    def test_image_batch_cache(self):
        tarot = self.cache.groups["塔罗牌"]
        images = ImageCache(self.folder / "batch-images")
        png = make_png()
        for card in tarot[:14]:
            path = images.path(card)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
        progress, finished = [], []
        images.batch_progress.connect(lambda group, done, total: progress.append((group, done, total)))
        images.batch_finished.connect(lambda group, cached, failed: finished.append((group, cached, failed)))
        with patch.object(images, "_request_info") as info:
            self.assertTrue(images.request_group(tarot, "tarot"))
            self.assertEqual(progress, [("tarot", 14, 16)])
            self.assertEqual(images.pending, {tarot[14].id, tarot[15].id})
            self.assertFalse(images.queue)
            self.assertEqual(info.call_count, 2)
            self.assertFalse(images.request_group(tarot, "tarot"))
        for card in tarot[14:]:
            reply = Mock()
            reply.error.return_value = QNetworkReply.NetworkError.NoError
            reply.url.return_value = QUrl("https://huntshowdown.wiki.gg/images/Trait_Test.png")
            reply.readAll.return_value = png
            images._image_finished(reply, card)
        self.assertEqual((progress[1], progress[-1]), (("tarot", 15, 16), ("tarot", 16, 16)))
        self.assertEqual(finished, [("tarot", 16, 0)])
        self.assertFalse(images.is_batching())
        self.assertEqual(images.cached_count(tarot), 16)

        limited = ImageCache(self.folder / "limited-images")
        traits = [card for section in ("猎人特质", "活动特质", "历史特质")
                  for card in self.cache.groups[section]]
        with patch.object(limited, "_request_info") as info:
            self.assertTrue(limited.request_group(traits, "traits"))
            self.assertEqual(len(limited.pending), 4)
            self.assertEqual(len(limited.queue), 83)
            self.assertEqual(info.call_count, 4)

    def test_image_batch_failure(self):
        tarot = self.cache.groups["塔罗牌"]
        images = ImageCache(self.folder / "failed-batch")
        png = make_png()
        for card in tarot[:15]:
            path = images.path(card)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
        finished = []
        images.batch_finished.connect(lambda group, cached, failed: finished.append((group, cached, failed)))
        with patch.object(images, "_request_info"):
            self.assertTrue(images.request_group(tarot, "tarot"))
        offline = Mock()
        offline.error.return_value = QNetworkReply.NetworkError.HostNotFoundError
        offline.errorString.return_value = "offline"
        with self.assertLogs(level="WARNING"):
            images._info_finished(offline, tarot[15], images.generation)
        self.assertEqual(finished, [("tarot", 15, 1)])
        self.assertEqual(images.errors[tarot[15].id], "offline")

    def test_image_cache_ignores_old_folder_replies(self):
        tarot = self.cache.groups["塔罗牌"]
        images = ImageCache(self.folder / "old-images")
        card = tarot[0]
        generation = images.generation
        images.pending.add(card.id)
        images.set_folder(self.folder / "new-images")
        reply = Mock()
        reply.error.return_value = QNetworkReply.NetworkError.NoError
        reply.url.return_value = QUrl("https://huntshowdown.wiki.gg/images/Tarot_Card_The_Fool.png")
        reply.readAll.return_value = make_png()
        images._image_finished(reply, card, generation)
        self.assertFalse(images.path(card).exists())
        reply.deleteLater.assert_called_once_with()

    def test_wiki_map_parsing(self):
        revision, markers = parse_markers({
            "query": {
                "revisionId": 16537,
                "markers": {
                    "Compounds": [[100, 200, {
                        "label": "<b>Alice Farm</b>",
                        "desc": "A &amp; B",
                        "article": "Alice Farm",
                    }]],
                    "Spawn_Points": [[0, 1000]],
                    "Unknown_Group": [],
                },
            }
        })
        self.assertEqual(revision, 16537)
        self.assertEqual(markers["Compounds"], [[100, 200, {
            "label": "Alice Farm", "desc": "A & B", "article": "Alice Farm",
        }]])
        self.assertEqual(markers["Spawn_Points"], [[0, 1000]])

        unsafe = parse_markers({
            "query": {
                "revisionId": 1,
                "markers": {"Compounds": [[1, 2, {
                    "label": "x" * 200,
                    "desc": "y" * 500,
                    "article": "javascript:alert(1)",
                }]]},
            }
        })[1]
        self.assertEqual(unsafe["Compounds"], [[1, 2, {"label": "x" * 120, "desc": "y" * 400}]])
        self.assertEqual(
            parse_markers({"query": {"revisionId": 1, "markers": {
                "Compounds": [[1, 2, {"article": "a/../b"}]]}}})[1]["Compounds"],
            [[1, 2]],
        )

        for data in (
            {"query": {"revisionId": "1", "markers": {}}},
            {"query": {"revisionId": 1, "markers": []}},
            {"query": {"revisionId": 1, "markers": {"Compounds": [[1]]}}},
            {"query": {"revisionId": 1, "markers": {"Compounds": [[-1, 0]]}}},
            {"query": {"revisionId": 1, "markers": {"Compounds": [[1001, 0]]}}},
            {"query": {"revisionId": 1, "markers": {"Compounds": [["1", 0]]}}},
            {"query": {"revisionId": 1, "markers": {"Compounds": [{"x": 1}]}}},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_markers(data)

        self.assertEqual(
            map_identity({"query": {"pages": [{"pageid": 4930, "lastrevid": 16537}]}}),
            (4930, 16537),
        )
        for data in (
            {"query": {"pages": []}},
            {"query": {"pages": [{"pageid": 4930, "lastrevid": 16537, "missing": True}]}},
            {"query": {"pages": [{"pageid": "4930", "lastrevid": 16537}]}},
            None,
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                map_identity(data)

        image = {"url": "https://huntshowdown.wiki.gg/images/Map.png",
                 "width": 2048, "height": 2048, "mime": "image/png"}
        self.assertEqual(
            background_info({"query": {"pages": [{"imageinfo": [image]}]}}),
            (image["url"], 2048, 2048),
        )
        for change in ({"url": "https://example.com/Map.png"}, {"mime": "image/jpeg"},
                       {"width": 0}, {"height": -1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                background_info({"query": {"pages": [{"imageinfo": [{**image, **change}]}]}})

        png = make_png()
        self.assertTrue(is_png(png))
        self.assertFalse(is_png(b"not a png"))
        self.assertFalse(is_png(b"\x89PNG\r\n\x1a"))

    def test_wiki_map_cache_round_trip(self):
        folder = self.folder / "maps"
        cache = WikiMapCache(folder)
        self.assertFalse(cache.loaded)
        self.assertFalse(folder.exists())
        self.assertIsNone(cache.revision)
        self.assertEqual(cache.markers, {})

        png = make_png()
        changed = []
        cache.changed.connect(lambda: changed.append(True))
        cache.pending = True
        with patch.object(cache, "_get") as get:
            cache._info_finished(json_reply({
                "query": {"pages": [{"pageid": 4930, "lastrevid": 16537}]}
            }))
            get.assert_called_once()
            info_url, handler = get.call_args.args
            self.assertIn("pageid=4930", info_url)
            self.assertIn("revid=16537", info_url)
            self.assertEqual(handler, cache._markers_finished)

            get.reset_mock()
            cache._markers_finished(json_reply({
                "query": {
                    "revisionId": 16537,
                    "markers": {"Compounds": [[10, 20, {
                        "label": "Alice Farm",
                        "desc": "Farm",
                        "article": "Alice Farm",
                    }]]},
                }
            }))
            get.assert_called_once()
            self.assertIn("Map+Stillwater+Bayou+Blank.png", get.call_args.args[0])
            self.assertEqual(get.call_args.args[1], cache._background_finished)

            get.reset_mock()
            cache._background_finished(json_reply({
                "query": {"pages": [{"imageinfo": [{
                    "url": "https://huntshowdown.wiki.gg/images/Map_Stillwater_Bayou_Blank.png",
                    "width": 2,
                    "height": 2,
                    "mime": "image/png",
                }]}]}
            }))
            get.assert_called_once()
            self.assertEqual(
                get.call_args.args[0],
                "https://huntshowdown.wiki.gg/images/Map_Stillwater_Bayou_Blank.png",
            )
            self.assertEqual(get.call_args.args[1], cache._image_finished)
            self.assertEqual(get.call_args.kwargs.get("timeout"), 60000)

        image_reply = Mock()
        image_reply.error.return_value = QNetworkReply.NetworkError.NoError
        image_reply.url.return_value = QUrl(
            "https://huntshowdown.wiki.gg/images/Map_Stillwater_Bayou_Blank.png"
        )
        image_reply.readAll.return_value = png
        cache._image_finished(image_reply)
        self.assertTrue(changed)
        self.assertTrue(cache.loaded)
        self.assertFalse(cache.pending)
        self.assertEqual(cache.error, "")
        self.assertEqual(cache.revision, 16537)
        self.assertEqual(cache.markers["Compounds"][0][2]["article"], "Alice Farm")
        self.assertEqual(cache.image_path().read_bytes(), png)
        stored = json.loads(cache.data_path().read_text(encoding="utf-8"))
        self.assertEqual(stored["schema"], 1)
        self.assertEqual(stored["source"], "https://huntshowdown.wiki.gg/wiki/Map:Stillwater_Bayou")
        self.assertEqual(stored["background"]["width"], 2)

        reloaded = WikiMapCache(folder)
        self.assertTrue(reloaded.loaded)
        self.assertEqual((reloaded.pixmap.width(), reloaded.pixmap.height()), (2, 2))
        self.assertEqual(reloaded.revision, 16537)

        reloaded.pending = True
        with patch.object(reloaded, "_get") as get, self.assertLogs(level="WARNING"):
            reloaded._markers_finished(json_reply({
                "query": {"revisionId": 16538, "markers": {"Compounds": []}},
            }))
        get.assert_not_called()
        self.assertFalse(reloaded.pending)
        self.assertIn("已保留", reloaded.error)
        self.assertEqual(reloaded.markers, stored["markers"])
        self.assertEqual(json.loads(reloaded.data_path().read_text(encoding="utf-8")), stored)

        failed_cache = WikiMapCache(self.folder / "bad-maps")
        failed = []
        failed_cache.failed.connect(failed.append)
        failed_cache.pending = True
        offline = Mock()
        offline.error.return_value = QNetworkReply.NetworkError.HostNotFoundError
        offline.errorString.return_value = "offline"
        with self.assertLogs(level="WARNING"):
            failed_cache._info_finished(offline)
        self.assertFalse(failed_cache.pending)
        self.assertFalse(failed_cache.loaded)
        self.assertEqual(failed_cache.error, "offline")
        self.assertEqual(failed, ["offline"])

    def test_direct_map_overlay_uses_current_layers_without_a_screenshot(self):
        folder = self.folder / "direct-overlay-maps"
        folder.mkdir()
        cache = WikiMapCache(folder)
        cache.image_path().write_bytes(make_png())
        cache.data_path().write_text(json.dumps({
            "schema": 1, "revision": 1, "markers": {"Compounds": [[450, 350, {"label": "Alice Farm"}]]},
        }), encoding="utf-8")
        self.assertTrue(cache.load())
        prefs = Preferences(self.folder / "direct-overlay-preferences.json")
        page = MapPage(prefs, maps=cache)
        self.addCleanup(page.close)
        with patch.object(MapOverlay, "start_alignment") as start:
            self.assertTrue(page.toggle_map_overlay())
        start.assert_called_once()
        self.assertEqual(
            start.call_args.args[0],
            default_overlay_geometry(page.screen().geometry()),
        )
        overlay = page.overlay
        self.addCleanup(overlay.close)
        with patch.object(overlay, "toggle_visibility") as toggle:
            self.assertTrue(page.toggle_map_overlay())
            toggle.assert_called_once()
        self.assertEqual(overlay.map_bounds, WIKI_BOUNDS)
        self.assertEqual(len(overlay.marker_scene.items()), 16)
        overlay.zoom_factor = 2.0
        prefs.set_option("map_layers", ["Compounds", "Hellborn_Spawns"])
        self.assertEqual(len(overlay.marker_scene.items()), 21)
        self.assertEqual(overlay.zoom_factor, 2.0)
        self.assertTrue(page.select_map("lawson"))
        self.assertFalse(overlay.has_layer())
        self.assertFalse(page.toggle_map_overlay())

    def test_overlay_reset_restores_default_geometry_and_zoom(self):
        folder = self.folder / "reset-overlay-maps"
        folder.mkdir()
        cache = WikiMapCache(folder)
        cache.image_path().write_bytes(make_png())
        cache.data_path().write_text(json.dumps({
            "schema": 1, "revision": 1, "markers": {"Compounds": [[450, 350, {"label": "Alice Farm"}]]},
        }), encoding="utf-8")
        self.assertTrue(cache.load())
        prefs = Preferences(self.folder / "reset-overlay-preferences.json")
        page = MapPage(prefs, maps=cache)
        self.addCleanup(page.close)
        self.assertTrue(page.toggle_map_overlay())
        overlay = page.get_overlay()
        self.addCleanup(overlay.close)
        default = default_overlay_geometry(overlay.screen().geometry())
        self.assertEqual(overlay.geometry(), default)

        overlay.resize(320, 320)
        overlay.move(default.x() + 40, default.y() + 60)
        overlay.zoom_factor = 2.5
        overlay.offset = QPointF(30, -12)
        overlay.reset_layout()
        self.assertEqual(overlay.geometry(), default)
        self.assertEqual(overlay.zoom_factor, 1.0)
        self.assertEqual(overlay.offset, QPointF())

    def test_default_overlay_geometry_follows_the_in_game_map_frame(self):
        self.assertEqual(
            default_overlay_geometry(QRect(0, 0, 1920, 1080)),
            QRect(591, 149, 740, 740),
        )
        self.assertEqual(
            default_overlay_geometry(QRect(0, 0, 2560, 1440)),
            QRect(788, 199, 987, 987),
        )
        self.assertEqual(
            default_overlay_geometry(QRect(0, 0, 3840, 2160)),
            QRect(1182, 298, 1480, 1480),
        )
        self.assertEqual(
            default_overlay_geometry(QRect(0, 0, 3440, 1440)),
            QRect(1228, 199, 987, 987),
        )
        self.assertEqual(
            default_overlay_geometry(QRect(0, 0, 1920, 1200)),
            QRect(550, 166, 822, 822),
        )
        self.assertEqual(
            default_overlay_geometry(QRect(1920, 0, 1920, 1080)),
            QRect(2511, 149, 740, 740),
        )
        for width, height in ((1366, 768), (1600, 900), (1920, 1080), (2560, 1600), (3840, 2160)):
            screen = QRect(0, 0, width, height)
            geometry = default_overlay_geometry(screen)
            self.assertEqual(geometry.width(), geometry.height())
            self.assertTrue(screen.contains(geometry), (screen, geometry))
            self.assertLess(geometry.width(), width)

    def test_additional_maps_cache_and_restore_independently(self):
        prefs = Preferences(self.folder / "multi-map-preferences.json")
        folder = prefs.cache_root / "maps"
        maps = WikiMapCache(folder)
        page = MapPage(prefs, maps=maps)
        self.addCleanup(page.close)
        cases = {
            "lawson": ("Lawson Delta", 4962, 22, 7),
            "desalle": ("DeSalle", 4606, 13, 9),
            "mammon": ("Mammons Gulch", 4963, 0, 12),
        }
        for map_id, (filename, page_id, rotjaw, hellborn) in cases.items():
            with self.subTest(map=map_id):
                self.assertTrue(page.select_map(map_id))
                cache = page.maps
                self.assertIs(cache, maps.for_map(map_id))
                self.assertFalse(page.wiki)
                with patch.object(cache, "_get") as get:
                    page.cache_button.click()
                    self.assertTrue(maps.any_pending())
                    cache._info_finished(json_reply({"query": {"pages": [{"pageid": page_id, "lastrevid": 1}]}}))
                    self.assertIn(f"pageid={page_id}", get.call_args.args[0])
                    self.assertIn("action=queryDataMap", get.call_args.args[0])
                    self.assertEqual(get.call_args.args[1], cache._markers_finished)
                    get.reset_mock()
                    cache._markers_finished(json_reply({"query": {
                        "revisionId": 1,
                        "markers": {
                            "Compounds": [[10, 20, {"label": "Wiki Compound"}]],
                            "Watch_Tower": [[30, 40]],
                            "Hunting_Tower": [[50, 60]],
                            "CC_Spawns": [[70, 80]],
                            "Arsenals": [[90, 100]],
                            "Event_Spawns": [[110, 120]],
                            "Easter_Eggs": [[130, 140]],
                        },
                    }}))
                    get.assert_called_once()
                    self.assertIn(f"Map+{filename.replace(' ', '+')}+Blank.png", get.call_args.args[0])
                    self.assertEqual(get.call_args.args[1], cache._background_finished)
                    image_url = "https://huntshowdown.wiki.gg/images/Map.png"
                    cache._background_finished(json_reply({"query": {"pages": [{"imageinfo": [{
                        "url": image_url, "width": 2, "height": 2, "mime": "image/png",
                    }]}]}}))
                    reply = json_reply({})
                    reply.url.return_value = QUrl(image_url)
                    reply.readAll.return_value = make_png()
                    cache._image_finished(reply)
                self.assertTrue(page.wiki)
                self.assertFalse(maps.any_pending())
                self.assertEqual(set(cache.markers), {
                    "Compounds", "Watch_Tower", "Hunting_Tower", "CC_Spawns",
                    "Arsenals", "Event_Spawns", "Easter_Eggs",
                })
                self.assertEqual(len(cache.reference_markers["Compounds"]), 16)
                for supplement in ("Arsenals", "Easter_Eggs"):
                    self.assertIn(supplement, cache.reference_markers)
                    self.assertIn(supplement, page.legend_rows)
                for ignored in ("Watch_Tower", "Hunting_Tower", "CC_Spawns", "Event_Spawns"):
                    self.assertNotIn(ignored, cache.reference_markers)
                    self.assertNotIn(ignored, page.legend_rows)
                compounds = [entry for entry in page.meta.values() if entry["group"] == "Compounds"]
                self.assertEqual(len(compounds), 16)
                self.assertTrue(all(entry["chinese"] and entry["name"] == entry["chinese"] for entry in compounds))
                self.assertEqual(len(cache.reference_markers.get("Rotjaw_Spawns", [])), rotjaw)
                self.assertEqual(len(cache.reference_markers["Hellborn_Spawns"]), hellborn)
                self.assertEqual(sum(marker.isVisible() for marker, _ in page.markers.values()), 16)
                self.assertIn("实际游玩与社区攻略整理", page.cache_details.text())
                self.assertIn("交叉核对参考 Before The Hunt", page.cache_details.text())
                self.assertIn("2.10.1.14", page.cache_details.text())

        self.assertFalse(maps.loaded)
        reopened = WikiMapCache(folder)
        self.assertEqual(Preferences(prefs.path).options["map_id"], "mammon")
        self.assertTrue(all(reopened.for_map(map_id).loaded for map_id in cases))
        settings = ReferenceWindow(self.cards, prefs, cache=WikiCache(prefs.cache_root, self.cards), maps=reopened)
        self.addCleanup(settings.close)
        language = settings.settings.map_label_language
        key = ("wiki", "Compounds:0")
        language.setCurrentIndex(language.findData("bilingual"))
        self.assertEqual(page.markers[key][0].label, "黑刺围场\nBlackthorn Stockyard")
        self.assertEqual(Preferences(prefs.path).options["map_label_language"], "bilingual")
        language.setCurrentIndex(language.findData("en"))
        self.assertEqual(page.markers[key][0].label, "Blackthorn Stockyard")
        page.search.setText("黑刺")
        self.assertEqual(page.suggestions.index(0, 0).data(), "Blackthorn Stockyard")
        language.setCurrentIndex(language.findData("zh"))
        self.assertEqual(page.markers[key][0].label, "黑刺围场")
        page.search.setText("Blackthorn")
        self.assertEqual(page.suggestions.index(0, 0).data(), "黑刺围场")
        destination = self.folder / "migrated-maps"
        self.assertTrue(settings.settings.apply_cache_dir(destination, migrate=True))
        for map_id in cases:
            cache = reopened.for_map(map_id)
            self.assertEqual(cache.folder, destination.resolve() / "maps")
            self.assertTrue(cache.loaded)

    def test_map_page_wiki_mode(self):
        folder = self.folder / "maps"
        folder.mkdir()
        cache = WikiMapCache(folder)
        cache.image_path().write_bytes(make_png(4, 4))
        cache.data_path().write_text(json.dumps({
            "schema": 1,
            "revision": 16537,
            "fetched": "2026-12-12T00:00:00+00:00",
            "markers": {
                "Compounds": [[10, 20, {
                    "label": "Alice Farm",
                    "desc": "农场",
                    "article": "Alice Farm",
                }]],
                "Spawn_Points": [[30, 40], [50, 60]],
                "Rotjaw_Spawns": [[123, 456]],
                "Watch_Tower": [[390, 150]],
                "Hunting_Tower": [[110, 70]],
                "CC_Spawns": [[920, 360]],
                "Arsenals": [[450, 760]],
                "Easter_Eggs": [[130, 140]],
                "Event_Spawns": [[40, 170]],
                "DT_Spawns": [[70, 200, {"label": "路边营地", "desc": "在路口附近"}]],
                "RtH_Spawns": [[130, 160]],
            },
        }), encoding="utf-8")
        self.assertTrue(cache.load())

        prefs = Preferences(self.folder / "map-preferences.json")
        page = MapPage(prefs, maps=cache)

        def legend_row(group):
            return page.legend_rows[group]

        self.assertTrue(page.wiki)
        self.assertEqual(page.view.bounds, WIKI_BOUNDS)
        self.assertIn(("wiki", "Compounds:0"), page.markers)
        self.assertEqual(page.markers[("wiki", "Compounds:0")][0].pos().toTuple(), (340.92, 694.43))
        self.assertEqual(page.meta[("wiki", "Compounds:0")]["name"], "倾炬火葬场")
        self.assertEqual(page.markers[("wiki", "Compounds:11")][0].pos().toTuple(), (583.98, 399.32))
        self.assertEqual(page.meta[("wiki", "Compounds:11")]["name"], "爱丽丝农场")
        self.assertEqual(page.suggestions.rowCount(), 0)
        self.assertIs(page.view.map_background, cache.pixmap)
        self.assertEqual(page.legend.topLevelItemCount(), 14)
        self.assertFalse(hasattr(page, "event_legend"))
        self.assertEqual((legend_row("Compounds").text(0), legend_row("Compounds").text(1)), ("据点", "16"))
        self.assertEqual((legend_row("Boss_Lairs").text(0), legend_row("Boss_Lairs").text(1)), ("首领巢穴", "25"))
        self.assertEqual((legend_row("Spawn_Points").text(0), legend_row("Spawn_Points").text(1)), ("出生点", "26"))
        self.assertEqual((legend_row("Extraction_Points").text(0), legend_row("Extraction_Points").text(1)), ("撤离点", "15"))
        self.assertEqual((legend_row("Towers").text(0), legend_row("Towers").text(1)), ("塔楼", "17"))
        self.assertEqual((legend_row("Beetle_Spawns").text(0), legend_row("Beetle_Spawns").text(1)), ("甲虫巢穴", "7"))
        self.assertEqual((legend_row("Arsenals").text(0), legend_row("Arsenals").text(1)), ("军械库", "1"))
        self.assertEqual((legend_row("Easter_Eggs").text(0), legend_row("Easter_Eggs").text(1)), ("彩蛋", "1"))
        for ignored in ("Watch_Tower", "Hunting_Tower", "CC_Spawns",
                        "Event_Spawns", "DT_Spawns", "RtH_Spawns"):
            self.assertNotIn(ignored, page.legend_rows)
            self.assertFalse(any(key[1].startswith(ignored + ":") for key in page.markers))
        self.assertEqual((legend_row("Christmas_Crates").text(0), legend_row("Christmas_Crates").text(1)), ("圣诞货箱", "5"))
        self.assertEqual(legend_row("Christmas_Crates").checkState(0), Qt.CheckState.Unchecked)
        self.assertEqual(legend_row("Compounds").checkState(0), Qt.CheckState.Checked)
        self.assertEqual(legend_row("Spawn_Points").checkState(0), Qt.CheckState.Unchecked)
        self.assertFalse(page.markers[("wiki", "Spawn_Points:0")][0].isVisible())
        self.assertEqual((legend_row("Workbenches").text(0), legend_row("Workbenches").text(1)), ("工作台", "32"))
        self.assertEqual((legend_row("Supply_Points").text(0), legend_row("Supply_Points").text(1)), ("补给点", "22"))
        self.assertEqual((legend_row("Cash_Registers").text(0), legend_row("Cash_Registers").text(1)), ("收银机", "85"))
        self.assertEqual((legend_row("Rotjaw_Spawns").text(0), legend_row("Rotjaw_Spawns").text(1)), ("腐鳄", "20"))
        self.assertEqual((legend_row("Hellborn_Spawns").text(0), legend_row("Hellborn_Spawns").text(1)), ("地狱火", "5"))
        rotjaw_key = ("wiki", "Rotjaw_Spawns:0")
        hellborn_key = ("wiki", "Hellborn_Spawns:0")
        rotjaw = page.markers[rotjaw_key][0]
        hellborn = page.markers[hellborn_key][0]
        self.assertEqual(rotjaw.pos().toTuple(), (39.94, 455.27))
        self.assertEqual(hellborn.pos().toTuple(), (185.16, 440.62))
        self.assertNotEqual(rotjaw.shape_name, hellborn.shape_name)
        self.assertFalse(rotjaw.isVisible())
        self.assertFalse(hellborn.isVisible())
        legend_row("Rotjaw_Spawns").setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(rotjaw.isVisible())
        self.assertFalse(hellborn.isVisible())
        page.activate_marker(rotjaw_key)
        self.assertIn("Rotjaw（腐颚）", page.place_details.text())
        self.assertIn("beforethehunt.com/en/map/stillwater-bayou?layer=wildTarget", page.wiki_link.text())
        legend_row("Hellborn_Spawns").setCheckState(0, Qt.CheckState.Checked)
        legend_row("Rotjaw_Spawns").setCheckState(0, Qt.CheckState.Unchecked)
        self.assertFalse(rotjaw.isVisible())
        self.assertTrue(hellborn.isVisible())
        page.activate_marker(hellborn_key)
        self.assertIn("Hellborn · 候选刷新点", page.place_details.text())

        register_key = ("wiki", "Cash_Registers:0")
        register = page.markers[register_key][0]
        self.assertEqual(register.pos().toTuple(), (321.78, 686.72))
        self.assertFalse(register.isVisible())
        legend_row("Cash_Registers").setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(register.isVisible())
        self.addCleanup(page.close)
        page.resize(880, 620)
        page.show()
        self.app.processEvents()
        page.view.locate(register.pos())
        self.app.processEvents()
        QTest.mouseClick(page.view.viewport(), Qt.MouseButton.LeftButton, pos=page.view.mapFromScene(register.pos()))
        self.assertEqual(page.selected_key, register_key)
        self.assertIn("可能刷新点", page.place_details.text())
        self.assertIn("beforethehunt.com/en/map/stillwater-bayou?layer=cashRegister", page.wiki_link.text())
        legend_row("Cash_Registers").setCheckState(0, Qt.CheckState.Unchecked)

        arsenal_key = ("wiki", "Arsenals:0")
        arsenal = page.markers[arsenal_key][0]
        self.assertEqual(arsenal.pos().toTuple(), (760.0, 550.0))
        self.assertFalse(arsenal.isVisible())
        legend_row("Arsenals").setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(arsenal.isVisible())
        page.activate_marker(arsenal_key)
        self.assertEqual(page.selected_key, arsenal_key)
        self.assertIn("军械库", page.place_details.text())
        self.assertIn("Wiki 互动地图", page.wiki_link.text())
        toolbar = page.layout().itemAt(0).layout()
        self.assertIs(toolbar.itemAt(0).widget(), page.map_tabs)
        self.assertGreater(toolbar.indexOf(page.overlay_button), toolbar.indexOf(page.cache_button))
        self.assertEqual(page.cache_button.text(), "更新地图")
        self.assertIn("已缓存", page.cache_status.text())
        self.assertIn("来源与许可", page.cache_status.text())
        self.assertTrue(page.source_dialog.isHidden())
        self.assertTrue(page.cache_feedback.isHidden())
        page.cache_status.linkActivated.emit("details")
        self.assertFalse(page.source_dialog.isHidden())
        self.assertIn("Wiki 修订 16537 · 2026-12-12", page.cache_details.text())
        self.assertIn("CC BY-SA", page.cache_details.text())
        self.assertIn("Crytek", page.cache_details.text())
        self.assertIn("实际游玩与社区攻略整理", page.cache_details.text())
        self.assertIn("交叉核对参考 Before The Hunt", page.cache_details.text())
        self.assertIn("2.10.1.14", page.cache_details.text())
        page.cache_status.linkActivated.emit("details")
        self.assertTrue(page.source_dialog.isHidden())

        with patch.object(cache, "_get"):
            page.cache_button.click()
        self.assertFalse(page.cache_button.isEnabled())
        self.assertFalse(page.cache_feedback.isHidden())
        self.assertIn("正在读取", page.cache_feedback.text())
        with self.assertLogs(level="WARNING"):
            cache._fail("offline")
        self.assertTrue(page.cache_button.isEnabled())
        self.assertIn("offline", page.cache_feedback.text())
        self.assertFalse(page.cache_status.isHidden())

        page.search.setText("爱丽丝")
        self.assertEqual(page.suggestions.rowCount(), 1)
        page.activate_suggestion(page.suggestions.index(0, 0))
        self.assertIn("爱丽丝农场", page.place_details.text())
        self.assertIn("Alice Farm", page.place_details.text())
        self.assertIn("beforethehunt.com/en/map/stillwater-bayou", page.wiki_link.text())

        legend_row("Compounds").setCheckState(0, Qt.CheckState.Unchecked)
        self.assertFalse(page.markers[("wiki", "Compounds:0")][0].isVisible())
        self.assertEqual(page.suggestions.rowCount(), 0)
        self.assertIsNone(page.selected_key)
        legend_row("Compounds").setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(page.markers[("wiki", "Compounds:0")][0].isVisible())
        self.assertEqual(page.suggestions.rowCount(), 1)

        page.search.setText("出生点")
        self.assertEqual(page.suggestions.rowCount(), 0)
        with patch.object(prefs, "save", return_value=False):
            legend_row("Spawn_Points").setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(legend_row("Spawn_Points").checkState(0), Qt.CheckState.Unchecked)
        legend_row("Spawn_Points").setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(page.suggestions.rowCount(), 26)
        legend_row("Spawn_Points").setCheckState(0, Qt.CheckState.Unchecked)
        self.assertEqual(page.suggestions.rowCount(), 0)
        legend_row("Spawn_Points").setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(page.suggestions.rowCount(), 26)
        page.activate_marker(("wiki", "Compounds:0"))
        self.assertIn("倾炬火葬场", page.place_details.text())

        self.assertFalse(page.first_category.isHidden())
        self.assertTrue(page.new_category_button.isHidden())
        self.assertTrue(page.add.isHidden())
        self.assertTrue(page.marker_actions.isHidden())
        category = prefs.add_category("我的图注", shape="star", color=MARKER_COLORS[9], scale=1.5)
        self.assertTrue(page.first_category.isHidden())
        self.assertFalse(page.new_category_button.isHidden())
        self.assertFalse(page.add.isHidden())
        marker = prefs.add_marker(category.id, "我的观察点", 500, 500, "stillwater", reveal=True)
        marker_key = ("marker", marker.id)
        self.assertIn(marker_key, page.markers)
        self.assertEqual(page.markers[marker_key][0].shape_name, "star")
        self.assertAlmostEqual(page.markers[marker_key][0].size, 12 * 1.5)
        self.assertEqual(page.category_rows[category.id].text(0), "我的图注")
        self.assertEqual(page.category_rows[category.id].text(1), "1")
        self.assertEqual(page.category_rows[category.id].checkState(0), Qt.CheckState.Checked)
        page.search.setText("我的观察点")
        self.assertEqual(page.suggestions.rowCount(), 1)
        page.activate_suggestion(page.suggestions.index(0, 0))
        self.assertEqual(page.selected_marker(), marker)
        self.assertTrue(page.rename.isEnabled())

        legend_row("Cash_Registers").setCheckState(0, Qt.CheckState.Checked)
        legend_row("Compounds").setCheckState(0, Qt.CheckState.Unchecked)

        reopened = MapPage(Preferences(prefs.path), maps=cache)
        self.addCleanup(reopened.close)
        self.assertFalse(reopened.markers[("wiki", "Compounds:0")][0].isVisible())
        self.assertTrue(reopened.markers[("wiki", "Spawn_Points:0")][0].isVisible())
        self.assertTrue(reopened.markers[register_key][0].isVisible())
        self.assertFalse(reopened.markers[rotjaw_key][0].isVisible())
        self.assertTrue(reopened.markers[hellborn_key][0].isVisible())
        self.assertFalse(reopened.markers[("wiki", "Supply_Points:0")][0].isVisible())
        self.assertTrue(reopened.markers[arsenal_key][0].isVisible())
        self.assertFalse(reopened.markers[("wiki", "Easter_Eggs:0")][0].isVisible())
        self.assertFalse(hasattr(reopened, "event_legend"))
        self.assertTrue(reopened.markers[marker_key][0].isVisible())
        self.assertEqual(reopened.preferences.markers, prefs.markers)
        self.assertEqual(reopened.preferences.marker_categories, prefs.marker_categories)

        page.cache_status.linkActivated.emit("details")
        self.assertTrue(page.select_map("lawson"))
        self.assertFalse(page.cache_button.isHidden())
        self.assertEqual(page.cache_button.text(), "缓存地图")
        self.assertIn("未缓存", page.cache_status.text())
        self.assertTrue(page.source_dialog.isHidden())
        self.assertTrue(page.cache_feedback.isHidden())
        self.assertTrue(page.select_map("stillwater"))
        self.assertFalse(page.cache_button.isHidden())
        self.assertFalse(page.cache_status.isHidden())
        self.assertTrue(page.source_dialog.isHidden())
        cache.set_folder(self.folder / "empty-map-cache")
        self.assertEqual(page.cache_button.text(), "缓存地图")
        self.assertIn("未缓存", page.cache_status.text())
        self.assertTrue(page.cache_feedback.isHidden())

        plain = MapPage(Preferences(self.folder / "plain-preferences.json"))
        self.assertFalse(plain.wiki)
        self.assertEqual(plain.view.bounds, MAP_BOUNDS)
        self.assertEqual(len(plain.markers), 16)
        self.assertTrue(plain.legend.isHidden())
        self.assertIsNone(plain.cache_button)

    def test_christmas_crate_layer_is_local_and_optional(self):
        self.enterContext(patch("raven.wiki_map.load_reference_points", return_value=("", {})))
        map_ids = ("stillwater", "lawson", "desalle", "mammon")
        expected = {}
        for map_id in map_ids:
            with self.subTest(map=map_id):
                points = load_local_points(map_id)
                self.assertEqual(set(points), {"Christmas_Crates"})
                entries = points["Christmas_Crates"]
                self.assertEqual(len(entries), 5)
                self.assertTrue(all(0 <= entry[0] <= 1000 and 0 <= entry[1] <= 1000
                                    for entry in entries))
                expected[map_id] = [(entry[0], entry[1]) for entry in entries]
        self.assertEqual(expected["stillwater"][0], (364.02, 64.73))
        self.assertEqual(load_local_points("unknown"), {})

        prefs = Preferences(self.folder / "crate-preferences.json")
        folder = prefs.cache_root / "maps"
        folder.mkdir(parents=True)
        for map_id in map_ids:
            (folder / f"{map_id}-map.png").write_bytes(make_png())
            (folder / f"{map_id}.json").write_text(json.dumps({
                "schema": 1,
                "map_id": map_id,
                "revision": 1,
                "markers": {},
            }), encoding="utf-8")
        maps = WikiMapCache(folder)
        page = MapPage(prefs, maps=maps)
        self.addCleanup(page.close)
        self.assertEqual(prefs.options["map_layers"], ["Compounds"])

        for map_id in map_ids:
            with self.subTest(map=map_id):
                self.assertTrue(page.select_map(map_id))
                self.assertTrue(page.wiki)
                self.assertEqual(set(page.legend_rows), {"Christmas_Crates"})
                self.assertFalse(page.maps.primary_groups)
                self.assertIn("底图已缓存", page.cache_status.text())
                self.assertIn("无 Wiki 点位", page.cache_details.text())
                row = page.legend_rows["Christmas_Crates"]
                self.assertEqual((row.text(0), row.text(1)), ("圣诞货箱", "5"))
                self.assertEqual(row.checkState(0), Qt.CheckState.Unchecked)
                keys = [("wiki", f"Christmas_Crates:{index}") for index in range(5)]
                self.assertEqual([page.markers[key][0].pos().toTuple() for key in keys],
                                 expected[map_id])
                self.assertTrue(all(not page.markers[key][0].isVisible() for key in keys))
                row.setCheckState(0, Qt.CheckState.Checked)
                self.assertTrue(all(page.markers[key][0].isVisible() for key in keys))
                page.activate_marker(keys[0])
                self.assertEqual(page.selected_key, keys[0])
                self.assertNotIn("Before The Hunt", page.wiki_link.text())
                self.assertIn("Wiki 互动地图", page.wiki_link.text())
                row.setCheckState(0, Qt.CheckState.Unchecked)
                self.assertTrue(all(not page.markers[key][0].isVisible() for key in keys))
                self.assertEqual(prefs.options["map_layers"], ["Compounds"])

    def test_all_maps_share_unified_legend_layers(self):
        self.enterContext(patch("raven.wiki_map.load_reference_points", return_value=("", {})))
        prefs = Preferences(self.folder / "unified-legend-preferences.json")
        folder = self.folder / "unified-map-cache"
        folder.mkdir(parents=True)
        marker_fixture = {
            "Compounds": [[10, 20, {"label": "Wiki Compound"}]],
            "Spawn_Points": [[30, 40], [50, 60]],
            "Rotjaw_Spawns": [[123, 456]],
            "Watch_Tower": [[390, 150]],
            "Hunting_Tower": [[110, 70]],
            "CC_Spawns": [[920, 360]],
            "Arsenals": [[450, 760]],
            "Brute_Spawns": [[460, 770]],
            "Easter_Eggs": [[470, 780]],
            "Event_Spawns": [[40, 170]],
            "DT_Spawns": [[70, 200, {"label": "路边营地", "desc": "在路口附近"}]],
            "RtH_Spawns": [[130, 160]],
        }
        for map_id in ("stillwater", "lawson", "desalle", "mammon"):
            (folder / f"{map_id}-map.png").write_bytes(make_png(4, 4))
            (folder / f"{map_id}.json").write_text(json.dumps({
                "schema": 1,
                "map_id": map_id,
                "revision": 1,
                "markers": marker_fixture,
            }, ensure_ascii=False), encoding="utf-8")
        maps = WikiMapCache(folder)
        page = MapPage(prefs, maps=maps)
        self.addCleanup(page.close)
        for map_id in ("stillwater", "lawson", "desalle", "mammon"):
            with self.subTest(map=map_id):
                self.assertTrue(page.select_map(map_id))
                rows = page.legend_rows
                self.assertTrue(page.wiki)
                self.assertEqual((rows["Compounds"].text(0), rows["Compounds"].text(1)), ("据点", "1"))
                self.assertEqual((rows["Spawn_Points"].text(0), rows["Spawn_Points"].text(1)), ("出生点", "2"))
                self.assertEqual((rows["Towers"].text(0), rows["Towers"].text(1)), ("塔楼", "2"))
                self.assertEqual((rows["Christmas_Crates"].text(0), rows["Christmas_Crates"].text(1)), ("圣诞货箱", "5"))
                self.assertEqual((rows["Arsenals"].text(0), rows["Arsenals"].text(1)), ("军械库", "1"))
                self.assertEqual((rows["Brute_Spawns"].text(0), rows["Brute_Spawns"].text(1)), ("蛮兽刷新点", "1"))
                self.assertEqual((rows["Easter_Eggs"].text(0), rows["Easter_Eggs"].text(1)), ("彩蛋", "1"))
                self.assertFalse(hasattr(page, "event_legend"))
                for ignored in ("Watch_Tower", "Hunting_Tower", "CC_Spawns",
                                "Event_Spawns", "DT_Spawns", "RtH_Spawns"):
                    self.assertNotIn(ignored, rows)
                    self.assertFalse(any(key[1].startswith(ignored + ":") for key in page.markers))
                self.assertIn("Towers", {meta["group"] for meta in page.meta.values()})

    def test_retired_map_selection_falls_back_to_stillwater(self):
        path = self.folder / "legacy-map-preferences.json"
        path.write_text(json.dumps({
            "options": {"map_id": "ashwater"},
            "pins": [{"id": "old-pin", "name": "Old pin", "x": 100, "y": 200}],
        }), encoding="utf-8")
        prefs = Preferences(path)
        page = MapPage(prefs)
        self.addCleanup(page.close)
        self.assertEqual(page.map_tabs.count(), 4)
        self.assertEqual(page.map_ids(), ("stillwater", "lawson", "desalle", "mammon"))
        self.assertNotIn("ashwater", page.map_ids())
        self.assertEqual(page.current_map_id(), "stillwater")
        self.assertEqual(prefs.options["map_id"], "stillwater")
        self.assertNotIn(("marker", "old-pin"), page.markers)
        self.assertTrue(prefs.save())
        reopened = Preferences(path)
        self.assertEqual(reopened.markers["old-pin"].map_id, "ashwater")
        self.assertEqual(len(reopened.marker_categories), 1)
        self.assertEqual(next(iter(reopened.marker_categories.values())).name, "个人标记")

    def test_map_tabs_show_cache_state_and_persist_selection(self):
        path = self.folder / "map-tabs-preferences.json"
        prefs = Preferences(path)
        folder = self.folder / "map-tabs-cache"
        folder.mkdir(parents=True)

        def write_cache(map_id):
            (folder / f"{map_id}-map.png").write_bytes(make_png())
            (folder / f"{map_id}.json").write_text(json.dumps({
                "schema": 1, "map_id": map_id, "revision": 1, "markers": {},
            }), encoding="utf-8")

        write_cache("stillwater")
        maps = WikiMapCache(folder)
        page = MapPage(prefs, maps=maps)
        self.addCleanup(page.close)
        tabs = page.map_tabs
        self.assertIsInstance(tabs, SegmentedTabBar)
        self.assertEqual(tabs.accessibleName(), "选择地图")
        self.assertEqual(
            [tabs.tabText(index) for index in range(tabs.count())],
            ["静水河口", "劳森三角洲", "德萨莱", "玛门峡谷"],
        )
        self.assertEqual(
            [tabs.tabData(index) for index in range(tabs.count())],
            ["stillwater", "lawson", "desalle", "mammon"],
        )
        self.assertEqual(page.current_map_id(), "stillwater")
        self.assertTrue(page.map_cached("stillwater"))
        self.assertFalse(page.map_cached("lawson"))
        self.assertIn("已缓存", tabs.tabToolTip(0))
        self.assertIn("未缓存", tabs.tabToolTip(1))
        self.assertTrue(all(tabs.tabIcon(index).isNull() for index in range(tabs.count())))

        page.resize(620, 600)
        page.show()
        self.app.processEvents()
        self.assertEqual(page.width(), 620)
        self.assertTrue(tabs.rect().contains(tabs.tabRect(tabs.count() - 1)))
        self.assertLess(tabs.geometry().right(), page.cache_button.geometry().left())
        self.assertLessEqual(abs(tabs.geometry().center().y() - page.cache_button.geometry().center().y()), 1)
        tabs.set_animations_enabled(True)
        start = tabs.indicator_rect()
        QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=tabs.tabRect(1).center())
        self.assertEqual(page.current_map_id(), "lawson")
        self.assertEqual(prefs.options["map_id"], "lawson")
        self.assertTrue(tabs.is_animating())
        QTest.qWait(80)
        self.assertGreater(tabs.indicator_rect().width(), start.width())
        prefs.set_option("map_id", "desalle")
        self.assertEqual(tabs.currentIndex(), 2)
        self.assertEqual(page.current_map_id(), "desalle")
        self.assertFalse(tabs.is_animating())
        self.assertTrue(page.select_map("stillwater"))
        self.assertEqual(tabs.currentIndex(), 0)
        self.assertFalse(page.select_map("ashwater"))
        self.assertEqual(tabs.currentIndex(), 0)

        write_cache("lawson")
        maps.set_folder(folder)
        self.assertTrue(page.map_cached("lawson"))
        self.assertIn("已缓存", tabs.tabToolTip(1))
        self.assertIn("未缓存", tabs.tabToolTip(2))

        prefs.set_option("theme", "atlas")
        self.assertEqual(tabs.indicator_color().name(), PALETTES["atlas"].accent)

        self.assertTrue(page.select_map("lawson"))
        self.assertEqual(prefs.options["map_id"], "lawson")

        reopened = MapPage(Preferences(path), maps=maps)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.map_tabs.currentIndex(), 1)
        self.assertEqual(reopened.current_map_id(), "lawson")
        self.assertTrue(reopened.wiki)

    def test_map_search_shows_scrollable_suggestions_only_while_searching(self):
        prefs = Preferences(self.folder / "suggestion-preferences.json")
        category = prefs.add_category("Lookup")
        for index in range(8):
            prefs.add_marker(category.id, f"Lookup Point {index}", 100 + index * 30, 200, "stillwater")
        page = MapPage(prefs)
        self.addCleanup(page.close)
        page.resize(880, 620)
        page.show()
        page.activateWindow()
        page.search.setFocus()
        self.app.processEvents()

        popup = page.completer.popup()
        self.assertFalse(popup.isVisible())
        QTest.keyClicks(page.search, "look")
        self.app.processEvents()
        self.assertTrue(popup.isVisible())
        self.assertEqual(page.suggestions.rowCount(), 8)
        self.assertGreater(popup.verticalScrollBar().maximum(), 0)
        self.assertIsNone(page.selected_marker())
        QTest.keyClick(popup, Qt.Key.Key_Down)
        QTest.keyClick(popup, Qt.Key.Key_Return)
        self.assertFalse(popup.isVisible())
        self.assertEqual(page.selected_marker().name, "Lookup Point 1")

        QTest.keyClicks(page.search, "up")
        self.assertTrue(popup.isVisible())
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        self.assertFalse(popup.isVisible())
        QTest.keyClicks(page.search, " ")
        self.assertTrue(popup.isVisible())
        third = popup.model().index(2, 0)
        QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, pos=popup.visualRect(third).center())
        self.assertFalse(popup.isVisible())
        self.assertEqual(page.selected_marker().name, "Lookup Point 2")

        page.search.setText("zzzz")
        self.assertFalse(popup.isVisible())
        self.assertIn("未找到匹配", page.hint.text())
        page.search.clear()
        self.assertEqual(page.suggestions.rowCount(), 0)
        self.assertFalse(popup.isVisible())

    def test_custom_marker_shapes_have_geometry(self):
        for shape in MARKER_SHAPES:
            path = shape_path(shape, 12)
            bounds = path.boundingRect()
            self.assertFalse(path.isEmpty(), shape)
            self.assertGreater(bounds.width(), 8, shape)
            self.assertGreater(bounds.height(), 8, shape)
            self.assertLessEqual(bounds.width(), 12.01, shape)
            self.assertLessEqual(bounds.height(), 12.01, shape)

    def test_category_dialog_values_and_preview(self):
        dialog = CategoryDialog(None, "新建图注", suggested_name="个人标记1")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.values(), ("", "diamond", DEFAULT_MARKER_COLOR, 1.0))
        self.assertEqual(dialog.name.placeholderText(), "留空则为「个人标记1」")
        self.assertFalse(dialog.preview.pixmap().isNull())
        dialog.name.setText("  观察  ")
        dialog.set_shape("pentagon")
        dialog.set_color(MARKER_COLORS[7])
        dialog.set_scale(180)
        self.assertEqual(dialog.values(), ("观察", "pentagon", MARKER_COLORS[7], 1.8))
        self.assertEqual(dialog.scale_label.text(), "1.8×")
        dialog.set_scale(999)
        self.assertEqual(dialog.values()[3], 2.0)
        dialog.set_scale(0)
        self.assertEqual(dialog.values()[3], 0.5)
        existing = MarkerCategory("cat", "旧图注", "star", MARKER_COLORS[2], 1.4)
        edit = CategoryDialog(None, "编辑图注", category=existing)
        self.addCleanup(edit.deleteLater)
        self.assertEqual(edit.values(), ("旧图注", "star", MARKER_COLORS[2], 1.4))
        self.assertEqual(edit.size_slider.value(), 140)
        self.assertEqual(edit.name.placeholderText(), "图注名称")

    def test_custom_marker_categories_crud_naming_and_persistence(self):
        path = self.folder / "marker-preferences.json"
        prefs = Preferences(path)
        first = prefs.add_category("")
        self.assertIsNotNone(first)
        self.assertEqual(first.name, "个人标记1")
        self.assertEqual(first.shape, "diamond")
        self.assertEqual(first.color, DEFAULT_MARKER_COLOR)
        self.assertEqual(first.scale, 1.0)
        self.assertIn(custom_layer_key(first.id), prefs.options["map_layers"])
        second = prefs.add_category("", shape="star", color=MARKER_COLORS[3], scale=9)
        self.assertEqual(second.name, "个人标记2")
        self.assertEqual(second.scale, 2.0)
        self.assertEqual(second.shape, "star")
        self.assertEqual(second.color, MARKER_COLORS[3])
        third = prefs.add_category("  ", shape="bogus", color="#000000", scale=0.1)
        self.assertEqual(third.name, "个人标记3")
        self.assertEqual(third.shape, "diamond")
        self.assertEqual(third.color, DEFAULT_MARKER_COLOR)
        self.assertEqual(third.scale, 0.5)
        self.assertTrue(prefs.remove_category(first.id))
        self.assertNotIn(custom_layer_key(first.id), prefs.options["map_layers"])
        reused = prefs.add_category("")
        self.assertEqual(reused.name, "个人标记1")
        fourth = prefs.add_category("伏击点")
        self.assertTrue(prefs.update_category(fourth.id, name="", shape="fan",
                                              color=MARKER_COLORS[-1], scale=1.34))
        updated = prefs.marker_categories[fourth.id]
        self.assertEqual(updated.name, "个人标记4")
        self.assertEqual(updated.shape, "fan")
        self.assertEqual(updated.color, MARKER_COLORS[-1])
        self.assertEqual(updated.scale, 1.34)

        marker = prefs.add_marker(second.id, "", 100, 200, "stillwater")
        self.assertIsNotNone(marker)
        self.assertEqual(marker.name, "个人标记1")
        self.assertIsNone(prefs.add_marker("missing", "x", 0, 0))
        self.assertIsNone(prefs.add_marker(second.id, "x", float("nan"), 0))
        self.assertIsNone(prefs.add_marker(second.id, "x", 0, 0, ""))
        second_marker = prefs.add_marker(second.id, "点位", 300, 400, "lawson")
        self.assertTrue(prefs.rename_marker(second_marker.id, ""))
        self.assertEqual(prefs.markers[second_marker.id].name, "个人标记2")
        self.assertTrue(prefs.rename_marker(marker.id, "观察"))
        self.assertEqual(prefs.markers[marker.id].name, "观察")
        self.assertFalse(prefs.rename_marker("missing", "x"))
        third_marker = prefs.add_marker(third.id, "T", 10, 10, "stillwater")
        self.assertEqual(prefs.category_marker_count(second.id), 2)
        self.assertTrue(prefs.remove_category(second.id))
        self.assertNotIn(marker.id, prefs.markers)
        self.assertNotIn(second_marker.id, prefs.markers)
        self.assertNotIn(custom_layer_key(second.id), prefs.options["map_layers"])
        self.assertEqual(prefs.category_marker_count(third.id), 1)
        self.assertTrue(prefs.remove_markers([third_marker.id]))
        self.assertEqual(len(prefs.markers), 0)
        self.assertTrue(prefs.remove_markers(["missing"]))
        layers_before = list(prefs.options["map_layers"])
        with patch.object(prefs, "save", return_value=False):
            self.assertIsNone(prefs.add_category("失败"))
        self.assertNotIn("失败", [category.name for category in prefs.marker_categories.values()])
        self.assertEqual(prefs.options["map_layers"], layers_before)
        self.assertTrue(prefs.set_option("marker_opacity", 0.45))
        reopened = Preferences(path)
        self.assertEqual(reopened.marker_categories, prefs.marker_categories)
        self.assertEqual(reopened.markers, prefs.markers)
        self.assertEqual(reopened.options["marker_opacity"], 0.45)
        self.assertEqual(len(reopened.marker_categories), 3)

        clamped = self.folder / "opacity-clamp.json"
        clamped.write_text(json.dumps({"options": {"marker_opacity": 5.0}}), encoding="utf-8")
        self.assertEqual(Preferences(clamped).options["marker_opacity"], 1.0)
        clamped.write_text(json.dumps({"options": {"marker_opacity": 0.01}}), encoding="utf-8")
        self.assertEqual(Preferences(clamped).options["marker_opacity"], 0.1)

    def test_custom_marker_validation_and_legacy_migration(self):
        path = self.folder / "legacy-pins.json"
        path.write_text(json.dumps({
            "options": {"map_layers": ["Compounds", "personal"]},
            "pins": [
                {"id": "keep", "name": "老标记", "x": 10, "y": 20, "map_id": "lawson"},
                {"id": "legacy-map", "name": "旧图", "x": 1, "y": 2},
                {"id": "bad", "name": "", "x": 1, "y": 2},
            ],
        }), encoding="utf-8")
        prefs = Preferences(path)
        self.assertEqual(len(prefs.marker_categories), 1)
        category = next(iter(prefs.marker_categories.values()))
        self.assertEqual(category.name, "个人标记")
        self.assertEqual(set(prefs.markers), {"keep", "legacy-map"})
        self.assertEqual(prefs.markers["keep"].category_id, category.id)
        self.assertEqual(prefs.markers["keep"].x, 10)
        self.assertEqual(prefs.markers["keep"].map_id, "lawson")
        self.assertEqual(prefs.markers["legacy-map"].map_id, "ashwater")
        self.assertIn(custom_layer_key(category.id), prefs.options["map_layers"])
        self.assertNotIn("personal", prefs.options["map_layers"])
        self.assertTrue(prefs.save())
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("pins", saved)
        self.assertIn("marker_categories", saved)
        self.assertIn("markers", saved)

        bad = self.folder / "invalid-markers.json"
        bad.write_text(json.dumps({
            "marker_categories": [
                {"id": "c1", "name": "", "shape": "star", "color": MARKER_COLORS[2], "scale": 0.2},
                {"id": "c2", "name": "  坏颜色  ", "shape": "hexagon", "color": "#123456", "scale": 3},
                {"id": "c1", "name": "重复", "shape": "fan", "color": MARKER_COLORS[0], "scale": 1},
                {"name": "缺少 id"},
            ],
            "markers": [
                {"id": "m1", "category_id": "c1", "name": "", "x": 1, "y": 2, "map_id": "stillwater"},
                {"id": "m2", "category_id": "missing", "name": "孤儿", "x": 1, "y": 2},
                {"id": "m3", "category_id": "c1", "name": "Bad", "x": "1", "y": 2},
                {"id": "m4", "category_id": "c2", "name": "五边形" * 20, "x": -5.5, "y": 9, "map_id": "desalle"},
            ],
            "options": {"map_layers": ["personal"]},
        }), encoding="utf-8")
        prefs = Preferences(bad)
        self.assertEqual(set(prefs.marker_categories), {"c1", "c2"})
        self.assertEqual(prefs.marker_categories["c1"].name, "个人标记1")
        self.assertEqual(prefs.marker_categories["c1"].scale, 0.5)
        self.assertEqual(prefs.marker_categories["c2"].name, "坏颜色")
        self.assertEqual(prefs.marker_categories["c2"].color, DEFAULT_MARKER_COLOR)
        self.assertEqual(prefs.marker_categories["c2"].scale, 2.0)
        self.assertEqual(set(prefs.markers), {"m1", "m4"})
        self.assertEqual(prefs.markers["m1"].name, "个人标记1")
        self.assertEqual(prefs.markers["m4"].name, ("五边形" * 20)[:48])
        self.assertEqual(prefs.markers["m4"].x, -5.5)
        self.assertNotIn("personal", prefs.options["map_layers"])

    def test_map_tools_layout_selection_and_layer_scope(self):
        folder = self.folder / "map-tools"
        folder.mkdir()
        (folder / "stillwater-map.png").write_bytes(make_png())
        (folder / "stillwater.json").write_text(json.dumps({
            "schema": 1, "map_id": "stillwater", "revision": 1,
            "markers": {"Compounds": [[450, 350, {"label": "Alice Farm"}]]},
        }), encoding="utf-8")
        prefs = Preferences(folder / "prefs.json")
        for index in range(8):
            category = prefs.add_category(f"路线{index}")
        marker = prefs.add_marker(category.id, "集合点", 500, 500, "stillwater")
        prefs.set_option("map_layers", [*prefs.options["map_layers"], "OtherMap"])
        window = ReferenceWindow(load_cards(), prefs, maps=WikiMapCache(folder), hunt_only=True)
        self.addCleanup(window.close)
        page = window.map_page
        window.tabs.setCurrentWidget(page)
        window.show()
        kept = set(prefs.options["map_layers"]) - set(page.legend_rows)
        self.assertIn(custom_layer_key(category.id), kept)
        self.assertIn("OtherMap", kept)
        for action, expected in zip(page.layer_menu.actions(), [set(page.legend_rows), set(), {"Compounds"}]):
            action.trigger()
            self.assertEqual(set(prefs.options["map_layers"]), expected | kept)
            self.assertEqual(page.legend_title.text(), f"已显示 {len(expected)} / {len(page.legend_rows)}")
        for theme, size in (("copper", (660, 480)), ("atlas", (900, 620)), ("signal", (1120, 740))):
            with self.subTest(theme=theme):
                prefs.set_option("theme", theme)
                window.setStyleSheet(stylesheet(theme))
                window.resize(*size)
                page.tool_tabs.setCurrentIndex(0)
                self.app.processEvents()
                self.assertEqual(window.size().toTuple(), size)
                self.assertTrue(page.map_tabs.rect().contains(page.map_tabs.tabRect(3)))
                self.assertEqual(bool(page.cache_button.text()), size[0] > 660)
                self.assertTrue(page.hint.isHidden())
                self.assertTrue(page.legend.isVisible())
                self.assertEqual(page.view.geometry().bottomRight() -
                                 page.view_buttons["info"].geometry().bottomRight(), QPoint(12, 12))
                page.activate_marker(("marker", marker.id))
                QTest.qWait(220)
                tree = page.categories
                self.assertTrue(tree.isVisible())
                self.assertTrue(tree.viewport().rect().contains(tree.visualItemRect(tree.currentItem())))
                for control in (page.search, page.add, page.remove, page.opacity, page.cache_status):
                    self.assertTrue(control.isVisible())
                    self.assertTrue(page.panel.rect().contains(control.mapTo(page.panel, control.rect().bottomRight())))
                width = page.view.width()
                zoom = page.view.transform().m11()
                scroll = tree.verticalScrollBar().value()
                with patch("raven.map_page.system_animations_enabled", return_value=False):
                    page.tools_toggle.click()
                    self.app.processEvents()
                    self.assertGreater(page.view.width(), width)
                    page.tools_toggle.click()
                    self.app.processEvents()
                self.assertEqual(page.view.width(), width)
                self.assertEqual(page.view.transform().m11(), zoom)
                self.assertEqual(page.selected_marker(), marker)
                self.assertEqual(tree.verticalScrollBar().value(), scroll)
                page.clear_marker_selection()

    def test_category_menu_button_fits_viewport_with_and_without_scrollbar(self):
        prefs = Preferences(self.folder / "marker-focus.json")
        page = MapPage(prefs, maps=WikiMapCache(self.folder))
        self.addCleanup(page.close)
        page.setStyleSheet(stylesheet("copper"))
        page.resize(900, 620)
        page.show()
        page.tool_tabs.setCurrentIndex(1)
        tree = page.categories
        for count in range(1, 21):
            prefs.add_category(f"图注{count}")
            if count not in (1, 5, 20):
                continue
            with self.subTest(count=count):
                self.app.processEvents()
                button = tree.itemWidget(tree.topLevelItem(0), 2)
                button.setFocus()
                self.app.processEvents()
                self.assertEqual(tree.verticalScrollBar().isVisible(), count == 20)
                self.assertTrue(tree.viewport().rect().contains(button.geometry()))
                self.assertEqual(button.size().toTuple(), (30, 34))
                self.assertGreaterEqual(tree.width() - tree.viewport().width(), 4)
                row = tree.topLevelItem(0)
                row.setText(1, "128")
                page.size_count_column(tree)
                self.assertGreaterEqual(tree.columnWidth(1), tree.fontMetrics().horizontalAdvance("128") + 16)

    def test_custom_marker_page_ui_selection_opacity_and_gestures(self):
        prefs = Preferences(self.folder / "marker-ui-preferences.json")
        category = prefs.add_category("箱子", shape="hexagon", color=MARKER_COLORS[4], scale=1.2)
        other = prefs.add_category("伏击", shape="fan", color=MARKER_COLORS[5])
        first = prefs.add_marker(category.id, "甲", 100, 100, "stillwater")
        second = prefs.add_marker(category.id, "乙", 200, 200, "stillwater")
        third = prefs.add_marker(other.id, "丙", 300, 300, "stillwater")
        folder = self.folder / "marker-ui-cache"
        folder.mkdir(parents=True)
        (folder / "stillwater-map.png").write_bytes(make_png())
        (folder / "stillwater.json").write_text(json.dumps({
            "schema": 1, "map_id": "stillwater", "revision": 1, "markers": {},
        }), encoding="utf-8")
        maps = WikiMapCache(folder)
        page = MapPage(prefs, maps=maps)
        self.addCleanup(page.close)
        page.resize(900, 620)
        page.show()
        self.app.processEvents()
        self.assertTrue(page.wiki)
        self.assertEqual(page.category_rows[category.id].text(0), "箱子")
        self.assertEqual(page.category_rows[category.id].text(1), "2")
        self.assertEqual(page.category_rows[other.id].text(0), "伏击")
        self.assertEqual(page.category_rows[other.id].text(1), "1")
        self.assertEqual(page.category_rows[category.id].checkState(0), Qt.CheckState.Checked)
        self.assertEqual(page.active_category(), category)
        first_key = ("marker", first.id)
        second_key = ("marker", second.id)
        third_key = ("marker", third.id)
        first_item = page.markers[first_key][0]
        self.assertEqual(first_item.shape_name, "hexagon")
        self.assertAlmostEqual(first_item.size, 12 * 1.2)
        self.assertEqual(first_item.opacity(), 1.0)
        self.assertTrue(first_item.isVisible())

        page.category_rows[category.id].setCheckState(0, Qt.CheckState.Unchecked)
        self.assertFalse(first_item.isVisible())
        self.assertTrue(page.markers[third_key][0].isVisible())
        self.assertNotIn(custom_layer_key(category.id), prefs.options["map_layers"])
        page.category_rows[category.id].setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(first_item.isVisible())

        self.assertEqual(page.category_count.text(), "2 个分类")
        more = page.categories.itemWidget(page.category_rows[other.id], 2)
        with patch.object(page.category_menu, "popup") as popup:
            more.click()
            popup.assert_called_once()
        self.assertEqual(page.active_category_id, other.id)
        with patch.object(page.category_menu, "popup") as popup:
            page.category_context_menu(page.categories.visualItemRect(page.category_rows[category.id]).center())
            popup.assert_called_once()
        self.assertEqual(page.active_category_id, category.id)

        page.activate_marker(first_key)
        self.assertEqual(page.selected_keys, {first_key})
        self.assertFalse(page.marker_actions.isHidden())
        self.assertFalse(page.rename.isHidden())
        self.assertTrue(page.rename.isEnabled())
        self.assertTrue(page.remove.isEnabled())
        page.toggle_marker(second_key)
        self.assertEqual(page.selected_keys, {first_key, second_key})
        self.assertEqual(page.selected_key, second_key)
        self.assertFalse(page.rename.isEnabled())
        self.assertTrue(page.remove.isEnabled())
        self.assertEqual(page.place_details.text(), "已选中 2 个标记")
        self.assertTrue(page.place_details.isHidden())
        self.assertTrue(page.rename.isHidden())
        self.assertEqual(page.selection_count.text(), "已选中 2 个标记")
        page.toggle_marker(first_key)
        self.assertEqual(page.selected_keys, {second_key})
        self.assertTrue(page.rename.isEnabled())
        page.select_area(QRectF(0, 0, 250, 250))
        self.assertEqual(page.selected_keys, {first_key, second_key})
        self.assertIsNone(page.selected_key)
        page.select_area(QRectF(290, 290, 20, 20))
        self.assertEqual(page.selected_keys, {third_key})
        self.assertEqual(page.selected_key, third_key)
        self.assertEqual(page.tool_tabs.currentIndex(), 1)
        self.assertEqual(page.active_category_id, other.id)
        self.assertEqual(page.selection_count.text(), "丙 · 伏击")
        page.tool_tabs.setCurrentIndex(0)
        page.refresh_results()
        self.assertEqual(page.tool_tabs.currentIndex(), 0)
        page.activate_marker(third_key)
        self.assertEqual(page.tool_tabs.currentIndex(), 1)
        page.clear_marker_selection()
        self.assertEqual(page.tool_tabs.currentIndex(), 1)
        page.categories.setCurrentItem(page.category_rows[category.id])
        self.assertEqual(page.selected_keys, set())
        self.assertFalse(page.remove.isEnabled())
        page.action_animation.setCurrentTime(page.action_animation.duration())
        self.assertTrue(page.marker_actions.isHidden())

        page.add_marker_at(QPointF(400, 400))
        added = [marker for marker in prefs.markers.values() if marker.name == "个人标记1"]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0].category_id, category.id)
        added_key = ("marker", added[0].id)
        self.assertIn(added_key, page.markers)
        page.activate_marker(added_key)
        with patch("raven.map_page.get_text", return_value=("改名", True)):
            page.rename_marker()
        self.assertEqual(prefs.markers[added[0].id].name, "改名")
        page.add_marker_at(QPointF(450, 450))
        auto_named = [marker for marker in prefs.markers.values()
                      if marker.category_id == category.id and marker.name == "个人标记1"]
        self.assertEqual(len(auto_named), 1)
        self.assertNotEqual(auto_named[0].id, added[0].id)

        page.select_area(QRectF(0, 0, 1000, 1000))
        self.assertEqual(len(page.selected_keys), 5)
        prompts = []
        with click_message_button("删除", prompts):
            page.remove_selected_markers()
        self.assertIn("删除选中的 5 个标记？", prompts[0])
        self.assertEqual(len(prefs.markers), 0)
        self.assertEqual(page.category_rows[category.id].text(0), "箱子")
        self.assertEqual(page.category_rows[category.id].text(1), "0")

        kept = prefs.add_marker(category.id, "甲", 100, 100, "stillwater")
        kept_item = page.markers[("marker", kept.id)][0]
        page.opacity.setValue(50)
        self.assertEqual(page.opacity_value.text(), "50%")
        self.assertAlmostEqual(kept_item.opacity(), 0.5)
        self.assertEqual(Preferences(prefs.path).options["marker_opacity"], 0.5)
        page.opacity.setValue(100)
        self.assertAlmostEqual(kept_item.opacity(), 1.0)

        g1 = prefs.add_marker(category.id, "框一", 100, 100, "stillwater")
        g2 = prefs.add_marker(category.id, "框二", 200, 200, "stillwater")
        g3 = prefs.add_marker(other.id, "框三", 600, 600, "stillwater")
        viewport = page.view.viewport()

        def send(kind, pos, button, buttons):
            event = QMouseEvent(kind, QPointF(pos), QPointF(viewport.mapToGlobal(pos)),
                                button, buttons, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(viewport, event)

        page.clear_marker_selection()
        page.view.locate(QPointF(500, 500))
        self.app.processEvents()
        hbar = page.view.horizontalScrollBar()
        vbar = page.view.verticalScrollBar()
        before = (hbar.value(), vbar.value())
        center = viewport.rect().center()
        send(QEvent.Type.MouseButtonPress, center, Qt.MouseButton.RightButton, Qt.MouseButton.RightButton)
        self.assertEqual(viewport.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
        send(QEvent.Type.MouseMove, center + QPoint(30, 20),
             Qt.MouseButton.NoButton, Qt.MouseButton.RightButton)
        send(QEvent.Type.MouseButtonRelease, center + QPoint(30, 20),
             Qt.MouseButton.RightButton, Qt.MouseButton.NoButton)
        self.assertEqual((hbar.value(), vbar.value()), (before[0] - 30, before[1] - 20))
        self.assertEqual(viewport.cursor().shape(), Qt.CursorShape.OpenHandCursor)

        page.view.locate(QPointF(350, 350))
        self.app.processEvents()
        start = page.view.mapFromScene(QPointF(100, 100)) - QPoint(12, 12)
        end = page.view.mapFromScene(QPointF(200, 200)) + QPoint(12, 12)
        send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        self.assertTrue(page.view.rubber.isVisible())
        send(QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        self.assertFalse(page.view.rubber.isVisible())
        self.assertEqual(page.selected_keys,
                         {("marker", kept.id), ("marker", g1.id), ("marker", g2.id)})

        page.clear_marker_selection()
        click_pos = page.view.mapFromScene(QPointF(600, 600))
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=click_pos)
        self.assertEqual(page.selected_keys, {("marker", g3.id)})
        self.assertEqual(page.selected_key, ("marker", g3.id))

        page.active_category_id = category.id
        page.rebuild_category_box()
        prompts = []
        with click_message_button("删除", prompts):
            page.delete_category()
        self.assertIn("箱子", prompts[0])
        self.assertIn("3 个标记", prompts[0])
        self.assertNotIn(category.id, prefs.marker_categories)
        self.assertEqual(set(prefs.markers), {g3.id})
        self.assertEqual(page.active_category_id, other.id)
        self.assertNotIn(("marker", kept.id), page.markers)
        self.assertEqual(page.selected_keys, {("marker", g3.id)})

    def test_tarkov_shell_navigation(self):
        prefs = Preferences(self.folder / "tarkov-navigation.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        self.assertEqual([item.title for item in NAV_ITEMS],
                         ["互动地图", "任务总览", "资料查询", "设置"])
        self.assertEqual([button.toolTip() for button in shell.buttons],
                         ["互动地图", "任务总览", "资料查询", "设置"])
        self.assertTrue(all(button.text() == "" for button in shell.buttons))
        self.assertEqual(shell.nav.maximumWidth(), 48)
        self.assertIsNotNone(shell.nav.layout().itemAt(len(NAV_ITEMS)).spacerItem())
        self.assertEqual(shell.current_index, 0)
        self.assertEqual(shell.stack.currentIndex(), 0)
        self.assertTrue(shell.buttons[0].isChecked())
        self.assertEqual(shell.stack.currentWidget().accessibleName(), "互动地图页面")

        shell.buttons[1].click()
        self.assertEqual(shell.current_index, 1)
        self.assertEqual(shell.stack.currentIndex(), 1)
        self.assertTrue(shell.buttons[1].isChecked())
        self.assertFalse(shell.buttons[0].isChecked())
        self.assertEqual(shell.stack.currentWidget().accessibleName(), "任务总览页面")

        shell.set_current_index(2)
        self.assertEqual(shell.current_index, 2)
        self.assertEqual(shell.stack.currentIndex(), 2)
        self.assertTrue(shell.buttons[2].isChecked())
        self.assertEqual(shell.stack.currentWidget().accessibleName(), "资料查询页面")

        shell.buttons[3].click()
        self.assertEqual(shell.current_index, 3)
        self.assertEqual(shell.stack.currentIndex(), 3)
        self.assertTrue(shell.buttons[3].isChecked())
        self.assertFalse(shell.buttons[2].isChecked())
        self.assertEqual(shell.stack.currentWidget().accessibleName(), "设置页面")
        self.assertFalse(prefs.path.exists())

    def test_tarkov_map_accordion_gallery(self):
        prefs = Preferences(self.folder / "tarkov-gallery.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        gallery = window.tarkov_shell.gallery
        self.assertIsNotNone(gallery)
        self.assertEqual(len(gallery.panels), 12)
        self.assertEqual(
            [panel.item.label for panel in gallery.panels],
            ["立交桥"] + [f"画廊 {index:02d}" for index in range(2, 13)],
        )
        self.assertEqual(
            [panel.toolTip() for panel in gallery.panels],
            ["立交桥 · Interchange"] + [f"画廊 {index:02d}" for index in range(2, 13)],
        )
        self.assertEqual(gallery.panels[0].item.alt, "Interchange")
        self.assertEqual(gallery.active_index, 2)

        gallery.resize(900, 500)
        gallery.duration = 0
        gallery.set_active(5, animate=False)
        self.assertEqual(gallery.active_index, 5)
        self.assertAlmostEqual(gallery.panels[5].active_amount, 1.0)
        self.assertAlmostEqual(gallery.panels[0].active_amount, 0.0)
        self.assertGreater(gallery.panels[5].width(), gallery.panels[0].width())

        gallery.panels[3].clicked.emit(3)
        self.assertEqual(gallery.active_index, 3)
        gallery.set_active(11, animate=False)
        gallery.step(1)
        self.assertEqual(gallery.active_index, 0)
        self.assertFalse(prefs.path.exists())

    def test_tarkov_gallery_card_opens_map_content_and_returns(self):
        prefs = Preferences(self.folder / "tarkov-detail.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        gallery = shell.gallery
        self.assertIs(shell.map_stack.currentWidget(), shell.map_gallery_view)
        self.assertEqual(shell.back_button.text(), "返回")
        self.assertEqual(shell.back_button.accessibleName(), "返回画廊选择")
        self.assertEqual(shell.overview_button.text(), "地图总览")
        self.assertEqual(shell.minimap_button.text(), "小地图")
        self.assertEqual(shell.back_button.minimumWidth(), 44)
        self.assertEqual(shell.back_button.maximumWidth(), 44)
        self.assertEqual(
            [shell.side_buttons_layout.itemAt(index).widget()
             for index in range(shell.side_buttons_layout.count())],
            [shell.overview_button, shell.minimap_button, shell.back_button],
        )
        self.assertEqual(shell.legend_card.title.text(), "图例")
        self.assertFalse(hasattr(shell.legend_card, "hint"))
        self.assertEqual(shell.map_canvas.accessibleName(), "地图画布")

        gallery.duration = 0
        gallery.panels[0].clicked.emit(0)
        self.assertIs(shell.map_stack.currentWidget(), shell.map_detail_view)
        self.assertEqual(gallery.active_index, 0)
        self.assertEqual(shell.current_gallery_index, 0)

        shell.back_button.click()
        self.assertIs(shell.map_stack.currentWidget(), shell.map_gallery_view)
        self.assertEqual(gallery.active_index, 0)
        self.assertFalse(prefs.path.exists())

    def test_tarkov_gallery_placeholder_cards_stay_in_gallery(self):
        prefs = Preferences(self.folder / "tarkov-gallery-placeholder.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        gallery = shell.gallery
        gallery.duration = 0
        for index in range(1, len(gallery.panels)):
            self.assertFalse(gallery.panels[index].item.alt)
            gallery.panels[index].clicked.emit(index)
            self.assertIs(shell.map_stack.currentWidget(), shell.map_gallery_view)
            self.assertIsNone(shell.current_gallery_index)
            self.assertEqual(gallery.active_index, index)

        gallery.panels[0].clicked.emit(0)
        self.assertIs(shell.map_stack.currentWidget(), shell.map_detail_view)
        self.assertEqual(shell.current_gallery_index, 0)
        shell.back_button.click()
        self.assertIs(shell.map_stack.currentWidget(), shell.map_gallery_view)

        gallery.panels[3].clicked.emit(3)
        self.assertIs(shell.map_stack.currentWidget(), shell.map_gallery_view)
        self.assertEqual(shell.current_gallery_index, 0)
        self.assertEqual(gallery.active_index, 3)
        self.assertFalse(prefs.path.exists())

    def test_tarkov_map_view_floors_zoom_and_pan(self):
        prefs = Preferences(self.folder / "tarkov-map-view.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        view = window.tarkov_shell.map_canvas
        self.assertIsInstance(view, TarkovMapView)

        selector = view.floor_selector
        self.assertEqual(selector.accessibleName(), "切换地图")
        self.assertEqual(
            [selector.itemText(index) for index in range(selector.count())],
            [entry.label for entry in INTERCHANGE_MAPS],
        )
        self.assertEqual([entry.label for entry in INTERCHANGE_MAPS],
                         ["室外", "1F", "2F", "3F"])
        self.assertEqual(selector.currentData(), "outdoor")
        self.assertEqual(view.current_floor, "outdoor")
        self.assertTrue(all(renderer is not None and renderer.isValid()
                            for renderer in view.renderers.values()))
        self.assertEqual(len(view.visible_markers()), 8)

        legend = window.tarkov_shell.legend_card
        self.assertEqual(list(legend.rows), ["extracts", "transits"])
        self.assertEqual([legend.rows[key].text(0) for key in ("extracts", "transits")],
                         ["撤离点", "转移点"])
        self.assertTrue(all(item.checkState(0) == Qt.CheckState.Checked
                            for item in legend.rows.values()))
        self.assertEqual([legend.rows[key].text(1) for key in ("extracts", "transits")],
                         ["6", "2"])

        legend.rows["extracts"].setCheckState(0, Qt.CheckState.Unchecked)
        self.assertFalse(view.layer_visibility["extracts"])
        self.assertEqual(len(view.visible_markers()), 2)
        legend.rows["transits"].setCheckState(0, Qt.CheckState.Unchecked)
        self.assertEqual(len(view.visible_markers()), 0)
        legend.rows["extracts"].setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(len(view.visible_markers()), 6)
        legend.rows["transits"].setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(len(view.visible_markers()), 8)

        view.resize(500, 420)
        selector.setCurrentIndex(2)
        self.assertEqual(view.current_floor, "2f")
        self.assertEqual(len(view.visible_markers()), 0)
        self.assertEqual(view.zoom, 1.0)
        self.assertEqual((view.pan.x(), view.pan.y()), (0.0, 0.0))

        view.set_floor("outdoor")
        self.assertEqual(len(view.visible_markers()), 8)
        view.zoom_by(2.0)
        self.assertAlmostEqual(view.zoom, 2.0)
        view.pan_by(QPointF(1000, 1000))
        self.assertGreater(view.pan.x(), 0)
        self.assertGreater(view.pan.y(), 0)
        self.assertLess(view.pan.x(), 1000)
        self.assertLess(view.pan.y(), 1000)

        view.zoom_by(100.0)
        self.assertEqual(view.zoom, view.MAX_ZOOM)
        view.zoom_by(0.0001)
        self.assertEqual(view.zoom, 1.0)
        self.assertEqual((view.pan.x(), view.pan.y()), (0.0, 0.0))

        view.zoom_by(2.0)
        view.set_floor("1f")
        self.assertEqual(view.zoom, 1.0)
        self.assertEqual((view.pan.x(), view.pan.y()), (0.0, 0.0))
        self.assertFalse(prefs.path.exists())

    def test_tarkov_manual_calibration_moves_markers(self):
        prefs = Preferences(self.folder / "tarkov-calibration.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        shell.gallery.duration = 0
        shell.gallery.panels[0].clicked.emit(0)
        self.assertIs(shell.map_stack.currentWidget(), shell.map_detail_view)
        view = shell.map_canvas
        view.resize(500, 420)

        self.assertEqual(shell.calibrate_button.text(), "手动校准")
        self.assertTrue(shell.cancel_calibration_button.isHidden())
        original = view.marker_position("铁路撤离点")
        self.assertIsNotNone(original)
        self.assertFalse(view.move_marker("铁路撤离点", 200, 100))

        view.zoom_by(2.0)
        zoom_before = view.zoom
        shell.calibrate_button.click()
        self.assertTrue(view.calibration_active)
        self.assertEqual(shell.calibrate_button.text(), "确认")
        self.assertEqual(shell.calibrate_button.accessibleName(), "确认校准")
        self.assertFalse(shell.cancel_calibration_button.isHidden())
        self.assertFalse(view.floor_selector.isEnabled())

        view.zoom_by(2.0)
        self.assertEqual(view.zoom, zoom_before)
        view.pan_by(QPointF(50, 50))
        self.assertEqual((view.pan.x(), view.pan.y()), (0.0, 0.0))
        view.set_floor("1f")
        self.assertEqual(view.current_floor, "outdoor")

        self.assertTrue(view.move_marker("铁路撤离点", 200, 100))
        self.assertEqual(view.marker_position("铁路撤离点"), (200.0, 100.0))
        shell.cancel_calibration_button.click()
        self.assertFalse(view.calibration_active)
        self.assertEqual(view.marker_position("铁路撤离点"), original)
        self.assertEqual(shell.calibrate_button.text(), "手动校准")
        self.assertTrue(shell.cancel_calibration_button.isHidden())
        self.assertTrue(view.floor_selector.isEnabled())
        marker_file = prefs.path.parent / "tarkov-markers.json"
        self.assertFalse(marker_file.exists())

        shell.calibrate_button.click()
        self.assertTrue(view.move_marker("铁路撤离点", 210, 110))
        shell.calibrate_button.click()
        self.assertFalse(view.calibration_active)
        self.assertEqual(view.marker_position("铁路撤离点"), (210.0, 110.0))
        self.assertEqual(shell.calibrate_button.text(), "手动校准")
        self.assertTrue(shell.cancel_calibration_button.isHidden())
        self.assertTrue(view.floor_selector.isEnabled())
        self.assertTrue(marker_file.exists())
        self.assertFalse(prefs.path.exists())

        reopened = ReferenceWindow(self.cards, prefs)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.tarkov_shell.map_canvas.marker_position("铁路撤离点"),
                         (210.0, 110.0))

    def test_tarkov_mode_switches_shell_and_header_actions(self):
        prefs = Preferences(self.folder / "tarkov-mode.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        self.assertEqual(window.games.button(0).text(), "猎杀对决")
        self.assertEqual(window.games.button(1).text(), "逃离塔科夫")
        self.assertFalse(window.tabs.isHidden())
        self.assertTrue(shell.isHidden())
        self.assertEqual([window.header.tabs.tabText(index)
                          for index in range(window.header.tabs.count())],
                         ["资料库", "地图", "设置"])

        shell.set_current_index(2)
        window.select_game(1)
        self.assertFalse(window.hunt_selected)
        self.assertTrue(window.tabs.isHidden())
        self.assertTrue(window.header.tabs.isHidden())
        self.assertFalse(shell.isHidden())
        self.assertTrue(window.library_hint.isHidden())
        self.assertTrue(window.footer_bar.isHidden())
        self.assertFalse(window.find.isEnabled())
        self.assertEqual(window.body_layout.contentsMargins().left(), 0)
        self.assertEqual(shell.current_index, 2)

        window.select_game(0)
        self.assertTrue(window.hunt_selected)
        self.assertFalse(window.tabs.isHidden())
        self.assertFalse(window.header.tabs.isHidden())
        self.assertTrue(shell.isHidden())
        self.assertFalse(window.footer_bar.isHidden())
        self.assertFalse(window.library_hint.isHidden())
        self.assertTrue(window.find.isEnabled())
        self.assertEqual(window.body_layout.contentsMargins().left(), 20)

        window.select_game(1)
        self.assertEqual(shell.current_index, 2)
        self.assertEqual(shell.stack.currentIndex(), 2)
        self.assertFalse(prefs.path.exists())

    def test_main_footer_omits_hotkey_hint(self):
        prefs = Preferences(self.folder / "footer-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        self.assertIn("Ctrl K", window.library_hint.text())
        self.assertFalse(window.library_hint.isHidden())
        labels = [label.text() for label in window.footer_bar.findChildren(QLabel)]
        self.assertFalse(any("显示或隐藏速查窗" in text for text in labels))
        self.assertEqual([label.text() for label in window.footer_bar.findChildren(QLabel)],
                         [window.library_hint.text()])

    def test_cache_progress_shares_footer_without_shifting_content(self):
        prefs = Preferences(self.folder / "footer-cache.json")
        images = ImageCache(self.folder / "footer-images")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=images)
        self.addCleanup(window.close)
        window.status.set_animations_enabled(False)
        window.section.set_category("全部武器")
        window.show()
        for width, height in ((1120, 740), (660, 480)):
            with self.subTest(width=width):
                window.status.clear()
                window.resize(width, height)
                self.app.processEvents()
                index, card = window.index_panel.geometry(), window.card.geometry()
                window.batch_progress("weapons", 45, 150)
                self.app.processEvents()
                self.assertEqual(index, window.index_panel.geometry())
                self.assertEqual(card, window.card.geometry())
                self.assertEqual(window.status.mapTo(window, QPoint()).x(),
                                 window.index_panel.mapTo(window, QPoint()).x())
                self.assertEqual(window.status.geometry().center().y(),
                                 window.footer_bar.geometry().center().y())
                count = window.status.findChild(QLabel, "cacheCount")
                self.assertEqual(count.text(), "45 / 150")
                self.assertTrue(count.isVisible())
                self.assertLess(count.mapTo(window, count.rect().topRight()).x(),
                                window.footer_bar.x())
                window.favorite_button.click()
                self.assertEqual(window.status.status, "running")
                window.batch_finished("weapons", 150, 0)
                self.app.processEvents()
                self.assertTrue(count.isHidden())
                self.assertEqual(index, window.index_panel.geometry())
                self.assertEqual(card, window.card.geometry())

    def test_status_line_tracks_cache_and_errors(self):
        images = ImageCache(self.folder / "status-images")
        prefs = Preferences(self.folder / "status-preferences.json")
        window = ReferenceWindow(self.cards, prefs, cache=self.cache, images=images)
        self.addCleanup(window.close)
        window.status.set_animations_enabled(False)
        window.resize(1120, 740)
        window.show()
        window.section.set_category("全部武器")
        window.search.setText("1865 卡宾枪")
        self.app.processEvents()
        self.assertEqual(window.active_card.id, "weapon-1865-carbine")

        window.batch_progress("weapons", 30, 150)
        self.assertFalse(window.status.isHidden())
        self.assertEqual(window.status.status, "running")
        self.assertAlmostEqual(window.status.progress, 0.2)
        self.assertIn("30 / 150", window.status.message())
        self.assertIn("20%", window.status.accessibleName())

        window.batch_progress("tarot", 1, 16)
        window.batch_finished("tarot", 16, 0)
        self.assertEqual(window.status.status, "running")
        self.assertIn("武器图像", window.status.message())
        self.assertAlmostEqual(window.status.progress, 0.2)

        window.batch_finished("weapons", 150, 0)
        self.assertEqual(window.status.status, "done")
        self.assertIn("150 张", window.status.message())
        self.assertIn("已完成", window.status.accessibleName())

        window.batch_progress("tools", 0, 24)
        window.batch_finished("tools", 22, 2)
        self.assertEqual(window.status.status, "failed")
        self.assertIn("2 张失败", window.status.message())
        window.favorite_button.click()
        self.assertEqual(window.status.status, "failed")
        window.batch_progress("weapons", 30, 150)
        window.batch_progress("tools", 1, 24)
        window.batch_finished("tools", 23, 1)
        self.assertEqual(window.status.status, "running")
        window.batch_finished("weapons", 150, 0)
        self.assertEqual(window.status.status, "failed")
        self.assertIn("1 张失败", window.status.message())

        window.image_failed(window.active_card.id, "操作超时")
        self.assertEqual(window.status.status, "failed")
        self.assertEqual(window.status.message(), "图像获取失败：操作超时")

        prefs.save_failed.emit("本地设置保存失败，请检查用户数据目录的写入权限。")
        self.assertEqual(window.status.status, "failed")
        self.assertIn("本地设置保存失败", window.status.message())

        window.favorite_button.click()
        self.assertTrue(window.status.isHidden())
        self.assertEqual(window.status.status, "pending")
        self.assertEqual(window.status.message(), "")
        self.assertFalse(window.status.glyph.is_animating)

        window.status.show_done("主题状态")
        for key, palette in PALETTES.items():
            with self.subTest(theme=key):
                window.theme = key
                window.apply_appearance()
                self.assertEqual(window.status.glyph.state_color().name(), palette.success)

    def test_tarkov_nav_icons_follow_theme_and_selection(self):
        prefs = Preferences(self.folder / "tarkov-theme.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        for key, palette in PALETTES.items():
            with self.subTest(theme=key):
                window.theme = key
                window.apply_appearance()
                for index, button in enumerate(shell.buttons):
                    color = palette.accent if index == shell.current_index else palette.muted
                    expected = glyph(NAV_ITEMS[index].icon, color)
                    self.assertEqual(button.icon().cacheKey(), expected.cacheKey())
                shell.set_current_index((shell.current_index + 1) % len(NAV_ITEMS))
                for index, button in enumerate(shell.buttons):
                    color = palette.accent if index == shell.current_index else palette.muted
                    expected = glyph(NAV_ITEMS[index].icon, color)
                    self.assertEqual(button.icon().cacheKey(), expected.cacheKey())

    def test_tarkov_marker_crud_and_persistence(self):
        store = self.folder / "tarkov-markers.json"
        view = TarkovMapView(marker_store=store)
        self.addCleanup(view.close)
        self.assertEqual(view.marker_counts(), {"extracts": 6, "transits": 2})
        self.assertEqual(view.marker_counts("1f"), {"extracts": 0, "transits": 0})

        marker = view.add_marker("extracts", "测试撤离点", 100.5, 200.25, "scav", "outdoor")
        self.assertIsNotNone(marker)
        self.assertTrue(marker.id)
        self.assertEqual((marker.layer, marker.label, marker.kind),
                         ("extracts", "测试撤离点", "scav"))
        self.assertEqual(view.find_marker(marker.id), marker)
        self.assertEqual(view.marker_floor(marker.id), "outdoor")
        self.assertEqual(view.marker_position("测试撤离点"), (100.5, 200.25))
        self.assertEqual(view.marker_counts()["extracts"], 7)
        self.assertTrue(store.exists())
        saved = json.loads(store.read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], MARKER_STORE_VERSION)
        self.assertEqual(set(saved["markers"]), {"outdoor", "1f", "2f", "3f"})
        self.assertEqual(len(saved["markers"]["outdoor"]), 9)

        self.assertIsNone(view.add_marker("extracts", "测试撤离点", 1, 1, "pmc", "outdoor"))
        other = view.add_marker("extracts", "测试撤离点", 10, 10, "pmc", "1f")
        self.assertIsNotNone(other)
        self.assertEqual(view.marker_floor(other.id), "1f")

        self.assertIsNone(view.add_marker("unknown", "坏图层", 1, 1, "pmc", "outdoor"))
        self.assertIsNone(view.add_marker("extracts", "   ", 1, 1, "pmc", "outdoor"))
        self.assertIsNone(view.add_marker("extracts", "坏类型", 1, 1, "transit", "outdoor"))
        self.assertIsNone(view.add_marker("extracts", "布尔", True, 1, "pmc", "outdoor"))
        self.assertIsNone(view.add_marker("extracts", "非数", float("nan"), 1, "pmc", "outdoor"))
        self.assertIsNone(view.add_marker("extracts", "坏楼层", 1, 1, "pmc", "9f"))
        transit = view.add_marker("transits", "测试转移", 5, 6, "", "outdoor")
        self.assertIsNotNone(transit)
        self.assertEqual(transit.kind, "transit")
        self.assertEqual(view.marker_counts(), {"extracts": 7, "transits": 3})

        size_2f = view.floor_size("2f")
        self.assertIsNotNone(size_2f)
        clamped = view.add_marker("extracts", "越界", 99999, 99999, "pmc", "2f")
        self.assertIsNotNone(clamped)
        self.assertEqual((clamped.x, clamped.y), size_2f)
        negative = view.add_marker("extracts", "负坐标", -50, -20, "pmc", "2f")
        self.assertIsNotNone(negative)
        self.assertEqual((negative.x, negative.y), (0.0, 0.0))

        self.assertTrue(view.update_marker(
            marker.id, label="改名", kind="shared", x=150, y=160))
        updated = view.find_marker(marker.id)
        self.assertEqual((updated.label, updated.kind, updated.x, updated.y),
                         ("改名", "shared", 150.0, 160.0))
        self.assertIsNone(view.marker_position("测试撤离点"))
        self.assertEqual(view.marker_position("改名"), (150.0, 160.0))
        self.assertFalse(view.update_marker(marker.id, label="铁路撤离点"))
        self.assertFalse(view.update_marker(marker.id, kind="transit"))
        self.assertFalse(view.update_marker(marker.id, label="  "))
        self.assertFalse(view.update_marker("missing-id", label="任意"))
        self.assertFalse(view.update_marker(marker.id, floor="9f"))
        self.assertEqual(view.find_marker(marker.id).label, "改名")

        self.assertTrue(view.update_marker(marker.id, layer="transits"))
        self.assertEqual(view.find_marker(marker.id).kind, "transit")
        self.assertTrue(view.update_marker(marker.id, layer="extracts"))
        self.assertEqual(view.find_marker(marker.id).kind, "pmc")

        size_3f = view.floor_size("3f")
        self.assertIsNotNone(size_3f)
        self.assertTrue(view.update_marker(
            marker.id, floor="3f", label="跨层", x=5000, y=5000))
        self.assertEqual(view.marker_floor(marker.id), "3f")
        moved = view.find_marker(marker.id)
        self.assertEqual((moved.label, moved.x, moved.y), ("跨层", size_3f[0], size_3f[1]))
        self.assertNotIn("跨层", [m.label for m in view.markers_for_floor("outdoor")])
        self.assertIn("跨层", [m.label for m in view.markers_for_floor("3f")])
        self.assertFalse(view.update_marker(other.id, label="铁路撤离点", floor="outdoor"))

        self.assertTrue(view.remove_marker(marker.id))
        self.assertIsNone(view.find_marker(marker.id))
        self.assertFalse(view.remove_marker(marker.id))
        self.assertFalse(view.remove_marker("missing-id"))

        reopened = TarkovMapView(marker_store=store)
        self.addCleanup(reopened.close)
        for floor_key in ("outdoor", "1f", "2f", "3f"):
            self.assertEqual(reopened.markers_for_floor(floor_key),
                             view.markers_for_floor(floor_key))
        self.assertEqual(reopened.marker_floor(other.id), "1f")
        self.assertEqual(reopened.find_marker(other.id).label, "测试撤离点")
        self.assertEqual((reopened.find_marker(other.id).x, reopened.find_marker(other.id).y),
                         (10.0, 10.0))

        for existing in list(reopened.markers_for_floor("1f")):
            self.assertTrue(reopened.remove_marker(existing.id))
        self.assertEqual(json.loads(store.read_text(encoding="utf-8"))["markers"]["1f"], [])
        emptied = TarkovMapView(marker_store=store)
        self.addCleanup(emptied.close)
        self.assertEqual(emptied.markers_for_floor("1f"), ())

        emptied.reset_markers()
        self.assertEqual(emptied.marker_counts(), {"extracts": 6, "transits": 2})
        self.assertEqual(len(emptied.markers_for_floor("outdoor")), 8)
        self.assertEqual(emptied.marker_position("铁路撤离点"),
                         (91.43923865300147, 51.278184480234266))
        restored = TarkovMapView(marker_store=store)
        self.addCleanup(restored.close)
        self.assertEqual(restored.marker_counts(), {"extracts": 6, "transits": 2})
        self.assertNotIn("测试转移", [m.label for m in restored.markers_for_floor("outdoor")])

        self.assertTrue(restored.remove_marker("outdoor-extract-railway"))
        self.assertEqual(restored.marker_counts()["extracts"], 5)
        restored.start_calibration()
        self.assertIsNone(restored.add_marker("extracts", "校准中", 1, 1, "pmc", "outdoor"))
        self.assertFalse(restored.update_marker("outdoor-extract-power", label="校准中"))
        self.assertFalse(restored.remove_marker("outdoor-extract-power"))
        restored.reset_markers()
        self.assertEqual(restored.marker_counts()["extracts"], 5)
        restored.cancel_calibration()
        self.assertFalse(restored.calibration_active)
        restored.reset_markers()
        self.assertEqual(restored.marker_counts(), {"extracts": 6, "transits": 2})

    def test_tarkov_marker_store_legacy_and_invalid_entries(self):
        legacy_store = self.folder / "legacy-markers.json"
        legacy_store.write_text(json.dumps({
            "outdoor": {"铁路撤离点": [210, 110], "不存在": [1, 2]},
        }, ensure_ascii=False), encoding="utf-8")
        legacy = TarkovMapView(marker_store=legacy_store)
        self.addCleanup(legacy.close)
        self.assertEqual(legacy.marker_position("铁路撤离点"), (210.0, 110.0))
        self.assertEqual(len(legacy.markers_for_floor("outdoor")), 8)
        self.assertEqual(legacy.marker_counts(), {"extracts": 6, "transits": 2})

        invalid_store = self.folder / "invalid-markers.json"
        invalid_store.write_text(json.dumps({
            "version": MARKER_STORE_VERSION,
            "markers": {
                "outdoor": [
                    {"id": "keep-a", "layer": "extracts", "label": "A",
                     "x": 10, "y": 20, "kind": "scav"},
                    {"id": "dup-label", "layer": "extracts", "label": " A ",
                     "x": 30, "y": 40, "kind": "pmc"},
                    {"id": "bad-layer", "layer": "unknown", "label": "B",
                     "x": 1, "y": 2, "kind": "pmc"},
                    {"id": "bad-kind", "layer": "extracts", "label": "C",
                     "x": 1, "y": 2, "kind": "transit"},
                    {"id": "nan-x", "layer": "extracts", "label": "D",
                     "x": "nan", "y": 2, "kind": "pmc"},
                    {"id": "bool-x", "layer": "extracts", "label": "E",
                     "x": True, "y": 2, "kind": "pmc"},
                    {"id": "keep-a", "layer": "extracts", "label": "F",
                     "x": 5, "y": 6},
                    "not a dict",
                    {"id": "blank", "layer": "extracts", "label": "   ",
                     "x": 1, "y": 2, "kind": "pmc"},
                    {"layer": "transits", "label": "G", "x": 99999, "y": -5},
                ],
                "1f": "bad",
            },
        }, ensure_ascii=False), encoding="utf-8")
        view = TarkovMapView(marker_store=invalid_store)
        self.addCleanup(view.close)
        markers = view.markers_for_floor("outdoor")
        self.assertEqual([marker.label for marker in markers], ["A", "F", "G"])
        self.assertEqual(len({marker.id for marker in markers}), 3)
        a, f, g = markers
        self.assertEqual((a.id, a.kind, a.x, a.y), ("keep-a", "scav", 10.0, 20.0))
        self.assertEqual((f.id, f.kind, f.x, f.y), ("outdoor-6", "pmc", 5.0, 6.0))
        size = view.floor_size("outdoor")
        self.assertIsNotNone(size)
        self.assertEqual(g.id, "outdoor-9")
        self.assertEqual(g.kind, "transit")
        self.assertEqual((g.x, g.y), (size[0], 0.0))
        self.assertEqual(view.markers_for_floor("1f"), ())
        self.assertEqual(view.markers_for_floor("2f"), ())

        missing_floor_store = self.folder / "missing-floor.json"
        missing_floor_store.write_text(json.dumps({
            "version": MARKER_STORE_VERSION,
            "markers": {"1f": []},
        }), encoding="utf-8")
        missing_floor = TarkovMapView(marker_store=missing_floor_store)
        self.addCleanup(missing_floor.close)
        self.assertEqual(len(missing_floor.markers_for_floor("outdoor")), 8)
        self.assertEqual(missing_floor.marker_counts(), {"extracts": 6, "transits": 2})

        for index, content in enumerate(("{not json", "[1, 2]", '{"version": 2, "markers": []}')):
            broken_store = self.folder / f"broken-markers-{index}.json"
            broken_store.write_text(content, encoding="utf-8")
            broken = TarkovMapView(marker_store=broken_store)
            self.addCleanup(broken.close)
            self.assertEqual(len(broken.markers_for_floor("outdoor")), 8)
            self.assertEqual(broken.marker_counts(), {"extracts": 6, "transits": 2})

    def test_tarkov_marker_ui_management(self):
        prefs = Preferences(self.folder / "tarkov-marker-ui.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        shell.gallery.duration = 0
        shell.gallery.panels[0].clicked.emit(0)
        self.assertIs(shell.map_stack.currentWidget(), shell.map_detail_view)
        view = shell.map_canvas
        card = shell.marker_card
        legend = shell.legend_card
        self.assertIsNotNone(card)
        self.assertEqual(card.title.text(), "标记管理")
        self.assertEqual(card.tree.accessibleName(), "当前楼层标记")
        self.assertEqual(card.tree.topLevelItemCount(), 8)
        first = card.tree.topLevelItem(0)
        self.assertEqual([first.text(0), first.text(1)], ["铁路撤离点", "PMC撤离点"])
        self.assertEqual(first.data(0, Qt.ItemDataRole.UserRole), "outdoor-extract-railway")
        self.assertEqual(first.toolTip(0), "撤离点 · PMC撤离点")
        riverside = card.tree.topLevelItem(5)
        self.assertEqual([riverside.text(0), riverside.text(1)],
                         ["河畔之路（信号弹）", "Scav撤离点"])
        self.assertFalse(card.edit_button.isEnabled())
        self.assertFalse(card.delete_button.isEnabled())
        self.assertTrue(card.add_button.isEnabled())
        self.assertTrue(card.reset_button.isEnabled())
        self.assertTrue(card.form.isHidden())
        self.assertTrue(card.error_label.isHidden())
        self.assertEqual([card.layer_combo.itemText(index)
                          for index in range(card.layer_combo.count())],
                         ["撤离点", "转移点"])
        self.assertEqual([card.floor_combo.itemText(index)
                          for index in range(card.floor_combo.count())],
                         ["室外", "1F", "2F", "3F"])
        marker_file = prefs.path.parent / "tarkov-markers.json"
        self.assertFalse(marker_file.exists())

        card.add_button.click()
        self.assertFalse(card.form.isHidden())
        self.assertEqual(card.label_edit.text(), "")
        self.assertEqual(card.layer_combo.currentData(), "extracts")
        self.assertEqual(card.kind_combo.currentData(), "pmc")
        self.assertEqual([card.kind_combo.itemText(index)
                          for index in range(card.kind_combo.count())],
                         ["PMC撤离点", "Scav撤离点", "合作撤离点"])
        self.assertEqual(card.floor_combo.currentData(), "outdoor")
        size_outdoor = view.floor_size("outdoor")
        self.assertIsNotNone(size_outdoor)
        self.assertAlmostEqual(card.x_spin.value(), size_outdoor[0] / 2, places=3)
        self.assertAlmostEqual(card.y_spin.value(), size_outdoor[1] / 2, places=3)

        card.save_button.click()
        self.assertFalse(card.error_label.isHidden())
        self.assertEqual(card.error_label.text(), "请输入标记名称。")
        self.assertEqual(card.tree.topLevelItemCount(), 8)
        self.assertFalse(card.form.isHidden())

        card.label_edit.setText("新增撤离点")
        card.kind_combo.setCurrentIndex(card.kind_combo.findData("shared"))
        card.x_spin.setValue(123.5)
        card.y_spin.setValue(234.5)
        card.save_button.click()
        self.assertTrue(card.form.isHidden())
        self.assertTrue(card.error_label.isHidden())
        self.assertEqual(card.tree.topLevelItemCount(), 9)
        added = view.markers_for_floor("outdoor")[-1]
        self.assertEqual(added.label, "新增撤离点")
        self.assertEqual(added.kind, "shared")
        self.assertEqual((added.x, added.y), (123.5, 234.5))
        self.assertEqual(card.selected_marker_id(), added.id)
        last = card.tree.topLevelItem(8)
        self.assertEqual([last.text(0), last.text(1)], ["新增撤离点", "合作撤离点"])
        self.assertEqual(legend.rows["extracts"].text(1), "7")
        self.assertEqual(legend.rows["transits"].text(1), "2")
        self.assertTrue(marker_file.exists())

        card.add_button.click()
        card.label_edit.setText("铁路撤离点")
        card.save_button.click()
        self.assertFalse(card.error_label.isHidden())
        self.assertTrue(card.error_label.text().startswith("保存失败"))
        self.assertEqual(card.tree.topLevelItemCount(), 9)
        self.assertFalse(card.form.isHidden())
        card.cancel_button.click()
        self.assertTrue(card.form.isHidden())
        self.assertTrue(card.error_label.isHidden())

        railway_item = card.tree.topLevelItem(0)
        card.tree.setCurrentItem(railway_item)
        self.assertTrue(card.edit_button.isEnabled())
        self.assertTrue(card.delete_button.isEnabled())
        card.edit_button.click()
        self.assertFalse(card.form.isHidden())
        self.assertEqual(card.label_edit.text(), "铁路撤离点")
        self.assertEqual(card.layer_combo.currentData(), "extracts")
        self.assertEqual(card.kind_combo.currentData(), "pmc")
        self.assertEqual(card.floor_combo.currentData(), "outdoor")
        self.assertAlmostEqual(card.x_spin.value(), 91.4, places=3)
        self.assertAlmostEqual(card.y_spin.value(), 51.3, places=3)

        card.layer_combo.setCurrentIndex(card.layer_combo.findData("transits"))
        self.assertEqual(card.kind_combo.count(), 1)
        self.assertEqual(card.kind_combo.currentData(), "transit")
        self.assertEqual(card.kind_combo.currentText(), "转移点")
        card.label_edit.setText("铁路撤离点（改）")
        card.save_button.click()
        self.assertTrue(card.form.isHidden())
        self.assertEqual(card.tree.topLevelItemCount(), 9)
        edited = card.tree.topLevelItem(0)
        self.assertEqual([edited.text(0), edited.text(1)], ["铁路撤离点（改）", "转移点"])
        self.assertEqual(card.selected_marker_id(), "outdoor-extract-railway")
        self.assertEqual(legend.rows["extracts"].text(1), "6")
        self.assertEqual(legend.rows["transits"].text(1), "3")

        card.edit_button.click()
        size_1f = view.floor_size("1f")
        self.assertIsNotNone(size_1f)
        card.floor_combo.setCurrentIndex(card.floor_combo.findData("1f"))
        self.assertEqual(card.x_spin.maximum(), size_1f[0])
        self.assertEqual(card.y_spin.maximum(), size_1f[1])
        card.save_button.click()
        self.assertTrue(card.form.isHidden())
        self.assertEqual(view.current_floor, "1f")
        self.assertEqual(view.floor_selector.currentData(), "1f")
        self.assertEqual(view.marker_floor("outdoor-extract-railway"), "1f")
        self.assertEqual(card.tree.topLevelItemCount(), 1)
        self.assertEqual(card.tree.topLevelItem(0).text(0), "铁路撤离点（改）")
        self.assertEqual(card.selected_marker_id(), "outdoor-extract-railway")
        self.assertEqual(legend.rows["extracts"].text(1), "0")
        self.assertEqual(legend.rows["transits"].text(1), "1")

        card.delete_button.click()
        self.assertEqual(card.tree.topLevelItemCount(), 0)
        self.assertIsNone(view.marker_floor("outdoor-extract-railway"))
        self.assertEqual(legend.rows["extracts"].text(1), "0")
        self.assertEqual(legend.rows["transits"].text(1), "0")
        self.assertFalse(card.edit_button.isEnabled())
        self.assertFalse(card.delete_button.isEnabled())
        self.assertEqual(
            json.loads(marker_file.read_text(encoding="utf-8"))["markers"]["1f"], [])

        view.set_floor("outdoor")
        self.assertEqual(card.tree.topLevelItemCount(), 8)
        self.assertEqual(legend.rows["extracts"].text(1), "6")
        self.assertEqual(legend.rows["transits"].text(1), "2")

        card.add_button.click()
        self.assertFalse(card.form.isHidden())
        shell.calibrate_button.click()
        self.assertTrue(view.calibration_active)
        self.assertFalse(card.isEnabled())
        self.assertTrue(card.form.isHidden())
        card.add_button.click()
        self.assertTrue(card.form.isHidden())
        shell.cancel_calibration_button.click()
        self.assertFalse(view.calibration_active)
        self.assertTrue(card.isEnabled())

        card.reset_button.click()
        self.assertEqual(card.tree.topLevelItemCount(), 8)
        self.assertNotIn("新增撤离点",
                         [card.tree.topLevelItem(index).text(0)
                          for index in range(card.tree.topLevelItemCount())])
        self.assertEqual(legend.rows["extracts"].text(1), "6")
        self.assertEqual(legend.rows["transits"].text(1), "2")
        self.assertEqual(view.marker_position("铁路撤离点"),
                         (91.43923865300147, 51.278184480234266))

        reopened = ReferenceWindow(self.cards, prefs)
        self.addCleanup(reopened.close)
        reopened_canvas = reopened.tarkov_shell.map_canvas
        self.assertEqual(len(reopened_canvas.markers_for_floor("outdoor")), 8)
        self.assertNotIn("新增撤离点",
                         [m.label for m in reopened_canvas.markers_for_floor("outdoor")])
        self.assertEqual(reopened.tarkov_shell.legend_card.rows["extracts"].text(1), "6")
        self.assertEqual(reopened.tarkov_shell.legend_card.rows["transits"].text(1), "2")

    # ------------------------------------------------------------------ 塔科夫雷达悬浮层

    def _radar_calibration(self, **overrides):
        data = {
            "schema": 1,
            "map_id": "interchange-outdoor",
            "display_name": "立交桥 · 室外",
            "floor": "outdoor",
            "basemap": {
                "key": "interchange-outdoor",
                "file": "interchange-outdoor-preview.svg",
                "version": "2026-12-16",
                "logical_size": [885, 851],
            },
            "affine": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
            "yaw_offset_deg": 0.0,
            "world_bounds": [-600.0, -600.0, 600.0, 600.0],
            "map_bounds": [0.0, 0.0, 885.0, 851.0],
            "game_version": "1.3.5.1.49322",
            "samples": [],
            "validation": {"points": 0},
            "license": {"status": "pending"},
        }
        data.update(overrides)
        return parse_calibration(data)

    def test_screenshot_name_samples(self):
        position_names = [
            "2026-08-21[23-41]_-309.03, 24.75, -86.53_-0.04450, 0.24634, -0.01259, -0.96808_16.82 (0).png",
            "2026-08-21[23-48]_-206.37, 22.81, -98.63_0.06122, -0.53731, 0.03875, 0.84027_17.63 (0).png",
            "2026-08-22[00-06]_142.51, 22.77, 234.03_-0.00441, -0.99260, 0.05273, -0.10931_19.77 (0).png",
            "2026-08-22[00-34]_251.80, 22.93, -435.11_0.07969, 0.09330, -0.00749, 0.99242_23.05 (0).png",
            "2026-08-22[00-35]_238.49, 22.57, -424.64_-0.01607, -0.52942, -0.01079, 0.84814_23.14 (0).png",
            "2026-08-22[00-35]_239.27, 22.44, -425.06_-0.01614, -0.53092, -0.01205, 0.84718_23.14 (0).png",
            "2026-08-22[00-35]_253.30, 22.86, -433.88_0.04629, -0.32534, 0.01413, 0.94436_23.11 (0).png",
            "2026-08-22[00-37]_83.85, 22.79, -339.93_-0.00732, -0.56522, -0.00712, 0.82488_23.40 (0).png",
            "2026-08-22[00-39]_164.00, 19.97, -394.77_0.01556, 0.87845, -0.03326, 0.47642_23.61 (0).png",
            "2026-08-22[20-42]_159.67, 22.34, 365.88_0.03763, 0.88605, -0.07309, 0.45624_7.91 (0).png",
            "2026-08-22[20-42]_197.29, 23.88, 366.35_-0.00654, 0.77658, 0.01187, 0.62987_7.97 (0).png",
            "2026-08-22[20-43]_233.74, 22.01, 357.60_0.02623, 0.88692, -0.04915, 0.45856_8.12 (0).png",
            "2026-08-22[20-44]_263.15, 22.65, 354.98_-0.07164, -0.61799, 0.05718, -0.78082_8.24 (0).png",
            "2026-08-22[20-45]_284.93, 22.68, 335.80_0.00376, 0.99525, -0.08971, 0.03758_8.26 (0).png",
            "2026-12-16[14-48]_516.93, 27.89, 70.90_0.00383, 0.77416, 0.00468, -0.63297_11.68 (0).png",
            "2026-12-16[14-49]_513.14, 27.47, 62.72_0.00980, -0.98316, 0.06300, 0.17128_11.72 (0).png",
            "2026-12-16[14-52]_528.72, 19.84, -284.96_-0.00044, 0.99715, -0.03804, -0.06520_12.10 (0).png",
            "2026-12-16[14-53]_459.59, 19.07, -408.35_0.01651, -0.96368, -0.06133, -0.25939_12.19 (0).png",
            "2026-12-16[14-53]_462.57, 19.48, -406.89_0.05683, -0.83119, 0.08622, 0.54632_12.18 (0).png",
        ]
        self.assertEqual(len(position_names), 19)
        parsed = parse_screenshot_name(position_names[0])
        self.assertIsInstance(parsed, ParsedScreenshot)
        self.assertEqual((parsed.x, parsed.y, parsed.z), (-309.03, 24.75, -86.53))
        self.assertEqual(parsed.index, 0)
        self.assertEqual(parsed.taken_at, datetime(2026, 8, 21, 23, 41))
        expected_yaw = math.degrees(2.0 * math.atan2(0.24634, -0.96808)) % 360.0
        self.assertAlmostEqual(parsed.yaw, expected_yaw, places=6)
        for name in position_names:
            item = parse_screenshot_name(name)
            self.assertIsInstance(item, ParsedScreenshot, name)
            self.assertTrue(0.0 <= item.yaw < 360.0)
        latest = parse_screenshot_name(position_names[-5])
        self.assertAlmostEqual(latest.yaw, 258.5, delta=0.1)
        self.assertEqual(latest.taken_at, datetime(2026, 12, 16, 14, 48))
        no_position = [
            "2026-08-21[23-24]_14.28 (0).png",
            "2026-09-01[20-24] (0).png",
            "2026-12-15[17-06] (0).png",
            "2026-12-15[17-06] (1).png",
        ]
        for name in no_position:
            item = parse_screenshot_name(name)
            self.assertIsInstance(item, NoPosition, name)
            self.assertEqual(item.name, name)
        self.assertEqual(parse_screenshot_name(no_position[0]).taken_at, datetime(2026, 8, 21, 23, 24))
        self.assertEqual(parse_screenshot_name(no_position[1]).taken_at, datetime(2026, 9, 1, 20, 24))
        invalid = [
            "not-a-screenshot.png",
            "2026-08-21[23-24]_14.28 (0).jpg",
            "2026-13-40[23-24]_14.28 (0).png",
            "2026-08-21[23-24]_1, 2_1, 2, 3, 4_1.0 (0).png",
            "2026-08-21[23-24]_1, 2, 3_0, 0, 0, 0_1.0 (0).png",
            "2026-08-21[23-24]_abc (0).png",
            "2026-08-21[23-24]_nan, 2, 3_1, 2, 3, 4_1.0 (0).png",
        ]
        for name in invalid:
            self.assertIsInstance(parse_screenshot_name(name), InvalidName, name)

    def test_calibration_validation_and_basemap(self):
        calibration = self._radar_calibration()
        self.assertEqual(calibration.logical_size, (885.0, 851.0))
        self.assertEqual(calibration.floor, "outdoor")
        point = calibration.world_to_map(100.5, 200.25)
        self.assertAlmostEqual(point.x(), 100.5)
        self.assertAlmostEqual(point.y(), 200.25)
        self.assertIsNone(calibration.world_to_map(601.0, 0.0))
        self.assertIsNone(calibration.world_to_map(0.0, -601.0))
        self.assertIsNone(calibration.world_to_map(float("nan"), 0.0))
        scaled = self._radar_calibration(
            affine=[0.5, 0.25, 10.0, -0.1, 0.4, 20.0], yaw_offset_deg=15.0
        )
        mapped = scaled.world_to_map(100.0, 200.0)
        self.assertAlmostEqual(mapped.x(), 0.5 * 100 + 0.25 * 200 + 10)
        self.assertAlmostEqual(mapped.y(), -0.1 * 100 + 0.4 * 200 + 20)
        narrow = self._radar_calibration(map_bounds=[0.0, 0.0, 50.0, 50.0])
        self.assertIsNone(narrow.world_to_map(100.0, 100.0))
        bad_cases = [
            {"affine": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]},
            {"affine": [1.0, 2.0, 3.0]},
            {"schema": 2},
            {"world_bounds": [600.0, -600.0, 600.0, 600.0]},
            {"basemap": {"key": "", "file": "a.svg", "version": "v1", "logical_size": [10, 10]}},
            {"basemap": {"key": "k", "file": "a.svg", "version": "v1", "logical_size": [0, 10]}},
            {"yaw_offset_deg": float("inf")},
        ]
        for overrides in bad_cases:
            data = {
                "schema": 1, "map_id": "interchange-outdoor", "floor": "outdoor",
                "basemap": {"key": "k", "file": "a.svg", "version": "v", "logical_size": [10, 10]},
                "affine": [1, 0, 0, 0, 1, 0], "yaw_offset_deg": 0.0,
                "world_bounds": [-1, -1, 1, 1], "map_bounds": [0, 0, 10, 10],
            }
            data.update(overrides)
            with self.assertRaises(CalibrationError):
                parse_calibration(data)
        path = self.folder / "calibration.json"
        path.write_text(json.dumps({"schema": 1, "map_id": "m"}), encoding="utf-8")
        with self.assertRaises(CalibrationError):
            load_calibration(path)
        with self.assertRaises(CalibrationError):
            load_calibration(self.folder / "missing.json")
        valid_path = self.folder / "valid-calibration.json"
        valid_data = {
            "schema": 1, "map_id": "interchange-outdoor", "floor": "outdoor",
            "basemap": {"key": "k", "file": "interchange-outdoor-preview.svg",
                        "version": "v", "logical_size": [885, 851]},
            "affine": [1, 0, 0, 0, 1, 0], "yaw_offset_deg": 0.0,
            "world_bounds": [-600, -600, 600, 600], "map_bounds": [0, 0, 885, 851],
        }
        valid_path.write_text(json.dumps(valid_data), encoding="utf-8")
        loaded = load_calibration(valid_path)
        self.assertEqual(loaded.map_id, "interchange-outdoor")
        bundled = resolve_basemap(loaded, None)
        self.assertEqual(bundled, interchange_map_dir() / "interchange-outdoor-preview.svg")
        missing_cal = self._radar_calibration(
            basemap={"key": "k", "file": "missing.svg", "version": "v1", "logical_size": [885, 851]}
        )
        cache_root = self.folder / "basemap-cache"
        self.assertIsNone(resolve_basemap(missing_cal, cache_root))
        cache_path = basemap_cache_path(cache_root, missing_cal)
        self.assertEqual(
            cache_path,
            cache_root / "tarkov" / "basemaps" / "interchange-outdoor" / "v1" / "missing.svg",
        )
        cache_path.parent.mkdir(parents=True)
        cache_path.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
        self.assertEqual(resolve_basemap(missing_cal, cache_root), cache_path)

    def test_watcher_baseline_stability_retry_and_fake_png(self):
        directory = self.folder / "captures"
        directory.mkdir()
        baseline = directory / "2026-08-21[23-24]_14.28 (0).png"
        baseline.write_bytes(b"this is not a real png")  # 只验证不看内容
        watcher = ScreenshotWatcher(directory, poll_ms=600000, stability_ms=200, retry_ms=600000)
        self.addCleanup(watcher.stop)
        seen = []
        availability = []
        watcher.discovered.connect(seen.append)
        watcher.availability_changed.connect(availability.append)
        self.assertFalse(watcher.running)
        watcher.start()
        watcher.start()
        self.assertTrue(watcher.running)
        self.assertTrue(watcher.available)
        self.assertEqual(availability, [True])
        watcher.scan(now=1.0)
        self.assertEqual(seen, [])
        new_png = directory / (
            "2026-08-21[23-41]_-309.03, 24.75, -86.53_-0.04450, 0.24634, -0.01259, -0.96808_16.82 (0).png"
        )
        new_png.write_bytes(b"still not a png")
        watcher.scan(now=2.0)
        self.assertEqual(seen, [])
        watcher.scan(now=2.1)
        self.assertEqual(seen, [])
        watcher.scan(now=2.25)
        self.assertEqual([item.name for item in seen], [new_png.name])
        self.assertEqual(seen[0].path, new_png)
        self.assertAlmostEqual(seen[0].mtime, new_png.stat().st_mtime, places=3)
        # 写入不稳定（大小变化）时继续等待
        unstable = directory / "2026-12-15[17-06] (0).png"
        unstable.write_bytes(b"a")
        watcher.scan(now=3.0)
        unstable.write_bytes(b"ab")
        watcher.scan(now=3.1)
        watcher.scan(now=3.5)
        self.assertEqual([item.name for item in seen], [new_png.name])
        watcher.scan(now=4.0)
        self.assertEqual([item.name for item in seen], [new_png.name, unstable.name])
        # 目录被删除 → 不可用，恢复后重建基线
        shutil.rmtree(directory)
        watcher.scan(now=5.0)
        self.assertFalse(watcher.available)
        self.assertEqual(availability[-1], False)
        directory.mkdir()
        stale_file = directory / "2026-12-15[17-06] (1).png"
        stale_file.write_bytes(b"old")
        watcher.scan(now=6.0)
        self.assertEqual([item.name for item in seen], [new_png.name, unstable.name])
        watcher._retry()
        self.assertTrue(watcher.available)
        self.assertEqual(availability[-1], True)
        watcher.scan(now=7.0)
        self.assertEqual([item.name for item in seen], [new_png.name, unstable.name])
        fresh = directory / "2026-12-16[14-48]_516.93, 27.89, 70.90_0.00383, 0.77416, 0.00468, -0.63297_11.68 (0).png"
        fresh.write_bytes(b"fake png bytes")
        watcher.scan(now=8.0)
        watcher.scan(now=8.25)
        watcher.scan(now=8.5)
        self.assertEqual([item.name for item in seen], [new_png.name, unstable.name, fresh.name])
        watcher.stop()
        watcher.stop()
        self.assertFalse(watcher.running)

    def test_radar_model_states_priority_timeout_and_log(self):
        clock = [1000.0]
        log_path = self.folder / "logs" / "radar.log"
        model = RadarModel(clock=lambda: clock[0], log_path=log_path, position_timeout_s=300.0)
        model.set_map("interchange-outdoor")
        model.set_calibration(self._radar_calibration(yaw_offset_deg=10.0))
        self.assertEqual(model.state, RadarState.LISTENING_UNAVAILABLE)
        model.set_radar_enabled(True)
        self.assertEqual(model.state, RadarState.WAITING)
        states = []
        model.state_changed.connect(states.append)

        def file(name):
            return ScreenshotFile(path=self.folder / name, name=name, mtime=time.time())

        located_name = "2026-12-16[14-48]_100.00, 27.89, 70.90_0.00000, 0.70711, 0.00000, 0.70711_11.68 (0).png"
        model.handle_file(file(located_name))
        self.assertEqual(model.state, RadarState.LOCATED)
        self.assertIsNotNone(model.fix)
        self.assertAlmostEqual(model.fix.px, 100.0)
        self.assertAlmostEqual(model.fix.py, 70.9)
        self.assertAlmostEqual(model.fix.yaw, (90.0 + 10.0) % 360.0, places=4)
        self.assertEqual(model.fix.taken_at, datetime(2026, 12, 16, 14, 48))

        # 格式异常不改变定位状态，只给出弱提示并去重/限流
        invalid = "bogus-screenshot.png"
        model.handle_file(file(invalid))
        self.assertEqual(model.state, RadarState.LOCATED)
        self.assertEqual(model.warning, WARNING_TEXT)
        model.handle_file(file(invalid))
        log_lines = log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(sum("event=invalid_name" in line for line in log_lines), 1)
        self.assertEqual(sum(f"file={invalid}" in line for line in log_lines), 1)
        self.assertNotIn(str(self.folder), log_path.read_text(encoding="utf-8"))
        # 无位置形态（主菜单）
        model.handle_file(file("2026-12-15[17-06] (0).png"))
        self.assertEqual(model.state, RadarState.NO_POSITION)
        self.assertIsNone(model.fix)
        self.assertEqual(model.warning, "")
        # 越界/疑似错图优先级高于过期
        model.handle_file(file(
            "2026-12-16[14-49]_900.00, 27.47, 62.72_0.00980, -0.98316, 0.06300, 0.17128_11.72 (0).png"
        ))
        self.assertEqual(model.state, RadarState.OUT_OF_BOUNDS)
        self.assertIsNone(model.fix)
        # 再次定位后超时 → 过期（保留朝向，fix.stale=True）
        model.handle_file(file(located_name))
        self.assertEqual(model.state, RadarState.LOCATED)
        clock[0] += 301.0
        model.refresh()
        self.assertEqual(model.state, RadarState.STALE)
        self.assertTrue(model.fix.stale)
        self.assertAlmostEqual(model.fix.yaw, 100.0, places=4)
        # 新有效位置恢复已定位
        clock[0] += 1.0
        newer = "2026-12-16[14-53]_200.00, 19.48, 100.00_0.00000, 0.70711, 0.00000, 0.70711_12.18 (0).png"
        model.handle_file(file(newer))
        self.assertEqual(model.state, RadarState.LOCATED)
        self.assertFalse(model.fix.stale)
        self.assertAlmostEqual(model.fix.px, 200.0)
        # 监听不可用优先于其它状态
        model.set_directory_available(False)
        self.assertEqual(model.state, RadarState.LISTENING_UNAVAILABLE)
        model.set_directory_available(True)
        self.assertEqual(model.state, RadarState.WAITING)
        # 雷达关闭后忽略新文件
        model.set_radar_enabled(False)
        model.handle_file(file(located_name))
        self.assertEqual(model.state, RadarState.LISTENING_UNAVAILABLE)
        model.set_radar_enabled(True)
        model.set_position_timeout(30)
        model.handle_file(file(located_name))
        clock[0] += 31.0
        model.refresh()
        self.assertEqual(model.state, RadarState.STALE)
        # 切换地图清空标定与位置
        model.set_map("other-map")
        self.assertIsNone(model.calibration)
        self.assertEqual(model.state, RadarState.WAITING)
        self.assertIn(RadarState.STALE, states)

    def test_foreground_guard_and_hotkey_accept(self):
        guard = ForegroundGuard(process_names=frozenset({"EscapeFromTarkov.exe"}))
        self.assertTrue(guard.allows(lambda: "escapefromtarkov.exe"))
        self.assertTrue(guard.allows(lambda: "EscapeFromTarkov.exe"))
        self.assertFalse(guard.allows(lambda: "chrome.exe"))
        self.assertFalse(guard.allows(lambda: None))
        self.assertFalse(guard.allows(lambda: ""))

        def broken():
            raise RuntimeError("probe failed")

        self.assertFalse(guard.allows(broken))
        self.assertTrue(guard.allows(current_process_name))
        self.assertFalse(
            ForegroundGuard(frozenset({"escapefromtarkov.exe"}), allow_self=False).allows(
                current_process_name
            )
        )
        calls = []
        receiver = HotkeyReceiver(lambda: calls.append(True))
        receiver.accept = lambda: False
        receiver._fire()
        self.assertEqual(calls, [])
        receiver.accept = lambda: True
        receiver._fire()
        self.assertEqual(calls, [True])
        receiver.accept = broken
        with self.assertLogs("raven.hotkey", level="ERROR"):
            receiver._fire()
        self.assertEqual(calls, [True])

    def test_unregister_cancels_queued_shortcut(self):
        callback = Mock()
        receiver = HotkeyReceiver(callback)
        receiver.pending.start()
        self.assertTrue(receiver.pending.isActive())
        receiver.unregister()
        QApplication.processEvents()
        callback.assert_not_called()

    def test_radar_overlay_flags_edit_badges_and_basemap(self):
        prefs = Preferences(self.folder / "radar-prefs.json")
        overlay = RadarOverlay(prefs, self.folder / "radar-cache")
        self.addCleanup(overlay.close)
        self.assertEqual(overlay.windowTitle(), "RAVEN 塔科夫小地图")
        self.assertEqual(overlay.windowFlags() & LOCKED_FLAGS, LOCKED_FLAGS)
        self.assertTrue(overlay.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertFalse(overlay.editing)
        clock = [1000.0]
        model = RadarModel(clock=lambda: clock[0])
        model.set_map("interchange-outdoor")
        model.set_calibration(self._radar_calibration())
        overlay.set_model(model)
        self.assertEqual(overlay.badge_text(), BADGE_TEXTS[RadarState.LISTENING_UNAVAILABLE])
        model.set_radar_enabled(True)
        self.assertEqual(overlay.badge_text(), "等待位置：进入对局后按游戏截图键")

        def deliver(name):
            model.handle_file(ScreenshotFile(path=self.folder / name, name=name, mtime=time.time()))

        located = "2026-12-16[14-48]_442.50, 27.89, 425.50_0.00000, 0.70711, 0.00000, 0.70711_11.68 (0).png"
        deliver(located)
        self.assertEqual(model.state, RadarState.LOCATED)
        self.assertEqual(overlay.badge_text(), "位置时间 14:48")
        deliver("2026-12-15[17-06] (0).png")
        self.assertEqual(overlay.badge_text(), "当前不在对局内")
        deliver("2026-12-16[14-49]_900.00, 27.47, 62.72_0.00980, -0.98316, 0.06300, 0.17128_11.72 (0).png")
        self.assertEqual(overlay.badge_text(), "位置不在此地图范围，请检查所选地图或标定")
        deliver(located)
        clock[0] += 301.0
        model.refresh()
        self.assertEqual(overlay.badge_text(), "位置已过期（超过 5 分钟）")
        deliver(located)
        self.assertEqual(overlay.badge_text(), "位置时间 14:48")
        deliver("bogus.png")
        self.assertEqual(overlay.badge_text(), "位置时间 14:48")
        self.assertEqual(overlay._warning, WARNING_TEXT)
        self.assertEqual(format_minutes(300), "5")
        self.assertEqual(format_minutes(90), "1.5")
        self.assertEqual(format_minutes(10), "1")

        # 编辑态：去掉穿透/不接收焦点标志、显示控制条与手柄；锁定后恢复
        overlay.setGeometry(40, 50, 360, 360)
        overlay.show()
        overlay.edit()
        self.assertTrue(overlay.editing)
        flags = overlay.windowFlags()
        self.assertFalse(flags & Qt.WindowType.WindowTransparentForInput)
        self.assertFalse(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(flags & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(overlay.controls.isVisible())
        self.assertTrue(overlay.grip.isVisible())
        overlay.resize(300, 320)
        overlay.lock()
        self.assertFalse(overlay.editing)
        self.assertTrue(overlay.isVisible())
        self.assertEqual(overlay.windowFlags() & LOCKED_FLAGS, LOCKED_FLAGS)
        self.assertFalse(overlay.controls.isVisible())
        stored = prefs.tarkov_overlay()
        self.assertEqual(stored["geometry"], [40, 50, 300, 320])
        self.assertTrue(stored["locked"])
        # 显示/隐藏切换不清除监听（监听由模型控制）
        self.assertFalse(overlay.toggle_visibility())
        self.assertFalse(overlay.isVisible())
        self.assertTrue(overlay.toggle_visibility())
        self.assertTrue(overlay.isVisible())
        overlay.hide_radar()
        self.assertFalse(overlay.isVisible())
        overlay.show()

        # 无标定时仍显示默认底图与标记，仅不绘制玩家
        model_no_cal = RadarModel()
        model_no_cal.set_map("interchange-outdoor")
        model_no_cal.set_radar_enabled(True)
        no_cal_overlay = RadarOverlay(prefs, self.folder / "radar-cache")
        self.addCleanup(no_cal_overlay.close)
        no_cal_overlay.set_marker_source(
            lambda: [MapMarker("extracts", "测试点", 442.5, 425.5, "pmc", "m1")]
        )
        no_cal_overlay.set_model(model_no_cal)
        self.assertFalse(no_cal_overlay.basemap_missing)
        self.assertEqual(no_cal_overlay._view_size(), (885.0, 851.0))
        no_cal_overlay.resize(360, 360)
        no_cal_overlay.show()
        grabbed = no_cal_overlay.grab().toImage()
        self.assertEqual(grabbed.deviceIndependentSize().width(), 360)
        pixel_ratio = grabbed.devicePixelRatio()

        def color_at(x, y):
            return grabbed.pixelColor(round(x * pixel_ratio), round(y * pixel_ratio)).name()

        self.assertEqual(color_at(176, 180), "#4fd8c6")
        self.assertEqual(color_at(180, 180), "#0b1116")
        self.assertEqual(color_at(10, 300), "#0e1215")

        # 底图缺失 → 卡片 + 重试按钮；缓存出现后重试恢复
        missing = self._radar_calibration(
            basemap={"key": "k", "file": "missing.svg", "version": "v1", "logical_size": [885, 851]}
        )
        cache_root = self.folder / "missing-cache"
        missing_prefs = Preferences(self.folder / "missing-prefs.json")
        missing_overlay = RadarOverlay(missing_prefs, cache_root)
        self.addCleanup(missing_overlay.close)
        missing_model = RadarModel()
        missing_model.set_map("interchange-outdoor")
        missing_model.set_calibration(missing)
        missing_model.set_radar_enabled(True)
        missing_overlay.set_model(missing_model)
        self.assertTrue(missing_overlay.basemap_missing)
        self.assertEqual(MISSING_BASEMAP_TEXT, "底图未缓存：请联网下载或检查缓存目录")
        missing_overlay.show()
        missing_overlay.edit()
        self.assertTrue(missing_overlay.retry_button.isVisible())
        cache_path = basemap_cache_path(cache_root, missing)
        cache_path.parent.mkdir(parents=True)
        cache_path.write_text(
            (interchange_map_dir() / "interchange-outdoor-preview.svg").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        missing_overlay.retry_basemap()
        self.assertFalse(missing_overlay.basemap_missing)
        self.assertFalse(missing_overlay.retry_button.isVisible())
        self.assertIsNotNone(missing_overlay._basemap_pixmap)

    def test_radar_overlay_edit_removes_native_click_through_after_lock(self):
        if QApplication.platformName() != "windows":
            self.skipTest("需要 Windows 原生 Qt 平台")

        overlay = RadarOverlay()
        self.addCleanup(overlay.close)
        get_window_style = ctypes.WinDLL("user32").GetWindowLongW
        get_window_style.argtypes = (wintypes.HWND, ctypes.c_int)
        ex_style_index = -20
        click_through_and_no_activate = 0x00000020 | 0x08000000

        overlay.show()
        overlay.edit()
        overlay.lock()
        locked_style = get_window_style(int(overlay.winId()), ex_style_index)
        self.assertEqual(locked_style & click_through_and_no_activate, click_through_and_no_activate)
        overlay.edit()
        edit_style = get_window_style(int(overlay.winId()), ex_style_index)
        self.assertEqual(edit_style & click_through_and_no_activate, 0)

    def test_radar_overlay_compact_edit_menu_keeps_close_available(self):
        overlay = RadarOverlay()
        self.addCleanup(overlay.close)
        closed = Mock()
        overlay.close_requested.connect(closed)
        overlay.resize(120, 180)
        overlay.edit()
        self.assertTrue(overlay.actions_button.isVisible())
        self.assertFalse(overlay.close_button.isVisible())
        actions = {action.text(): action for action in overlay.actions_button.menu().actions()}
        actions["关闭小地图"].trigger()
        closed.assert_called_once_with()
        overlay.set_mode("overview")
        self.assertFalse(actions["回到玩家"].isEnabled())
        overlay.resize(360, 360)
        self.assertFalse(overlay.actions_button.isVisible())
        self.assertTrue(overlay.close_button.isVisible())

    def test_radar_overlay_follow_pan_zoom_and_geometry(self):
        prefs = Preferences(self.folder / "gesture-prefs.json")
        overlay = RadarOverlay(prefs, self.folder / "gesture-cache")
        self.addCleanup(overlay.close)
        model = RadarModel()
        model.set_map("interchange-outdoor")
        model.set_calibration(self._radar_calibration())
        model.set_radar_enabled(True)
        overlay.set_model(model)
        overlay.setGeometry(30, 30, 360, 360)
        overlay.show()
        self.assertAlmostEqual(overlay.zoom, 2.5)
        self.assertEqual(overlay.zoom_label.text(), "250%")
        # 无位置时回退整图居中
        waiting_view = overlay._current_view()
        self.assertAlmostEqual(waiting_view.scale, 360.0 / 885.0, places=5)
        self.assertAlmostEqual(waiting_view.center.x(), 442.5, places=2)
        self.assertAlmostEqual(waiting_view.center.y(), 425.5, places=2)
        located = "2026-12-16[14-48]_442.50, 27.89, 425.50_0.00000, 0.70711, 0.00000, 0.70711_11.68 (0).png"
        model.handle_file(ScreenshotFile(path=self.folder / located, name=located, mtime=time.time()))
        overlay.edit()
        self.assertTrue(overlay.follow)
        view = overlay._current_view()
        self.assertAlmostEqual(view.center.x(), 442.5, places=2)
        self.assertAlmostEqual(view.center.y(), 425.5, places=2)
        self.assertAlmostEqual(view.scale, waiting_view.scale * 2.5, places=4)
        # 窗口改大小保持地图比例（只改可见范围）
        overlay.resize(480, 480)
        resized = overlay._current_view()
        self.assertAlmostEqual(resized.scale, view.scale, places=5)
        self.assertAlmostEqual(resized.center.x(), 442.5, places=2)
        self.assertGreater(480.0 / resized.scale, 360.0 / view.scale)
        overlay._apply_zoom(2.0, QPointF(10, 10))
        self.assertAlmostEqual(overlay.zoom, 5.0, places=4)
        self.assertEqual(overlay.zoom_label.text(), "500%")
        self.assertTrue(overlay.follow)
        zoomed = overlay._current_view()
        self.assertAlmostEqual(zoomed.center.x(), 442.5, places=2)
        self.assertAlmostEqual(zoomed.scale, view.scale * 2.0, places=3)

        def mouse(kind, pos, button, buttons):
            global_pos = QPointF(overlay.mapToGlobal(pos.toPoint()))
            return QMouseEvent(kind, pos, global_pos, button, buttons, Qt.KeyboardModifier.NoModifier)

        overlay.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, QPointF(100, 100),
                                      Qt.MouseButton.RightButton, Qt.MouseButton.RightButton))
        self.assertFalse(overlay.follow)
        before = overlay._current_view()
        overlay.mouseMoveEvent(mouse(QEvent.Type.MouseMove, QPointF(130, 110),
                                     Qt.MouseButton.NoButton, Qt.MouseButton.RightButton))
        after = overlay._current_view()
        self.assertAlmostEqual(after.center.x(), before.center.x() - 30.0 / before.scale, places=2)
        self.assertAlmostEqual(after.center.y(), before.center.y() - 10.0 / before.scale, places=2)
        overlay.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, QPointF(130, 110),
                                        Qt.MouseButton.RightButton, Qt.MouseButton.NoButton))
        self.assertFalse(overlay.follow)
        modes = []
        overlay.mode_changed.connect(modes.append)
        overlay.set_mode("overview")
        overlay.set_mode("overview")
        overlay.set_mode("invalid")
        self.assertEqual(modes, ["overview"])
        self.assertEqual(overlay.zoom_label.text(), "全图")
        self.assertFalse(overlay.follow_button.isEnabled())
        restored = RadarOverlay(Preferences(prefs.path), self.folder / "gesture-cache")
        self.addCleanup(restored.close)
        self.assertEqual(restored.mode, "overview")

        overlay.resize(480, 240)
        overview = overlay._current_view()
        self.assertAlmostEqual(overview.scale, 240.0 / 851.0)
        self.assertEqual(overview.center, QPointF(442.5, 425.5))
        self.assertAlmostEqual(overview.to_screen(0, 0).y(), 0)
        self.assertAlmostEqual(overview.to_screen(885, 851).y(), 240)
        overlay._apply_zoom(2.0, QPointF(10, 10))
        overlay.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, QPointF(100, 100),
                                      Qt.MouseButton.RightButton, Qt.MouseButton.RightButton))
        self.assertFalse(overlay._panning)
        self.assertFalse(overlay.follow)
        self.assertEqual(overlay.zoom, 5.0)
        self.assertEqual(overlay._free_center, after.center)

        moved = located.replace("14-48", "14-49").replace("442.50", "320.00")
        model.handle_file(ScreenshotFile(path=self.folder / moved, name=moved, mtime=time.time()))
        self.assertEqual(overlay._current_view(), overview)
        self.assertEqual(model.fix.px, 320.0)
        overlay.set_mode("local")
        self.assertEqual(modes, ["overview", "local"])
        self.assertTrue(overlay.follow)
        self.assertEqual(overlay.zoom, 5.0)
        self.assertEqual(overlay._current_view().center, QPointF(320, 425.5))

        overlay.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, QPointF(100, 100),
                                      Qt.MouseButton.RightButton, Qt.MouseButton.RightButton))
        overlay.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, QPointF(100, 100),
                                        Qt.MouseButton.RightButton, Qt.MouseButton.NoButton))
        self.assertFalse(overlay.follow)
        overlay.mouseDoubleClickEvent(mouse(QEvent.Type.MouseButtonDblClick, QPointF(80, 80),
                                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        self.assertTrue(overlay.follow)
        self.assertAlmostEqual(overlay._current_view().center.x(), 320.0, places=2)
        overlay.set_mode("overview")
        overlay.reset_layout()
        self.assertEqual(overlay.mode, "local")
        self.assertEqual(Preferences(prefs.path).tarkov_overlay()["mode"], "local")
        self.assertTrue(overlay.follow)
        self.assertAlmostEqual(overlay.zoom, 2.5)
        self.assertEqual(overlay.zoom_label.text(), "250%")
        screen = overlay.screen() or self.app.primaryScreen()
        expected = default_radar_geometry(screen)
        self.assertEqual(overlay.geometry(), expected)
        stored = prefs.tarkov_overlay()
        self.assertEqual(stored["geometry"], [expected.x(), expected.y(), expected.width(), expected.height()])
        self.assertTrue(stored["follow"])
        self.assertAlmostEqual(stored["zoom"], 2.5)
        self.assertEqual(overlay._current_view().scale, 360.0 / 885.0 * 2.5)
        # 缩放上下限
        overlay._apply_zoom(1000.0, QPointF(180, 180))
        self.assertAlmostEqual(overlay.zoom, 10.0)
        overlay._apply_zoom(0.0001, QPointF(180, 180))
        self.assertAlmostEqual(overlay.zoom, 0.5)
        # 几何记忆与回退
        screens = self.app.screens()
        primary = screens[0]
        available = primary.availableGeometry()
        fallback = resolve_remembered_geometry([99999, 99999, 360, 360], screens)
        self.assertEqual(fallback, default_radar_geometry(primary))
        remembered = resolve_remembered_geometry(
            [available.x() + 40, available.y() + 30, 360, 360], screens
        )
        self.assertEqual(remembered.x(), available.x() + 40)
        self.assertEqual(remembered.width(), 360)
        oversized = resolve_remembered_geometry(
            [available.x(), available.y(), 100000, 100000], screens
        )
        self.assertLessEqual(oversized.width(), max(120, int(available.width() * 0.8)))

    def test_radar_shortcut_settings_and_screenshot_directory_sync(self):
        path = self.folder / "radar-preferences.json"
        prefs = Preferences(path)
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        page = window.settings
        shell = window.tarkov_shell

        self.assertEqual(
            set(page.shortcut_editors),
            {"overlay_hotkey", "overlay_edit_hotkey", "quick_mark_hotkey",
             "quick_mark_remove_hotkey", "quick_mark_clear_hotkey"},
        )
        self.assertEqual(set(shell.shortcut_editors), set(TARKOV_SHORTCUTS))
        for key, default in TARKOV_SHORTCUTS.items():
            self.assertEqual(shell.shortcut_editors[key].keySequence(), QKeySequence(default))

        key = "radar_mode_hotkey"
        requested = []
        shell.shortcut_requested.connect(lambda key, label: requested.append((key, label)))
        shell.shortcut_editors[key].setKeySequence(QKeySequence(TARKOV_SHORTCUTS["radar_toggle_hotkey"]))
        shell._apply_shortcut(key)
        self.assertIn("重复", shell.shortcut_feedback[key].text())
        self.assertEqual(requested, [])

        self.assertTrue(prefs.set_option("overlay_hotkey", "M"))
        shell.shortcut_editors[key].setKeySequence(QKeySequence("M"))
        shell._apply_shortcut(key)
        self.assertEqual(requested, [(key, "M")])
        self.assertTrue(prefs.set_module_option("tarkov", *requested[-1]))
        self.assertEqual(Preferences(path).module_option("tarkov", key), "M")
        shell._reset_shortcut(key)
        self.assertEqual(requested[-1], (key, TARKOV_SHORTCUTS[key]))

        self.assertFalse(hasattr(page, "screenshot_dir_label"))
        folder = str(self.folder / "captures")
        shell.screenshot_dir_edit.setText(folder)
        shell._save_screenshot_dir()
        self.assertEqual(Preferences(path).module_option("tarkov", "screenshot_dir"), folder)
        self.assertIn(folder, shell.screenshot_dir_feedback.text())
        shell._reset_screenshot_dir()
        self.assertEqual(prefs.module_option("tarkov", "screenshot_dir"), "")
        self.assertIn(str(default_screenshot_directory()), shell.screenshot_dir_feedback.text())

    def test_legacy_shortcuts_migrate_to_tarkov_module(self):
        path = self.folder / "legacy-shortcuts.json"
        path.write_text(json.dumps({"options": {
            "overlay_hotkey": "M",
            "radar_mode_hotkey": "Ctrl+Shift+K",
            "radar_edit_hotkey": "invalid shortcut",
        }}), encoding="utf-8")
        prefs = Preferences(path)
        self.assertEqual(prefs.options["overlay_hotkey"], "M")
        self.assertEqual(prefs.module_option("tarkov", "overlay_hotkey"), "M")
        self.assertEqual(prefs.module_option("tarkov", "radar_mode_hotkey"), "Ctrl+Shift+K")
        self.assertEqual(prefs.module_option("tarkov", "radar_edit_hotkey"), TARKOV_SHORTCUTS["radar_edit_hotkey"])
        self.assertTrue(prefs.save())
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("radar_mode_hotkey", stored["options"])
        self.assertEqual(stored["modules"]["tarkov"]["radar_mode_hotkey"], "Ctrl+Shift+K")

    def test_tarkov_settings_and_overlay_storage(self):
        prefs = Preferences(self.folder / "tarkov-settings.json")
        window = ReferenceWindow(self.cards, prefs)
        self.addCleanup(window.close)
        shell = window.tarkov_shell
        self.assertIsNotNone(shell.timeout_spin)
        shell.timeout_spin.setValue(450)
        self.assertEqual(prefs.module_option("tarkov", "position_timeout_s"), 450)
        shell.overlay_markers_check.click()
        self.assertFalse(prefs.tarkov_overlay()["show_markers"])
        target_dir = self.folder / "my-captures"
        shell.screenshot_dir_edit.setText(str(target_dir))
        shell._save_screenshot_dir()
        self.assertEqual(prefs.module_option("tarkov", "screenshot_dir"), str(target_dir))
        self.assertIn(str(target_dir), shell.screenshot_dir_feedback.text())
        shell._reset_screenshot_dir()
        self.assertEqual(prefs.module_option("tarkov", "screenshot_dir"), "")
        key = "overlay_hotkey"
        editor = shell.shortcut_editors[key]
        self.assertEqual(editor.keySequence().toString(), OVERLAY_HOTKEY_LABEL)
        editor.setKeySequence(QKeySequence())
        shell._apply_shortcut(key)
        self.assertIn("无效", shell.shortcut_feedback[key].text())

        self.assertTrue(prefs.set_option(key, "Ctrl+Shift+L"))
        self.assertTrue(prefs.set_module_option("tarkov", key, "Ctrl+Shift+J"))
        self.assertEqual(window.settings.shortcut_editors[key].keySequence().toString(), "Ctrl+Shift+L")
        self.assertEqual(editor.keySequence().toString(), "Ctrl+Shift+J")
        restored = Preferences(prefs.path)
        self.assertEqual(restored.module_option("tarkov", "position_timeout_s"), 450)
        self.assertFalse(restored.tarkov_overlay()["show_markers"])
        self.assertEqual(restored.options[key], "Ctrl+Shift+L")
        self.assertEqual(restored.module_option("tarkov", key), "Ctrl+Shift+J")
        # 偏好清洗：非法字段回退默认值
        broken = self.folder / "broken-tarkov.json"
        broken.write_text(json.dumps({"modules": {"tarkov": {
            "position_timeout_s": 5,
            "screenshot_dir": 123,
            "overlay": {"zoom": 99, "geometry": [1, 2], "show_markers": "yes",
                        "layer_visibility": {"extracts": False, "transits": "x"}},
        }}}), encoding="utf-8")
        cleaned = Preferences(broken)
        self.assertEqual(cleaned.module_option("tarkov", "position_timeout_s"), 300)
        self.assertEqual(cleaned.module_option("tarkov", "screenshot_dir"), "")
        self.assertEqual(cleaned.tarkov_overlay()["zoom"], 2.5)
        self.assertEqual(cleaned.tarkov_overlay()["mode"], "local")
        self.assertIsNone(cleaned.tarkov_overlay()["geometry"])
        self.assertTrue(cleaned.tarkov_overlay()["show_markers"])
        self.assertFalse(cleaned.tarkov_overlay()["layer_visibility"]["extracts"])
        self.assertTrue(cleaned.tarkov_overlay()["layer_visibility"]["transits"])
        self.assertEqual(default_screenshot_directory().name, "Screenshots")
