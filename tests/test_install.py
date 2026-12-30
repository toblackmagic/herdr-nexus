"""Exercise installation without launching a desktop, real agents or a user's home."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import manage, package


class PanelTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for panel tests")
    def test_card_labels_and_profile_order(self):
        subprocess.run(["node", str(Path(__file__).with_name("test_panel.js"))], check=True)


class DistributionTest(unittest.TestCase):
    def test_help_only_lists_supported_options(self):
        for name, options in (("install", {"--dry-run", "--upgrade", "--rollback"}),
                              ("uninstall", {"--dry-run"})):
            script = manage.ROOT / (name + ".sh")
            help_text = subprocess.check_output([script, "--help"], text=True)
            self.assertIn("./" + script.name, help_text)
            self.assertEqual(set(re.findall(r"--[a-z-]+", help_text)), options | {"--help"})
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([manage.ROOT / "uninstall.sh", "--upgrade"], capture_output=True,
                                    env={**os.environ, "HERDR_APP_HOME": tmp})
            self.assertEqual(result.returncode, 2)

    def test_package_ignores_local_files_and_installs_without_checkout(self):
        with tempfile.TemporaryDirectory(prefix="nexus release ") as tmp:
            root = Path(tmp).resolve()
            source, home = root / "source", root / "app"
            shipped = set(package.sources())
            for rel in shipped:
                (source / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(manage.ROOT / rel, source / rel)
            local_files = (Path(".agents") / "skills/example/SKILL.md", "dist/report.md", "shared.json",
                           "settings.json", "keys.json", manage.LEDGER, "mods/nexus-tabs/local.py")
            for rel in local_files:
                self.assertNotIn(Path(rel), shipped)
                path = source / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("private")
            subprocess.run([sys.executable, "-B", "scripts/package.py"], cwd=source, check=True, stdout=subprocess.PIPE)
            with tarfile.open(source / "dist/herdr-nexus.tar.gz") as archive:
                self.assertTrue(all(item.isfile() for item in archive))
                self.assertCountEqual(archive.getnames(), ["herdr-nexus/" + str(p) for p in shipped])
                archive.extractall(root, filter="data")
            source.rename(root / "moved")
            # Only the native Herdr executables are simulated.
            for exe in ("herdr-app", "hc"):
                tool = root / exe
                tool.write_text('#!/bin/sh\n[ "$1" = check ] && [ -f "$2/mod.json" ]\n')
                tool.chmod(0o755)
            env = {**os.environ, "HERDR_APP_HOME": str(home), "PATH": str(root) + os.pathsep + os.environ["PATH"]}
            release = root / "herdr-nexus"
            subprocess.check_output([release / "install.sh", "--dry-run"], cwd=root, env=env)
            self.assertFalse(home.exists())
            subprocess.check_output([release / "install.sh"], cwd=root, env=env)
            release.rename(root / "unavailable")
            manage.installation(home, verify=True)
            cli = home / "mods/nexus-orchestrate/batches.py"
            profiles = subprocess.check_output([sys.executable, "-IB", cli, "profiles"], cwd=root, env=env)
            self.assertEqual(json.loads(profiles), [])


class InstallationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="nexus test ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "app"
        self.home.mkdir()
        self.keys = self.home / "keys.json"
        self.keys.write_text('{"global":{"ctrl-shift-p":"app.palette"}}')
        self.args = argparse.Namespace(dry_run=False, upgrade=False, rollback=None)
        # CI does not need Herdr, an installed Agent or a real desktop session.
        for stub in (patch.object(manage, "check_mods"),
                     patch.object(manage.shutil, "which", return_value="/mock/bin"),
                     patch.object(manage.subprocess, "run", return_value=subprocess.CompletedProcess([], 1))):
            stub.start()
            self.addCleanup(stub.stop)

    def install(self):
        manage.verify_home(self.home)
        manage.install(self.home, self.args)

    def upgrading(self):
        self.args.upgrade = True

    def legacy_shortcut(self):
        record = manage.installation(self.home, verify=True)
        record["shortcut"] = True
        (self.home / manage.MARKER).write_text(json.dumps(record))
        config = json.loads(self.keys.read_text())
        config.setdefault(manage.SECTION, {})[manage.KEY] = manage.BINDING
        self.keys.write_text(json.dumps(config))
        return record

    def test_install_is_self_contained_and_reversible(self):
        original = self.keys.read_bytes()
        self.install()
        self.assertEqual(self.keys.read_bytes(), original)
        for slot in manage.SLOTS:
            self.assertTrue((self.home / slot).exists())
        for item in self.home.rglob("*"):
            self.assertFalse(item.is_symlink())
        self.assertFalse(list(self.home.rglob("*.sqlite3")))
        data = self.home / manage.STATE / "batches.sqlite3"
        data.write_bytes(b"preserve me")
        (self.home / "mods/nexus-tabs/local.js").write_text("user modification")
        manage.uninstall(self.home, self.args)
        self.assertEqual(self.keys.read_bytes(), original)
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

    def test_upgrade_keeps_a_user_owned_legacy_shortcut(self):
        self.keys.write_text(json.dumps({manage.SECTION: {manage.KEY: manage.BINDING}}))
        before = self.keys.read_bytes()
        self.install()
        self.upgrading()
        self.install()
        manage.uninstall(self.home, self.args)
        self.assertEqual(self.keys.read_bytes(), before)

    def test_upgrade_keeps_an_installer_shortcut_that_the_user_changed(self):
        self.install()
        self.legacy_shortcut()
        self.keys.write_text(json.dumps({manage.SECTION: {manage.KEY: "tab.new"}}))
        before = self.keys.read_bytes()
        self.upgrading()
        self.install()
        self.assertEqual(self.keys.read_bytes(), before)
        self.assertFalse(manage.installation(self.home, verify=True)["shortcut"])

    def test_upgrade_removes_only_the_installed_legacy_shortcut(self):
        self.install()
        original = self.legacy_shortcut()
        config = json.loads(self.keys.read_text())
        config["layout:main-workers"] = {manage.KEY: manage.BINDING}
        config[manage.SECTION]["cmd-shift-y"] = "tab.new"
        self.keys.write_text(json.dumps(config))
        del config[manage.SECTION][manage.KEY]
        self.upgrading()
        self.install()
        self.assertEqual(json.loads(self.keys.read_text()), config)
        self.assertFalse(manage.installation(self.home, verify=True)["shortcut"])
        archive = next((self.home / manage.STATE).glob("upgrade-*"))
        self.assertEqual(manage.installation(archive, verify=True), original)
        self.args.upgrade = False
        self.args.rollback = archive.name
        self.install()
        self.assertEqual(json.loads(self.keys.read_text()), config)
        self.assertFalse(manage.installation(self.home, verify=True)["shortcut"])

    def test_uninstall_removes_an_installed_legacy_shortcut(self):
        original = json.loads(self.keys.read_text())
        self.install()
        self.legacy_shortcut()
        manage.uninstall(self.home, self.args)
        self.assertEqual(json.loads(self.keys.read_text()), original)

    def test_rollback_if_keys_change_during_upgrade(self):
        self.install()
        original = self.legacy_shortcut()
        self.upgrading()
        manage.check_mods.side_effect = lambda stage: self.keys.write_text('{"terminal":{}}')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(manage.installation(self.home, verify=True), original)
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

    def cli(self, project, *args):
        script = self.home / "mods/nexus-orchestrate/batches.py"
        return self.real_run([sys.executable, "-IB", str(script), *args], cwd=project,
                             env={**os.environ, "HERDR_APP_HOME": str(self.home)},
                             capture_output=True, text=True, check=True).stdout.strip()

    def test_first_run_starts_empty_and_leaves_unrelated_files_alone(self):
        self.keys.unlink()
        other = self.home / "other.sqlite3"
        other.write_bytes(b"another app's database")
        self.install()
        self.assertFalse(self.keys.exists())
        self.assertFalse((self.home / manage.LEDGER).exists())
        self.assertEqual(json.loads(self.cli(self.home, "profiles")), [])
        self.assertEqual(json.loads(self.cli(self.home, "list", "--space", "demo")), [])
        self.assertTrue((self.home / manage.LEDGER).is_file())
        self.assertEqual(other.read_bytes(), b"another app's database")

    def test_profiles_shared_between_projects_and_history_scoped_by_space(self):
        self.install()
        first, second = (self.home.parent / name for name in ("one", "two"))
        first.mkdir()
        second.mkdir()
        pid = self.cli(first, "save-profile", "--name", "Demo", "--agent", "mock",
                       "--launch", "mock --check", "--duty", "Test")
        roles = json.loads(self.cli(second, "profiles"))
        self.assertEqual(roles, [dict(id=pid, name="Demo", agent="mock", duty="Test",
                                      launch="mock --check", version=1)])
        self.cli(first, "list", "--space", "s1")
        with closing(sqlite3.connect(self.home / manage.LEDGER)) as db, db:
            db.execute("""insert into batches(main,worker,batch,space,state,delivery,note)
                          values('lead',?,'01','s1','approved','report','review')""", (pid,))
        history = json.loads(self.cli(second, "list", "--space", "s1"))
        self.assertEqual(history[0]["worker"], pid)
        self.assertEqual(json.loads(self.cli(first, "list", "--space", "s2")), [])
        self.upgrading()
        self.install()
        manage.uninstall(self.home, self.args)
        self.args.upgrade = False
        self.install()
        self.assertEqual(json.loads(self.cli(first, "profiles")), roles)
        self.assertEqual(json.loads(self.cli(second, "list", "--space", "s1")), history)
        self.assertFalse(list(first.iterdir()) + list(second.iterdir()))

    def test_conflict_during_install_restores_files_and_keeps_user_data(self):
        ledger = self.home / manage.LEDGER
        ledger.parent.mkdir()
        ledger.write_bytes(b"saved data")
        manage.check_mods.side_effect = lambda stage: (self.home / manage.SKILL).write_text("changed")
        with self.assertRaises(FileExistsError):
            self.install()
        self.assertEqual(ledger.read_bytes(), b"saved data")
        self.assertFalse((self.home / "mods/nexus-orchestrate").exists())
        self.assertEqual((self.home / manage.SKILL).read_text(), "changed")

    def test_upgrade_twice_and_restore_exact_archive(self):
        self.install()
        original = manage.installation(self.home, verify=True)
        keys = self.keys.read_bytes()
        editor = self.home / "mods/nexus-tabs/jsconfig.json"
        editor.write_bytes(b"my editor config")
        ledger = self.home / manage.LEDGER
        ledger.write_bytes(b"my ledger")
        shared = self.home / "shared.json"
        shared.write_bytes(b'{"sidebar.width":265}')
        self.upgrading()
        self.args.dry_run = True
        self.install()
        self.assertFalse(list(self.home.glob("herdr-nexus/upgrade-*")))
        self.args.dry_run = False
        root = self.home.parent.resolve() / "new release"
        for src, _ in manage.source_files():
            (root / src).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(manage.ROOT / src, root / src)
        (root / "skills/herdr-nexus/SKILL.md").write_text("new release")
        with patch.object(manage, "ROOT", root):
            self.install()
            archive = next((self.home / manage.STATE).glob("upgrade-*"))
            self.install()
        self.assertEqual((self.home / manage.SKILL).read_text(), "new release")
        self.assertFalse((archive / manage.LEDGER).exists())
        ledger.write_bytes(b"new work")
        self.args.upgrade = False
        self.args.rollback = archive.name
        self.install()
        self.assertEqual(original, manage.installation(self.home, verify=True))
        self.assertEqual(ledger.read_bytes(), b"new work")
        self.assertEqual(shared.read_bytes(), b'{"sidebar.width":265}')
        self.assertEqual(editor.read_bytes(), b"my editor config")
        self.assertEqual(keys, self.keys.read_bytes())
        self.assertFalse(original["shortcut"])
        self.assertEqual(manage.installation(archive, verify=True), original)

    def test_upgrade_fails_closed_on_local_changes_and_missing_hashes(self):
        self.install()
        self.upgrading()
        self.args.dry_run = True
        for rel in ("mods/nexus-tabs/extra.js", manage.LAYOUT, manage.SKILL):
            target = self.home / rel
            previous = target.read_bytes() if target.exists() else None
            target.write_text("user edits")
            with self.assertRaisesRegex(ValueError, str(rel)):
                self.install()
            self.assertEqual(target.read_text(), "user edits")
            if previous is None:
                target.unlink()
            else:
                target.write_bytes(previous)
        (self.home / manage.MARKER).write_text('{"package":"herdr-nexus","shortcut":false}')
        with self.assertRaisesRegex(ValueError, "file hashes"):
            self.install()

    def test_recheck_after_check_and_refuse_linked_payload(self):
        self.install()
        self.upgrading()
        target = self.home / "mods/nexus-tabs/main.js"
        manage.check_mods.side_effect = lambda stage: target.write_text("local edit")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(target.read_text(), "local edit")
        target.unlink()
        target.symlink_to(manage.ROOT / "mods/nexus-tabs/main.js")
        with self.assertRaises(ValueError):
            self.install()

    def test_restore_after_mid_upgrade_rename_failure(self):
        self.install()
        before = manage.installation(self.home, verify=True)
        self.upgrading()
        rename = Path.rename
        failed = False

        def interrupt(path, dest):
            nonlocal failed
            if not failed and dest == self.home / manage.LAYOUT:
                failed = True
                raise OSError("injected")
            return rename(path, dest)

        with patch.object(Path, "rename", interrupt), self.assertRaisesRegex(OSError, "injected"):
            self.install()
        self.assertTrue(failed)
        self.assertEqual(before, manage.installation(self.home, verify=True))

    def test_rollback_rejects_edited_or_external_archive(self):
        self.install()
        self.upgrading()
        self.install()
        archive = next((self.home / manage.STATE).glob("upgrade-*"))
        (archive / manage.SKILL).write_text("edited")
        self.args.upgrade = False
        for bad in (archive.name, str(archive), "upgrade-any/../other"):
            self.args.rollback = bad
            with self.assertRaises(ValueError):
                self.install()
        manage.installation(self.home, verify=True)

    def test_custom_layout_using_nexus_blocks_replacement(self):
        self.install()
        (self.home / "layouts/custom.json").write_text('{"mod":"nexus-orchestrate"}')
        manage.subprocess.run.return_value = subprocess.CompletedProcess([], 0, '{"layout":"custom"}')
        self.upgrading()
        with self.assertRaises(ValueError):
            self.install()
        manage.installation(self.home, verify=True)

    def test_uninstall_keeps_modules_needed_by_another_layout(self):
        self.install()
        (self.home / "layouts/other.json").write_text('{"content":{"mod":"nexus-dispatch"}}')
        with self.assertRaisesRegex(ValueError, "other.json"):
            manage.uninstall(self.home, self.args)
        manage.installation(self.home, verify=True)

    def test_one_installed_entry_for_ui_and_skill(self):
        self.install()
        entry = "mods/nexus-orchestrate/batches.py"
        self.assertIn(entry, (self.home / manage.SKILL).read_text())
        for mod in ("nexus-worker-agents", "nexus-orchestrate", "nexus-dispatch"):
            js = (self.home / "mods" / mod / "main.js").read_text()
            self.assertEqual(set(re.findall(r"mods/[\w-]+/batches\.py", js)), {entry})
        self.assertEqual(list(self.home.rglob("batches.py")), [self.home / entry])
        self.assertEqual((self.home / entry).read_bytes(), (manage.ROOT / entry).read_bytes())

    def test_installed_cli_rejects_relative_home_and_linked_ledger(self):
        self.install()
        script = self.home / "mods/nexus-orchestrate/batches.py"
        ledger = self.home / manage.LEDGER
        ledger.symlink_to(self.home.parent / "outside.sqlite3")
        with patch.object(subprocess, "run", self.real_run):
            for app_home in (str(self.home), "relative"):
                result = subprocess.run([sys.executable, "-IB", str(script), "profiles"], cwd=self.home,
                                        env={**os.environ, "HERDR_APP_HOME": app_home}, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
        self.assertFalse(ledger.exists())
        self.assertFalse((self.home / "relative").exists())

    real_run = staticmethod(subprocess.run)


if __name__ == "__main__":
    unittest.main()
