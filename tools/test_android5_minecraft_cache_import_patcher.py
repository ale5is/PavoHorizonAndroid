#!/usr/bin/env python3
"""Fixture tests for the Android 5 Minecraft 26.3 cache import patcher."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "patches/horizon-078/android5-minecraft-cache-import.py"
SOURCE = ROOT / "upstream/horizon-078"
FILES = (
    "crates/horizon-client/src/official_install.rs",
    "crates/horizon-client/src/android/documents.rs",
    "crates/horizon-client/src/android_main.rs",
    "crates/horizon-client/src/android/launcher_pages.rs",
)


class MinecraftCacheImportPatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for relative in FILES:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / relative, target)

    def tearDown(self):
        self.temp.cleanup()

    def run_patcher(self):
        return subprocess.run(
            [sys.executable, str(PATCHER), str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )

    def read(self, relative):
        return (self.root / relative).read_text(encoding="utf-8")

    def test_installs_saf_import_and_preserves_existing_content_flows(self):
        result = self.run_patcher()
        self.assertEqual(result.returncode, 0, result.stderr)

        official = self.read(FILES[0])
        self.assertIn("pub fn import_cache_archive<R: Read + Seek>", official)
        self.assertIn("pub fn imported_cache_available(home: &Path) -> bool", official)
        self.assertIn('archive.by_name("version.json")', official)
        self.assertIn("manifest_sha1", official)
        self.assertIn("archive.len() != expected.len() + 3", official)
        self.assertIn('manifest["assetIndex"]["sha1"]', official)
        self.assertIn("entry.is_symlink()", official)
        self.assertIn("Minecraft cache is incomplete", official)
        self.assertIn("fs::hard_link(&input.path, &path)", official)
        self.assertIn("Using the imported Minecraft {version} metadata", official)
        self.assertIn("let imported_cache = cache.join(\"version.json\").is_file()", official)

        documents = self.read(FILES[1])
        self.assertIn("pub fn begin_minecraft_cache(home: PathBuf)", documents)
        self.assertIn("horizon_client::official_install::import_cache_archive", documents)
        self.assertEqual(documents.count("minecraft_cache: false"), 3)
        self.assertIn("minecraft_cache: true", documents)
        self.assertIn("if request.minecraft_cache", documents)

        main = self.read(FILES[2])
        self.assertIn("configure_download_cache_dir(home.clone())", main)
        self.assertNotIn("configure_download_cache_dir(cache)", main)
        self.assertIn("Context.getFilesDir()", official)

        pages = self.read(FILES[3])
        self.assertIn("ImportMinecraftResources", pages)
        self.assertIn('"Import resources"', pages)
        self.assertIn('"Prepare offline"', pages)
        self.assertIn("horizon_client::official_install::imported_cache_available(&self.home)", pages)
        self.assertIn("begin_minecraft_cache(self.home.clone())", pages)
        self.assertIn("Action::Profile", pages)
        self.assertIn("Action::Play", pages)

    def test_is_byte_idempotent(self):
        first = self.run_patcher()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = {relative: (self.root / relative).read_bytes() for relative in FILES}
        second = self.run_patcher()
        self.assertEqual(second.returncode, 0, second.stderr)
        after = {relative: (self.root / relative).read_bytes() for relative in FILES}
        self.assertEqual(after, before)

    def test_rejects_ambiguous_import_anchor_without_partial_edits(self):
        target = self.root / FILES[0]
        source = target.read_text(encoding="utf-8")
        anchor = "pub fn install_with_progress(home: &Path, progress: impl Fn(InstallProgress) + Sync) -> Result<()> {"
        target.write_text(source.replace(anchor, anchor + "\n" + anchor), encoding="utf-8")
        before = {relative: (self.root / relative).read_bytes() for relative in FILES}
        result = self.run_patcher()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected exactly one install_with_progress insertion anchor", result.stderr)
        after = {relative: (self.root / relative).read_bytes() for relative in FILES}
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
