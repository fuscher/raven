import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QGraphicsPixmapItem
from PySide6.QtCore import QBuffer, QIODevice, Qt, QUrl
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtNetwork import QNetworkReply

from raven.cache_panel import CachePanel
from raven.hotkey import HOTKEY_LABEL, shortcut_codes
from raven.images import ImageCache, image_info_url, image_url
from raven.library import CATEGORY_TREE, Preferences, load_cards
from raven.map_art import MAP_BOUNDS
from raven.map_page import MapPage
from raven.wiki import WikiCache, extract, introduction, validate
from raven.wiki_map import (
    WIKI_BOUNDS,
    WikiMapCache,
    background_info,
    is_png,
    map_identity,
    parse_markers,
)
from raven.windows import ReferenceWindow, STYLE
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

    def test_category_menu(self):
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

        def find_action(menu, label):
            for action in menu.actions():
                if action.menu():
                    found = find_action(action.menu(), label)
                    if found:
                        return found
                elif action.data() and action.data()[0] == label:
                    return action
            return None

        ammo = find_action(window.section.menu(), "弹药")
        ammo.trigger()
        self.assertEqual(window.section.selected_label, "弹药")
        self.assertTrue(any(action.text().startswith("✓ ") for action in window.section.menu().actions()))
        ammo.trigger()
        self.assertEqual(window.section.text(), "全部分类")
        self.assertFalse(any(action.text().startswith("✓ ") for action in window.section.menu().actions()))

        counts = {
            "全部武器": 152, "步枪": 75, "手枪": 33, "霰弹枪": 22, "弓弩": 5,
            "近战武器": 6, "组合武器": 7, "特殊武器": 4,
            "弹药": 43,
            "全部装备": 80, "工具": 24, "消耗品": 40, "塔罗牌": 16,
            "全部目标": 18, "首领": 5, "野外目标": 2, "怪物": 11,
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
            self.assertEqual(destination.translated_card(first), source.translated_card(first))
            self.assertEqual(destination.translated_card(second).summary, "本机编辑")
            self.assertEqual(destination.translated_card(third), source.translated_card(third))
            self.assertEqual(Preferences(destination.path).translations, destination.translations)
            backup.write_text("{}", encoding="utf-8")
            with patch.object(target_panel, "show_backup_message") as error:
                target_panel.import_backup()
            self.assertEqual(error.call_args.args[0], "导入失败")
            self.assertEqual(destination.translated_card(first).wiki_revision, 12345)

    def test_translation_editor_updates_both_windows_and_reloads(self):
        prefs = Preferences(self.folder / "preferences.json")
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        mini = ReferenceWindow(self.cards, prefs, compact=True)
        panel = main.settings.translations
        panel.search.setText("Butcher")
        self.assertEqual(len(panel.matches), 1)
        card = panel.matches[0]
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
        self.assertIn("手动翻译测试", mini.reader.toPlainText())
        self.assertIn("补充说明测试", main.reader.toPlainText())
        self.assertIn("Targets/Butcher?oldid=12345", main.sources.text())
        self.assertEqual(Preferences(prefs.path).translated_card(card).wiki_revision, 12345)
        self.assertNotEqual(load_cards()[0].summary, "手动翻译测试")
        self.cache.changed.emit()
        self.assertIn("手动翻译测试", main.reader.toPlainText())
        main.close()
        mini.close()

    def test_shortcuts(self):
        self.assertEqual(shortcut_codes(HOTKEY_LABEL), (3, 0x78))
        self.assertEqual(shortcut_codes("Ctrl+Shift+K"), (6, ord("K")))
        self.assertEqual(shortcut_codes("F8"), (0, 0x77))
        for label in ("", "A", "Shift+R", "F12", "Ctrl+K, Ctrl+S", "Meta+J"):
            with self.assertRaises(ValueError, msg=label):
                shortcut_codes(label)

    def test_settings(self):
        path = self.folder / "preferences.json"
        path.write_text('{"favorites":["butcher"],"options":{"hotkey":"bad","topmost":0}}')
        prefs = Preferences(path)
        self.assertEqual(prefs.options["hotkey"], HOTKEY_LABEL)
        self.assertTrue(prefs.options["topmost"])
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        mini = ReferenceWindow(self.cards, prefs, compact=True)
        page = main.settings
        main.tabs.setCurrentWidget(main.map_page)
        main.settings_button.click()
        self.assertIs(main.tabs.currentWidget(), page)
        self.assertFalse(main.tabs.isTabVisible(main.tabs.indexOf(page)))
        main.settings_button.click()
        self.assertIs(main.tabs.currentWidget(), main.map_page)
        main.settings_button.click()
        main.tabs.setCurrentIndex(0)
        self.assertFalse(main.settings_button.isChecked())
        page.boxes["topmost"].click()
        self.assertFalse(mini.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        page.boxes["auto_cache"].click()
        requested = []
        page.shortcut_requested.connect(requested.append)
        page.editor.setKeySequence(QKeySequence("Ctrl+Shift+K"))
        page.apply()
        page.editor.setKeySequence(QKeySequence("A"))
        page.apply()
        page.reset()
        self.assertEqual(requested, ["Ctrl+Shift+K", HOTKEY_LABEL])
        prefs.set_option("hotkey", requested[0])
        restored = Preferences(path)
        self.assertFalse(restored.options["auto_cache"])
        self.assertEqual(restored.options["hotkey"], "Ctrl+Shift+K")
        self.assertEqual(restored.favorites, {"butcher"})
        main.close()
        mini.close()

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

    def test_windows(self):
        prefs = Preferences(self.folder / "preferences.json")
        main = ReferenceWindow(self.cards, prefs, cache=self.cache)
        compact = ReferenceWindow(self.cards, prefs, compact=True)
        for window in (main, compact):
            window.resize(window.minimumSize())
            window.show()
        self.app.processEvents()
        compact.page_buttons[0].click()
        self.assertEqual(compact.active_card, self.cards[-1])
        compact.tabs.setCurrentWidget(compact.map_page)
        self.assertTrue(compact.pager.isHidden())
        compact.tabs.setCurrentIndex(0)
        self.assertFalse(compact.pager.isHidden())
        main.section.set_category("首领")
        self.assertEqual(len(main.matches), 5)
        main.search.setText("SCRAPBEAK")
        main.favorite_button.click()
        compact.favorites_only.click()
        self.assertEqual(compact.active_card.id, "scrapbeak")
        compact.favorite_button.click()
        self.assertFalse(main.favorite_button.isChecked())
        self.assertTrue(compact.empty.isVisible())
        self.assertFalse(compact.page_buttons[1].isEnabled())
        main.search.setText("无匹配")
        self.assertIsNone(main.active_card)
        for window in (main, compact):
            window.favorites_only.setChecked(False)
            window.section.set_category("消耗品")
            window.search.setText("弹药箱")
            self.assertEqual(window.active_card.id, "consumable-ammo-box")
            window.section.set_category("工具")
            self.assertIsNone(window.active_card)
            window.search.setText("急救包")
            self.assertEqual(window.active_card.id, "tool-first-aid-kit")
            window.section.set_category("步枪")
            window.search.setText("Mosin-Nagant")
            self.assertTrue(window.matches)
            window.section.set_category("全部武器")
            window.search.setText("棒球棍")
            self.assertEqual(window.active_card.id, "weapon-baseball-bat")
            window.section.set_category("弹药")
            window.search.setText("达姆弹")
            self.assertEqual(window.active_card.wiki_key, "Ammo#Dumdum_Ammo")
        self.assertIn("Ammo?oldid=15590#Dumdum_Ammo", main.sources.text())
        self.assertTrue(main.artwork.isHidden())
        main.section.set_category("塔罗牌")
        main.search.setText("愚者")
        self.assertFalse(main.artwork.isHidden())
        self.assertIn("File:Tarot_Card_The_Fool.png", main.artwork.text())
        main.search.setText("地图集")
        self.assertIn("File:Consumable_Tarot_Card_The_Atlas.png", main.artwork.text())
        for window in (main, compact):
            window.close()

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
        window.close()

        empty = ImageCache(self.folder / "empty-images")
        placeholder = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        placeholder.show()
        placeholder.section.set_category("塔罗牌")
        placeholder.search.setText("愚者")
        self.app.processEvents()
        self.assertFalse(placeholder.preview.isHidden())
        self.assertEqual(placeholder.preview.text(), "点击获取全部塔罗牌牌面")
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
        self.assertFalse(window.preview.isHidden())
        self.assertEqual(window.preview.text(), "点击获取全部特质图标")
        with patch.object(empty, "request_group") as request_group:
            window.preview.clicked.emit()
            request_group.assert_called_once()
            cards, group = request_group.call_args.args
            self.assertEqual(group, "traits")
            self.assertEqual(len(cards), 87)
            self.assertTrue(all(card.wiki_image for card in cards))
        window.close()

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
            },
        }), encoding="utf-8")
        self.assertTrue(cache.load())

        prefs = Preferences(self.folder / "map-preferences.json")
        page = MapPage(prefs, False, maps=cache)
        self.assertTrue(page.wiki)
        self.assertEqual(page.view.bounds, WIKI_BOUNDS)
        self.assertIn(("wiki", "Compounds:0"), page.markers)
        self.assertEqual(page.meta[("wiki", "Compounds:0")]["name"], "爱丽丝农场")
        self.assertEqual(page.results.count(), 3)
        self.assertEqual(
            sum(isinstance(item, QGraphicsPixmapItem) for item in page.view.scene().items()),
            1,
        )
        self.assertEqual(page.legend.count(), 2)
        self.assertEqual(page.legend.item(0).text(), "据点  1")
        self.assertEqual(page.legend.item(1).text(), "出生点  2")
        self.assertEqual(page.cache_button.text(), "更新 Wiki 地图")
        self.assertIn("已缓存本机", page.cache_status.text())
        self.assertIn("CC BY-SA", page.cache_status.text())

        page.search.setText("爱丽丝")
        self.assertEqual(page.results.count(), 1)
        page.results.setCurrentItem(page.results.item(0))
        self.assertIn("Alice Farm", page.place_details.text())
        self.assertIn("Alice_Farm", page.wiki_link.text())

        page.legend.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertFalse(page.markers[("wiki", "Compounds:0")][0].isVisible())
        self.assertEqual(page.results.count(), 0)
        page.legend.item(0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(page.markers[("wiki", "Compounds:0")][0].isVisible())
        self.assertEqual(page.results.count(), 1)

        page.search.clear()
        page.legend.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(page.results.count(), 1)
        page.legend.item(1).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(page.results.count(), 3)

        prefs.add_pin("我的观察点", 500, 500, "stillwater")
        pin = next(iter(prefs.pins.values()))
        self.assertIn(("pin", pin.id), page.markers)
        page.search.setText("我的观察点")
        self.assertEqual(page.results.count(), 1)
        self.assertEqual(page.item_key(page.results.item(0)), ("pin", pin.id))

        compact = MapPage(prefs, True, maps=cache)
        self.assertTrue(compact.wiki)
        self.assertEqual(compact.view.bounds, WIKI_BOUNDS)
        self.assertIsNone(compact.cache_button)
        self.assertIsNone(compact.legend)
        self.assertIn(("wiki", "Compounds:0"), compact.markers)
        self.assertNotIn(("wiki", "Spawn_Points:0"), compact.markers)
        self.assertIn(("pin", pin.id), compact.markers)

        plain = MapPage(Preferences(self.folder / "plain-preferences.json"), False)
        self.assertFalse(plain.wiki)
        self.assertEqual(plain.view.bounds, MAP_BOUNDS)
        self.assertEqual(len(plain.markers), 16)
        self.assertTrue(plain.legend.isHidden())
        self.assertIsNone(plain.cache_button)
