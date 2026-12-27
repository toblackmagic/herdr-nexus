"""Run the public batch commands against an isolated ledger and controlled core replies."""
from contextlib import closing, redirect_stdout
import copy
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


script = Path(__file__).resolve().parents[1] / "mods/nexus-orchestrate/batches.py"
spec = importlib.util.spec_from_file_location("batches", script)
batches = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batches)


class WorkerGridTest(unittest.TestCase):
    def test_split_direction_after_redraw(self):
        full = dict(cols=159, rows=46)
        left = dict(cols=77, rows=46)
        top = dict(cols=159, rows=21)
        quarter = dict(cols=77, rows=21)
        for sizes, expected in [
            ([left, left], ("a", "down")),
            ([top, top], ("a", "right")),
            ([full, left], None),
            ([quarter, quarter, left], ("c", "down")),
            ([quarter, top, quarter], ("b", "right")),
            ([left, left, left], None),
        ]:
            with self.subTest(sizes=sizes):
                self.assertEqual(batches.worker_split(dict(zip("abc", sizes)), full), expected)

    def test_stale_dimensions_are_retried(self):
        tab = {"name": "workers-01", "terminals": [{"terminal": t} for t in "ab"]}
        full = dict(cols=159, rows=46)
        half = dict(cols=77, rows=46)
        stale = dict(cols=159, rows=21)
        with patch.object(batches, "command", side_effect=[full, stale, stale, full, half,
                                                            half, half, half, half]), patch.object(batches.time, "sleep"):
            self.assertEqual(batches.split_worker_tab(tab, "lead"), ("a", "down"))


class BatchTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.project = self.home / "project"
        self.project.mkdir()
        self.task = self.home / "task.md"
        self.task.write_text("# Review")
        self.report = self.home / "report.md"
        self.report.write_text("Checked")
        self.main = "t1"
        self.address = "t2"
        self.master = {"id": "original", "name": "master", "terminals": [{"terminal": self.main}]}
        self.space = {"id": "space", "tabs": [self.master]}
        self.terminal = None
        self.launch_receipt = {}
        self.launch_error = None
        self.send_error = None
        self.sends = []
        self.wait_status = {"reason": "status", "status": "idle"}

        overrides = patch.multiple(
            batches, APP_HOME=self.home, DB=self.home / "batches.sqlite3",
            command=self.core, topology=lambda: [self.space], start_worker=self.start,
            place=lambda *_: None, operate=self.rename_tab,
        )
        overrides.start()
        self.addCleanup(overrides.stop)
        self.cli("register")
        self.profile = self.cli(
            "save-profile", "--name", "reviewer", "--duty", "review", "--agent", "codex",
            "--launch", "codex --no-daemon",
        )

    def cli(self, *args, main=None):
        output = io.StringIO()
        argv = ["batches.py", "--main", main or self.main, *args]
        with patch.object(sys, "argv", argv), redirect_stdout(output):
            batches.main()
        return output.getvalue().strip()

    def rename_tab(self, action, **params):
        self.assertEqual(action, "tab.rename")
        tab = next(tab for tab in self.space["tabs"] if tab["id"] == params["id"])
        tab["name"] = params["name"]

    def core(self, executable, op, address, *args, **kwargs):
        self.assertEqual(executable, "hc")
        if op == "get":
            if address == self.address:
                return copy.deepcopy(self.terminal)
            self.assertIn(address, [tab["terminals"][0]["terminal"] for tab in self.space["tabs"]])
            return {"state": "live", "labels": {"role": "main"}}
        if op == "label":
            if address == self.address:
                key, value = args[0].split("=", 1)
                self.terminal["labels"][key] = value
            return {}
        if op == "send":
            self.assertEqual(address, self.address)
            self.sends.append(args[0])
            self.assertIsNone(kwargs["timeout"])
            if self.send_error:
                raise self.send_error
            return {"started": True}
        if op == "wait":
            return self.wait_status
        self.fail(f"Unexpected hc operation {op}")

    def start(self, main, worker, batch, cwd, name, argv):
        self.terminal = {
            "address": self.address, "state": "live", "parent": main, "pid": 123,
            "labels": {"worker": worker, "batch": batch}, "cwd": cwd, "argv": argv,
            "foreground": {"pid": 123, "cwd": cwd, "argv": argv, "name": argv[0]},
        }
        if self.launch_error:
            raise self.launch_error
        return {"address": self.address, **self.launch_receipt}

    def dispatch(self, batch, *options, main=None):
        return self.cli(
            "dispatch", "--profile", self.profile, "--batch", batch,
            "--cwd", str(self.project), "--task", str(self.task), *options, main=main,
        )

    def reply(self, batch, marker="COMPLETE", main=None):
        text = f"report={self.report}" if marker == "COMPLETE" else "a question"
        self.cli("reply", self.address, batch, f"[WORKER_{marker}] batch={batch} {text}", main=main)

    def row(self, batch):
        return next(row for row in json.loads(self.cli("list")) if row["batch"] == batch)

    def test_profile_cannot_be_shadowed_by_manual_launch(self):
        with self.assertRaisesRegex(ValueError, "--profile"):
            self.cli("dispatch", "--worker", self.profile, "--batch", "01",
                     "--cwd", str(self.project), "--task", str(self.task), "--", "codex")

    def test_duty_change_requires_new_session(self):
        self.dispatch("01")
        self.cli("save-profile", "--id", self.profile, "--version", "1", "--name", "reviewer",
                 "--duty", "implementation", "--agent", "codex", "--launch", "codex --no-daemon")
        with self.assertRaisesRegex(ValueError, "职责"):
            self.dispatch("02", "--resume", self.address, "--keep-launch")
        self.assertFalse(self.sends)

    def test_chinese_profile_survives_dispatch_and_later_edits(self):
        fields = ("--id", self.profile, "--agent", "codex", "--launch", "codex --no-daemon")
        self.cli("save-profile", *fields, "--version", "1", "--name", "后端开发",
                 "--duty", "核对接口与测试")
        profile, = json.loads(self.cli("profiles"))
        self.assertEqual((profile["name"], profile["duty"]), ("后端开发", "核对接口与测试"))
        self.dispatch("01-api")
        self.assertIn("worker=后端开发", self.terminal["argv"][-1])
        self.cli("save-profile", *fields, "--version", "2", "--name", "接口评审",
                 "--duty", "只读检查")
        self.reply("01-api")
        self.cli("review", self.address, "01-api", "pass", "已核对报告")
        row, = json.loads(self.cli("list", "--space", self.space["id"]))
        self.assertEqual(json.loads(row["snapshot"]), profile)
        self.assertEqual((row["state"], row["note"]), ("approved", "已核对报告"))

    def test_legacy_state_migration_preserves_text_and_history(self):
        before = ["派发中", "已派发", "待验收", "已通过", "待答复", "需返修", "受阻", "派发异常",
                  "已接续", "approved", "custom"]
        after = ["dispatching", "dispatched", "awaiting_review", "approved", "needs_input",
                 "needs_revision", "blocked", "dispatch_failed", "superseded", "approved", "custom"]
        with closing(sqlite3.connect(batches.DB)) as db, db:
            db.execute("pragma user_version = 0")
            db.executemany("""insert into batches(main,worker,batch,state,note,address,space)
                              values(?,?,?,?,?,?,?)""",
                           [(self.main, self.profile, str(i), state, state, f"t{i}", "space")
                            for i, state in enumerate(before)])
        rows = json.loads(self.cli("list", "--space", "space"))[::-1]
        self.assertEqual([r["state"] for r in rows], after)
        self.assertEqual([r["note"] for r in rows], before)
        self.assertTrue(rows[8]["historical"])
        self.assertEqual(json.loads(self.cli("list"))[::-1], rows)
        self.cli("review", "t2", "2", "pass", "已核对")
        with closing(sqlite3.connect(batches.DB)) as db:
            self.assertEqual(db.execute("pragma user_version").fetchone()[0], 1)
            after[2] = "approved"
            self.assertEqual([r[0] for r in db.execute("select state from batches order by rowid")], after)

    def test_delivered_resume_survives_interruption_and_late_sender(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")
        self.send_error = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.dispatch("02", "--resume", self.address)
        self.assertEqual(self.row("02")["state"], "dispatching")

        self.terminal["labels"]["batch"] = "01"
        with self.assertRaises(ValueError):
            self.reply("02")
        self.terminal["labels"]["batch"] = "02"
        self.report.write_text("")
        with self.assertRaises(ValueError):
            self.reply("02")
        self.report.write_text("Delivered")
        self.reply("02")
        self.cli("review", self.address, "02", "pass", "verified")

        # A sender returning after review must preserve the accepted state.
        with closing(sqlite3.connect(batches.DB)) as db, db:
            db.row_factory = sqlite3.Row
            rowid = db.execute("select rowid from batches where batch='02'").fetchone()[0]
            batches.set_dispatched(db, rowid)
        self.assertEqual(self.row("01")["state"], "needs_input")
        self.assertTrue(self.row("01")["historical"])
        self.assertEqual(self.row("02")["state"], "approved")
        self.assertEqual(len(self.sends), 1)

        self.send_error = None
        self.dispatch("03", "--resume", self.address)
        with self.assertRaises(ValueError):
            self.reply("02")

    def test_resume_preserves_decisions_and_receipts(self):
        self.dispatch("01")
        self.reply("01", "BLOCKED")
        blocked = self.row("01")
        self.dispatch("02", "--resume", self.address)
        self.reply("02")
        self.cli("review", self.address, "02", "rework", "missing evidence")
        rework = self.row("02")
        self.dispatch("03", "--resume", self.address)
        self.assertEqual(self.row("01"), {**blocked, "historical": True})
        self.assertEqual(self.row("02"), {**rework, "historical": True})
        self.assertFalse(self.row("03")["historical"])

    def test_failed_resume_does_not_hide_blocker(self):
        self.dispatch("01")
        self.reply("01", "BLOCKED")
        blocked = self.row("01")
        self.send_error = ValueError("not sent")
        with self.assertRaisesRegex(ValueError, "not sent"):
            self.dispatch("02", "--resume", self.address)
        self.assertEqual(self.row("01"), blocked)
        self.assertFalse(self.row("02")["historical"])

    def test_history_is_scoped_to_terminal_and_owner(self):
        row = dict(space="s", main="t1", address="t2", state="dispatched")
        rows = [{**row, **change} for change in (
            {}, {"address": "t3"}, {"main": "t4"}, {"space": "other"},
            {"address": None}, {"address": None}, {"state": "approved"},
            {"address": "t5", "state": "superseded"},
        )]
        self.assertEqual([r["historical"] for r in batches.timeline(rows)],
                         [False] * 6 + [True, True])

    def test_launch_without_recorded_address_requires_original_owner_and_report(self):
        self.launch_error = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.dispatch("01")
        self.assertIsNone(self.row("01")["address"])
        self.terminal["parent"] = "other"
        with self.assertRaises(ValueError):
            self.reply("01")
        self.terminal["parent"] = self.main
        self.report.unlink()
        with self.assertRaises(ValueError):
            self.reply("01")
        self.assertIsNone(self.row("01")["address"])
        self.report.write_text("Recovered")
        self.reply("01")
        self.assertEqual(self.row("01")["address"], self.address)
        self.assertEqual(self.row("01")["state"], "awaiting_review")

    def test_negative_receipt_records_reason_and_delivers_once(self):
        self.launch_receipt = {"first_message": {"sent": False, "reason": "not ready"}}
        with self.assertRaisesRegex(ValueError, "not ready"):
            self.dispatch("01")
        row = self.row("01")
        self.assertEqual((row["address"], row["state"], row["unsent"]), (self.address, "dispatch_failed", 1))
        self.assertIn("not ready", row["note"])
        self.assertFalse(self.sends)

        self.terminal["state"] = "finished"
        with self.assertRaises(ValueError):
            self.cli("deliver", self.address, "01")
        self.terminal["state"] = "live"
        self.terminal["status"] = {"state": "blocked"}
        with self.assertRaises(ValueError):
            self.cli("deliver", self.address, "01")
        self.terminal["status"] = None
        send = batches.send_envelope

        def during_send(address, record):
            # A second invocation sees the committed claim before hc.send returns.
            with self.assertRaisesRegex(ValueError, "仅可补投"):
                self.cli("deliver", address, "01")
            send(address, record)

        with patch.object(batches, "send_envelope", during_send):
            self.cli("deliver", self.address, "01")
        with self.assertRaises(ValueError):
            self.cli("deliver", self.address, "01")
        self.assertEqual(self.sends, [batches.task_envelope(row)])
        self.assertIn(f"Read {self.task} by itself first.", self.sends[0])
        self.assertIn("read/write scope before any workspace inspection", self.sends[0])
        self.assertEqual(self.row("01")["state"], "dispatched")

    def test_missing_osc_and_uncertain_redelivery(self):
        self.wait_status = {"reason": "timeout", "status": None}
        for batch, error in (("01", KeyboardInterrupt()), ("02", TimeoutError())):
            with self.subTest(error=type(error).__name__):
                self.address = f"t{batch}"
                self.send_error = error
                with self.assertRaisesRegex(ValueError, "尚未发送"):
                    self.dispatch(batch, "--delivery", "send")
                self.assertEqual(self.row(batch)["unsent"], 1)
                count = len(self.sends)
                with self.assertRaises(type(error)):
                    self.cli("deliver", self.address, batch)
                with self.assertRaises(ValueError):
                    self.cli("deliver", self.address, batch)
                self.assertEqual(len(self.sends), count + 1)
                self.reply(batch)
                self.assertEqual(self.row(batch)["state"], "awaiting_review")

    def test_resume_rejects_target_drift_before_relabelling(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")
        original = copy.deepcopy(self.terminal)
        foreground = original["foreground"]
        changes = [
            {"foreground": {**foreground, "name": "cat", "argv": ["/bin/cat"]}},
            {"foreground": {**foreground, "cwd": str(self.home / "project-other")}},
            {"pid": 124}, {"argv": ["/bin/sh"]}, {"parent": "other"},
        ]
        for change in changes:
            with self.subTest(change=change):
                self.terminal = {**original, **change}
                with self.assertRaises(ValueError):
                    self.dispatch("02", "--resume", self.address)
                self.assertEqual(self.terminal["labels"]["batch"], "01")
                self.assertFalse(self.sends)
                self.assertEqual(len(json.loads(self.cli("list"))), 1)
        self.terminal = original
        self.terminal["foreground"]["cwd"] = str(self.project / "src")
        self.dispatch("02", "--resume", self.address)
        self.assertEqual(len(self.sends), 1)

    def test_resume_rechecks_foreground_after_the_label_changes(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")

        def change_after_label(executable, op, *args, **kwargs):
            result = self.core(executable, op, *args, **kwargs)
            if op == "label":
                self.terminal["foreground"].update(name="sh", argv=["/bin/sh"])
            return result

        with patch.object(batches, "command", change_after_label), self.assertRaisesRegex(ValueError, "前台程序"):
            self.dispatch("02", "--resume", self.address)
        self.assertFalse(self.sends)
        self.assertEqual(self.row("02")["state"], "dispatch_failed")

    def test_legacy_profile_resumes_without_new_columns(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")
        with closing(sqlite3.connect(batches.DB)) as db, db:
            db.execute("update batches set start_argv=null, launch_pid=null")
        self.terminal["foreground"]["argv"] = ["/absolute/bin/codex", "--no-daemon"]
        self.dispatch("02", "--resume", self.address)
        self.assertEqual(self.row("02")["state"], "dispatched")

    def test_node_process_titles_and_python_entry_point(self):
        self.dispatch("01")
        record = self.row("01")
        for agent, title in (("pi", "pi"), ("kimi", "kimi-code")):
            with self.subTest(agent=agent):
                argv = [agent, "--model", "test-model"]
                profile = {"agent": agent, "launch": " ".join(argv)}
                row = {**record, "start_argv": None, "snapshot": json.dumps(profile)}
                self.terminal["argv"] = argv
                self.terminal["foreground"].update(name="node", argv=[title, ""])
                batches.check_recipient(self.terminal, row, "01")
        argv = ["python3", "-u", "/fixture/reader.py"]
        row = {**record, "start_argv": json.dumps(argv), "snapshot": None}
        self.terminal["argv"] = argv
        self.terminal["foreground"].update(name="Python", argv=[*argv, batches.task_envelope(row)])
        batches.check_recipient(self.terminal, row, "01")
        self.terminal["foreground"]["argv"] = ["python3", "-u", "/fixture/other.py"]
        with self.assertRaisesRegex(ValueError, "前台程序"):
            batches.check_recipient(self.terminal, row, "01")

    def test_handover_lists_by_space_and_reviews_under_original_owner(self):
        self.dispatch("01")
        new_main = "t9"
        self.space["tabs"].append({"id": "new", "name": "next", "terminals": [{"terminal": new_main}]})
        self.cli("register", main=new_main)
        record, = json.loads(self.cli("list", "--space", "space", main=new_main))
        with self.assertRaisesRegex(ValueError, "Stale or unknown"):
            self.reply("01", main=new_main)
        self.reply("01", main=record["main"])
        with self.assertRaisesRegex(ValueError, "Stale or unknown"):
            self.cli("review", self.address, "01", "pass", "verified", main=new_main)
        self.cli("review", self.address, "01", "pass", "verified", main=record["main"])
        self.assertEqual(self.row("01")["state"], "approved")
        self.dispatch("02", main=new_main)
        self.assertEqual(self.terminal["parent"], new_main)


if __name__ == "__main__":
    unittest.main()
