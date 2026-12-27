"""Exercise installation without launching a desktop, real agents or a user's home."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import manage


class InstallationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="nexus test ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "app"
        self.home.mkdir()
        self.keys = self.home / "keys.json"
        self.keys.write_text('{"global":{"ctrl-shift-p":"app.palette"}}')
        self.args = argparse.Namespace(shortcut=True, dry_run=False)
        # CI does not need Herdr, an installed Agent or a real desktop session.
        for stub in (patch.object(manage, "check_mods"),
                     patch.object(manage.shutil, "which", return_value="/mock/bin"),
                     patch.object(manage.subprocess, "run", return_value=subprocess.CompletedProcess([], 1))):
            stub.start()
            self.addCleanup(stub.stop)

    def install(self):
        manage.verify_home(self.home)
        manage.install(self.home, self.args)

    def test_install_is_self_contained_and_reversible(self):
        original = json.loads(self.keys.read_text())
        self.install()
        self.assertEqual(json.loads(self.keys.read_text())[manage.SECTION][manage.KEY], manage.BINDING)
        for slot in manage.SLOTS:
            self.assertTrue((self.home / slot).exists())
        for item in self.home.rglob("*"):
            self.assertFalse(item.is_symlink())
        self.assertFalse(list(self.home.rglob("*.sqlite3")))
        data = self.home / manage.STATE / "batches.sqlite3"
        data.write_bytes(b"preserve me")
        (self.home / "mods/nexus-tabs/local.js").write_text("user modification")
        manage.uninstall(self.home, self.args)
        self.assertEqual(json.loads(self.keys.read_text()), original)
        self.assertEqual(data.read_bytes(), b"preserve me")
        self.assertEqual(next(self.home.glob("herdr-nexus/backup-*/mods/nexus-tabs/local.js")).read_text(),
                         "user modification")
        self.assertFalse(any((self.home / item).exists() for item in manage.SLOTS))
        self.install()
        self.assertEqual(data.read_bytes(), b"preserve me")

    def test_conflicts_do_not_overwrite(self):
        (self.home / "layouts").mkdir()
        (self.home / manage.LAYOUT).write_text("owned")
        before = self.keys.read_bytes()
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((self.home / manage.LAYOUT).read_text(), "owned")
        self.assertFalse((self.home / "mods").exists())
        self.assertEqual(self.keys.read_bytes(), before)
        with self.assertRaises(ValueError):
            manage.uninstall(self.home, self.args)

    def test_skill_and_licenses_ship_with_installation(self):
        self.install()
        destination = self.home / manage.STATE
        for name in ("LICENSE", "NOTICE.md", "licenses/Lucide.txt"):
            self.assertEqual((destination / name).read_bytes(), (manage.ROOT / name).read_bytes())
        self.assertEqual((destination / "SKILL.md").read_bytes(),
                         (manage.ROOT / "skills/herdr-nexus/SKILL.md").read_bytes())

    def test_dry_run_and_checker_failure_do_not_install(self):
        self.args.dry_run = True
        self.install()
        self.assertEqual(list(self.home.iterdir()), [self.keys])
        self.args.dry_run = False
        manage.check_mods.side_effect = subprocess.CalledProcessError(1, ["herdr-app", "check"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.install()
        self.assertFalse(any((self.home / item).exists() for item in manage.SLOTS))

    def test_keep_conflicting_key_and_later_user_edits(self):
        existing = {manage.SECTION: {manage.KEY: "tab.new"}}
        self.keys.write_text(json.dumps(existing))
        self.install()
        manage.uninstall(self.home, self.args)
        self.assertEqual(json.loads(self.keys.read_text()), existing)
        self.keys.write_text("{}")
        self.install()
        self.keys.write_text(json.dumps(existing))
        manage.uninstall(self.home, self.args)
        self.assertEqual(json.loads(self.keys.read_text()), existing)

    def test_rollback_if_keys_change_during_setup(self):
        manage.check_mods.side_effect = lambda stage: self.keys.write_text('{"terminal":{}}')
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse(any((self.home / item).exists() for item in manage.SLOTS))
        self.assertEqual(json.loads(self.keys.read_text()), {"terminal": {}})

    def test_no_symlink_escape(self):
        (self.home / "mods").symlink_to(self.home.parent)
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse((self.home.parent / manage.MODS[0]).exists())

    def test_active_layout_not_uninstalled(self):
        self.install()
        manage.subprocess.run.return_value = subprocess.CompletedProcess(
            [], 0, '{"layout":"herdr-nexus"}')
        with self.assertRaises(ValueError):
            manage.uninstall(self.home, self.args)
        self.assertTrue((self.home / manage.LAYOUT).exists())

    def test_no_profile_or_key_import(self):
        self.keys.unlink()
        self.args.shortcut = False
        (self.home / "batches.sqlite3").write_bytes(b"another app's database")
        self.install()
        self.assertFalse(self.keys.exists())
        script = self.home / "mods/nexus-orchestrate/batches.py"
        self.assertTrue(script.is_file())
        with patch.object(subprocess, "run", self.real_run):
            def cli(*args):
                return subprocess.check_output(
                    [sys.executable, "-IB", str(script), *args], cwd=self.home,
                    env={**os.environ, "HERDR_APP_HOME": str(self.home)}, text=True).strip()
            self.assertEqual(json.loads(cli("profiles")), [])
            pid = cli("save-profile", "--name", "Demo", "--agent", "mock", "--launch", "mock", "--duty", "Test")
            self.assertEqual(json.loads(cli("profiles"))[0]["id"], pid)
            self.assertEqual(json.loads(cli("list", "--space", "demo")), [])
        self.assertTrue((self.home / manage.STATE / "batches.sqlite3").is_file())
        self.assertEqual((self.home / "batches.sqlite3").read_bytes(), b"another app's database")

    real_run = staticmethod(subprocess.run)


if __name__ == "__main__":
    unittest.main()
