import hashlib
import unittest
from unittest.mock import patch

from scripts import sync_release_readme as sync


class ReleaseReadmeTests(unittest.TestCase):
    def setUp(self):
        self.version = "99.1.0b12"
        self.tag = "v99.1.0b12-hunt"
        self.text = (sync.ROOT / "README.md").read_text("utf8").replace("\n", "\r\n")
        self.release = dict(tag_name=self.tag, html_url=f"{sync.BASE}/tag/{self.tag}",
                            draft=False, prerelease=True, published_at="2026-12-24", assets=[])
        self.sums = b""
        for suffix, size in [("Setup.exe", 1048576), ("Portable.zip", 2621440), ("Package.zip", 100)]:
            name = f"RAVEN-{self.version}-{suffix}"
            digest = hashlib.sha256(name.encode()).hexdigest()
            self.sums += f"{digest.upper()}  {name}\r\n".encode()
            self.add(name, size, digest)
        self.add(sync.SUMS, len(self.sums), hashlib.sha256(self.sums).hexdigest())

    def add(self, name, size, digest):
        self.release["assets"].append(dict(name=name, size=size, state="uploaded",
            digest="sha256:" + digest, browser_download_url=f"{sync.BASE}/download/{self.tag}/{name}"))

    def test_published_beta_and_idempotence(self):
        assets = sync.verified_assets(self.version, self.release, self.sums)
        result = sync.render(self.text, self.version, assets)
        self.assertIn("99.1.0 Beta 12", result)
        self.assertIn("1.0 MiB", result)
        self.assertIn("2.5 MiB", result)
        self.assertEqual(result.count(self.tag), 6)
        self.assertEqual(result.count("\r\n"), self.text.count("\r\n"))
        self.assertEqual(result, sync.render(result, self.version, assets))
        with self.assertRaises(ValueError):
            sync.render(result, "99.1.0b9", assets)

    def test_labels(self):
        for version, label in [("1.2.3", "1.2.3"), ("1.2.3rc2", "1.2.3 RC 2"),
                               ("1.2.3a1", "1.2.3 Alpha 1")]:
            self.assertEqual(sync.version_parts(version)[1], label)

    def test_invalid_release(self):
        for change in (dict(draft=True), dict(assets=[]), dict(tag_name="v1.0.0-hunt")):
            with self.assertRaises(ValueError):
                sync.verified_assets(self.version, self.release | change, self.sums)
        with self.assertRaises(ValueError):
            sync.verified_assets(self.version, self.release, self.sums + b"\n")
        self.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        with self.assertRaises(ValueError):
            sync.verified_assets(self.version, self.release, self.sums)

    def test_incomplete_layout(self):
        assets = sync.verified_assets(self.version, self.release, self.sums)
        with self.assertRaises(ValueError):
            sync.render(self.text.replace("MiB", "MB"), self.version, assets)

    def test_unrelated_tag_does_not_fetch_or_write(self):
        with patch("sys.argv", ["sync", "--tag", "v0.0.1-hunt"]), patch.object(sync, "fetch") as fetch:
            sync.main()
            fetch.assert_not_called()

    def test_fetch_authenticates_only_github_api(self):
        api = f"https://api.github.com/repos/{sync.REPO}/releases/tags/{self.tag}"
        download = f"{sync.BASE}/download/{self.tag}/{sync.SUMS}"
        with patch.dict("os.environ", {"GH_TOKEN": "test-token"}), patch.object(sync, "urlopen") as open_url:
            sync.fetch(api)
            request = open_url.call_args.args[0]
            self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
            self.assertNotIn("Authorization", request.headers)
            sync.fetch(download)
            self.assertIsNone(open_url.call_args.args[0].get_header("Authorization"))
        with patch.dict("os.environ", {}, clear=True), patch.object(sync, "urlopen") as open_url:
            sync.fetch(api)
            self.assertIsNone(open_url.call_args.args[0].get_header("Authorization"))
