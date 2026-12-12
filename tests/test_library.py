import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog
from PySide6.QtCore import QBuffer, QIODevice, Qt, QUrl
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtNetwork import QNetworkReply

from raven.cache_panel import CachePanel
from raven.hotkey import HOTKEY_LABEL, shortcut_codes
from raven.images import ImageCache, image_info_url, image_url
from raven.library import Preferences, load_cards
from raven.wiki import WikiCache, extract, introduction, validate
from raven.windows import ReferenceWindow, STYLE
from raven.translation_editor import ImportConfirmation, TranslationDialog, TranslationPanel, read_translation_backup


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
        self.assertEqual(len(self.cache.groups), 20)
        self.assertEqual(sum("武器" in card.filter_sections for card in self.cards), 152)
        self.assertEqual(len(self.cache.groups["弹药"]), 43)
        self.assertEqual(len(self.cache.groups["工具"]), 24)
        self.assertEqual(len(self.cache.groups["消耗品"]), 40)
        self.assertEqual(sum("消耗品" in card.filter_sections for card in self.cards), 56)
        self.assertEqual([len(self.cache.groups[key]) for key in ("猎人特质", "活动特质", "历史特质")],
                         [65, 12, 10])
        self.assertTrue({"doctor", "necromancer", "silent-killer", "serpent", "greyhound",
                         "packmule", "resilience", "lightfoot"} <=
                        {card.id for card in self.cache.groups["猎人特质"]})
        tarot = self.cache.groups["塔罗牌"]
        self.assertEqual(len(tarot), 16)
        self.assertEqual(len({card.wiki_image for card in tarot if card.wiki_image.startswith("File:")}), 16)
        for query in ("月亮", "The Moon", "地图集", "The Temperance"):
            with self.subTest(query=query):
                self.assertEqual(sum(card.matches(query) for card in tarot), 1)
        self.assertTrue(self.cards[0].matches("ＢＯＳＳ 屠戶"))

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
        main.section.setCurrentText("地图")
        self.assertEqual(len(main.matches), 4)
        main.search.setText("DESALLE")
        main.favorite_button.click()
        compact.favorites_only.click()
        self.assertEqual(compact.active_card.id, "desalle")
        compact.favorite_button.click()
        self.assertFalse(main.favorite_button.isChecked())
        self.assertTrue(compact.empty.isVisible())
        self.assertFalse(compact.page_buttons[1].isEnabled())
        main.search.setText("无匹配")
        self.assertIsNone(main.active_card)
        for window in (main, compact):
            window.favorites_only.setChecked(False)
            window.section.setCurrentText("消耗品")
            window.search.setText("月亮")
            self.assertEqual(window.active_card.id, "tarot-moon")
            window.section.setCurrentText("工具")
            self.assertIsNone(window.active_card)
            window.search.setText("急救包")
            self.assertEqual(window.active_card.id, "tool-first-aid-kit")
            window.section.setCurrentText("步枪")
            window.search.setText("Mosin-Nagant")
            self.assertTrue(window.matches)
            window.section.setCurrentText("武器")
            window.search.setText("棒球棍")
            self.assertEqual(window.active_card.id, "weapon-baseball-bat")
            window.section.setCurrentText("弹药")
            window.search.setText("达姆弹")
            self.assertEqual(window.active_card.wiki_key, "Ammo#Dumdum_Ammo")
        self.assertIn("Ammo?oldid=15590#Dumdum_Ammo", main.sources.text())
        self.assertTrue(main.artwork.isHidden())
        main.section.setCurrentText("塔罗牌")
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
        window.section.setCurrentText("塔罗牌")
        window.search.setText("愚者")
        self.app.processEvents()
        self.assertFalse(window.preview.isHidden())
        self.assertFalse(window.preview.pixmap().isNull())
        window.close()

        empty = ImageCache(self.folder / "empty-images")
        placeholder = ReferenceWindow(self.cards, prefs, cache=self.cache, images=empty)
        placeholder.show()
        placeholder.section.setCurrentText("塔罗牌")
        placeholder.search.setText("愚者")
        self.app.processEvents()
        self.assertFalse(placeholder.preview.isHidden())
        self.assertEqual(placeholder.preview.text(), "点击获取牌面")
        with patch.object(empty, "request") as request_image:
            placeholder.preview.clicked.emit()
            request_image.assert_called_once_with(placeholder.active_card)
        placeholder.close()
