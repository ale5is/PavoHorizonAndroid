#!/usr/bin/env python3
"""Host tests for the private/offline Minecraft cache ZIP exporter."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools/android_download_minecraft_cache.py"
SPEC = importlib.util.spec_from_file_location("android_download_minecraft_cache", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MinecraftCacheExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cache = self.root / "cache"
        (self.cache / "objects").mkdir(parents=True)
        self.client = b"pinned test client jar bytes"
        self.client_sha1 = hashlib.sha1(self.client).hexdigest()
        (self.cache / "client.jar").write_bytes(self.client)
        self.asset = b"small asset object"
        self.asset_sha1 = hashlib.sha1(self.asset).hexdigest()
        (self.cache / "objects" / self.asset_sha1).write_bytes(self.asset)
        self.index = json.dumps(
            {"objects": {"minecraft/test.bin": {"hash": self.asset_sha1, "size": len(self.asset)}}},
            separators=(",", ":"),
        ).encode()
        (self.cache / "asset-index.json").write_bytes(self.index)
        self.index_sha1 = hashlib.sha1(self.index).hexdigest()
        self.version = "26.3"
        self.manifest = json.dumps(
            {
                "id": self.version,
                "downloads": {"client": {"sha1": self.client_sha1, "size": len(self.client)}},
                "assetIndex": {"sha1": self.index_sha1, "size": len(self.index)},
            },
            separators=(",", ":"),
        ).encode()
        (self.cache / "version.json").write_bytes(self.manifest)
        self.manifest_sha1 = hashlib.sha1(self.manifest).hexdigest()
        self.output = self.root / "minecraft-26.3-cache.zip"

    def tearDown(self):
        self.temp.cleanup()

    def test_exports_exact_importer_layout_with_pinned_metadata(self):
        count, total = MODULE.package_cache(self.cache, self.output, self.index_sha1, self.client_sha1, self.manifest_sha1, self.version)
        self.assertEqual(count, 1)
        self.assertEqual(total, len(self.manifest) + len(self.index) + len(self.client) + len(self.asset))
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(set(archive.namelist()), {"version.json", "asset-index.json", "client.jar", f"objects/{self.asset_sha1}"})
            self.assertEqual(archive.read("version.json"), self.manifest)
            self.assertEqual(archive.read("asset-index.json"), self.index)
            self.assertEqual(archive.read("client.jar"), self.client)
            self.assertEqual(archive.read(f"objects/{self.asset_sha1}"), self.asset)
            self.assertIsNone(archive.testzip())

    def test_rejects_missing_or_corrupt_asset_objects(self):
        (self.cache / "objects" / self.asset_sha1).unlink()
        with self.assertRaises(FileNotFoundError):
            MODULE.package_cache(self.cache, self.output, self.index_sha1, self.client_sha1, self.manifest_sha1, self.version)

    def test_rejects_unpinned_asset_index_or_client(self):
        with self.assertRaises(ValueError):
            MODULE.package_cache(self.cache, self.output, "0" * 40, self.client_sha1, self.manifest_sha1, self.version)
        with self.assertRaises(ValueError):
            MODULE.package_cache(self.cache, self.output, self.index_sha1, "0" * 40, self.manifest_sha1, self.version)
        with self.assertRaises(ValueError):
            MODULE.package_cache(self.cache, self.output, self.index_sha1, self.client_sha1, "0" * 40, self.version)


if __name__ == "__main__":
    unittest.main()
