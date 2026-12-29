"""Check the only allowed package boundary and publication failures offline."""

import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts import public_sync as release


class PublicationTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.outer = Path(scratch.name)
        self.root = self.outer / "checkout"
        self.plugin = self.root / release.PACKAGE
        self.lock = self.root / release.LOCK
        self.sources = self.root / "manifest/public-sources.json"
        for name in [".codex-plugin/plugin.json", ".mcp.json", "hooks/hooks.json", "NOTICE", "LICENSE"]:
            f = self.plugin / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("{}" if name.endswith(".json") else "Original", encoding="utf-8")
        self.allow_package_files()
        self.assertTrue(release.check(self.root, refresh=True)["valid"])
        self.original = self.lock.read_bytes()

    def allow_package_files(self):
        names = sorted(p.relative_to(self.plugin).as_posix() for p in self.plugin.rglob("*") if p.is_file())
        self.sources.parent.mkdir(exist_ok=True)
        self.sources.write_text(json.dumps({"plugin": release.PACKAGE.as_posix(), "files": names}),
                                encoding="utf-8")

    def test_lock_cannot_adopt_unknown_files_or_a_changed_source(self):
        item = self.plugin / "unreviewed.md"
        item.write_text("Not approved", encoding="utf-8")
        self.rejected()
        item.unlink()
        self.sources.write_text(json.dumps({"plugin": "../external", "files": []}), encoding="utf-8")
        self.rejected()

    def rejected(self):
        for refresh in (False, True):
            self.assertFalse(release.check(self.root, refresh=refresh)["valid"])
            self.assertEqual(self.lock.read_bytes(), self.original)

    def test_lock_covers_only_product_and_validation_is_read_only(self):
        self.assertTrue(release.check(self.root)["valid"])
        (self.root / "README.md").write_text("Public docs", encoding="utf-8")
        self.assertTrue(release.check(self.root)["valid"])
        files = json.loads(self.original)["files"]
        self.assertEqual(len(files), 5)
        self.assertTrue(all(row["path"].startswith("plugins/context-canvas-codex/") for row in files))
        for op in ("add", "change", "remove"):
            new = self.plugin / "example.md"
            if op == "remove":
                new.unlink()
            else:
                new.write_text(op, encoding="utf-8")
            self.allow_package_files()
            before = self.lock.read_bytes()
            self.assertFalse(release.check(self.root)["valid"])
            self.assertEqual(self.lock.read_bytes(), before)
            self.assertTrue(release.check(self.root, refresh=True)["valid"])
            self.assertTrue(release.check(self.root)["valid"])

    def test_host_home_cannot_be_imported(self):
        extra = self.outer / "codex/skills/example"
        extra.mkdir(parents=True)
        private = extra / "private.md"
        private.write_text("local-only", encoding="utf-8")
        cli = self.root / "scripts/public_sync.py"
        cli.parent.mkdir()
        shutil.copyfile(release.__file__, cli)
        result = subprocess.run(
            [sys.executable, "-IB", str(cli), "sync", "--apply"],
            cwd=self.root, env={**os.environ, "CODEX_HOME": str(self.outer / "codex")},
            text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid choice", result.stderr)
        self.assertEqual(private.read_text(encoding="utf-8"), "local-only")
        self.assertFalse((self.root / "skills").exists())
        self.assertEqual(self.lock.read_bytes(), self.original)

    def test_api_keys_and_credentials_never_reach_lock(self):
        for target in [self.root / "notes.md", self.plugin / "example.md"]:
            for secret in ["gho_" + "X" * 30, "Bearer " + "A" * 24, "password" + ' = "bad-value"']:
                with self.subTest(target=target.name, kind=secret[:3]):
                    target.write_text(secret, encoding="utf-8")
                    self.allow_package_files()
                    self.rejected()
                    target.unlink()

    def test_private_file_types_and_invalid_json(self):
        for path, payload in [(".env", b"local"), ("example.json", b"{"), ("sample.key", b"private"),
                              ("broken.md", bytes([0xff])), ("binary.txt", bytes([0])),
                              ("logs/notes.md", b"private")]:
            with self.subTest(path=path):
                file = self.root / path
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(payload)
                self.rejected()
                file.unlink()

    def test_cannot_add_a_second_plugin_or_a_standalone_skill(self):
        for folder in ["plugins/another", "skills/local"]:
            with self.subTest(folder=folder):
                extra = self.root / folder
                extra.mkdir(parents=True)
                file = extra / "docs.md"
                file.write_text("Example", encoding="utf-8")
                self.rejected()
                file.unlink()
                extra.rmdir()

    def test_required_plugin_files_are_not_optional(self):
        (self.plugin / ".mcp.json").unlink()
        self.rejected()

    def test_symlinks_are_rejected_without_reading_the_target(self):
        target = self.outer / "unpublished"
        target.mkdir()
        link = self.plugin / "linked"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Directory links unavailable on this host ({exc.errno})")
        with self.assertRaisesRegex(release.SyncError, "Linked paths"):
            release.check(self.root, refresh=True)
        self.assertEqual(self.lock.read_bytes(), self.original)

    def test_newlines_are_portable_and_require_explicit_refresh_for_text_changes(self):
        file = self.plugin / "NOTICE"
        file.write_bytes(b"text" + bytes([13, 10]))
        self.assertTrue(release.check(self.root, refresh=True)["valid"])
        file.write_bytes(b"text" + bytes([10]))
        self.assertTrue(release.check(self.root)["valid"])
        file.write_bytes(b"other")
        self.assertFalse(release.check(self.root)["valid"])


if __name__ == "__main__":
    unittest.main()
