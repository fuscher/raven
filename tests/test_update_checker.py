import json
import unittest

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest

from raven.update_checker import CHECK_INTERVAL_SECONDS, UpdateChecker, UpdateInfo, VersionError, compare_versions, parse_version, should_suppress_update


class FakeReply(QObject):
    finished = Signal()

    def __init__(self, body=b"", *, status=200, etag=b"", error=QNetworkReply.NetworkError.NoError):
        super().__init__()
        self.body = body
        self.status = status
        self.etag = etag
        self.network_error = error

    def error(self):
        return self.network_error

    def errorString(self):
        return "network error"

    def readAll(self):
        return self.body

    def attribute(self, attribute):
        return self.status if attribute == QNetworkRequest.Attribute.HttpStatusCodeAttribute else None

    def rawHeader(self, name):
        return self.etag if name == "ETag" else b""

    def deleteLater(self):
        pass


class FakeNetwork:
    def __init__(self, reply):
        self.reply = reply
        self.request = None

    def get(self, request):
        self.request = request
        return self.reply


class UpdateCheckerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_prerelease_order(self):
        self.assertLess(compare_versions("0.1.0a1", "0.1.0b1"), 0)
        self.assertLess(compare_versions("0.1.0b1", "0.1.0rc1"), 0)
        self.assertLess(compare_versions("0.1.0rc1", "0.1.0"), 0)
        self.assertEqual(compare_versions("1.2.3", "1.2.3"), 0)

    def test_invalid_version(self):
        with self.assertRaises(VersionError):
            parse_version("v0.1.0")

    def test_skipped_version_only_suppresses_background_prompt(self):
        self.assertTrue(should_suppress_update("0.1.0b2", "0.1.0b2", manual=False))
        self.assertFalse(should_suppress_update("0.1.0b2", "0.1.0b2", manual=True))
        self.assertFalse(should_suppress_update("0.1.0b3", "0.1.0b2", manual=False))

    def test_manifest_is_validated(self):
        data = json.loads(
            '{"schema":1,"version":"0.1.0b2",'
            '"release_page":"https://github.com/fuscher/raven/releases/tag/v0.1.0b2",'
            '"hunt_package":{"url":"https://github.com/fuscher/raven/releases/download/v0.1.0b2/RAVEN.zip",'
            '"size":12,"sha256":"' + 'a' * 64 + '"},"notes":["修复"]}'
        )
        info = UpdateInfo.from_manifest(data)
        self.assertEqual(info.version, "0.1.0b2")
        self.assertEqual(info.download_size, 12)

        data["release_page"] = "http://example.com/release"
        with self.assertRaises(ValueError):
            UpdateInfo.from_manifest(data)

    def test_legacy_download_is_never_used_by_new_client(self):
        info = UpdateInfo.from_manifest({
            "schema": 1, "version": "0.1.0b3",
            "release_page": "https://github.com/fuscher/raven/releases/tag/v0.1.0b3-hunt",
            "hunt_portable": {"url": "https://github.com/fuscher/raven/old.zip", "sha256": "a" * 64},
            "download": {"url": "https://github.com/fuscher/raven/legacy.zip", "sha256": "a" * 64},
        })
        self.assertFalse(info.download_url)
        self.assertFalse(info.sha256)

    def test_background_check_is_limited_to_24_hours(self):
        checker = UpdateChecker(last_check_at=1000, clock=lambda: 1000 + CHECK_INTERVAL_SECONDS - 1)
        checker.network = FakeNetwork(FakeReply())
        self.assertFalse(checker.check())
        self.assertIsNone(checker.network.request)
        self.assertTrue(checker.check(force=True))

    def test_etag_is_sent_and_304_uses_cached_manifest(self):
        manifest = json.dumps({
            "schema": 1,
            "version": "0.1.0b1",
            "release_page": "https://github.com/fuscher/raven/releases/tag/v0.1.0b1",
            "notes": [],
        })
        reply = FakeReply(status=304)
        checker = UpdateChecker(
            last_check_at=0,
            etag='"old"',
            manifest_cache=manifest,
            clock=lambda: CHECK_INTERVAL_SECONDS + 1,
        )
        checker.network = FakeNetwork(reply)
        seen = []
        checker.metadata_changed.connect(lambda *values: seen.append(values))
        self.assertTrue(checker.check(now=CHECK_INTERVAL_SECONDS + 1))
        self.assertEqual(bytes(checker.network.request.rawHeader("If-None-Match")), b'"old"')
        reply.finished.emit()
        self.assertEqual(checker.last_check_at, CHECK_INTERVAL_SECONDS + 1)
        self.assertEqual(len(seen), 1)
