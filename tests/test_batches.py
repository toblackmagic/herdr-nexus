"""Run the public batch commands against an isolated ledger and controlled core replies."""
import base64
from contextlib import closing, redirect_stdout
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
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
        tab = {"id": "tab", "name": "workers-01", "terminals": [{"terminal": t} for t in "ab"]}
        full = dict(cols=159, rows=46)
        half = dict(cols=77, rows=46)
        stale = dict(cols=159, rows=21)
        with patch.object(batches, "command", side_effect=[stale, stale, full, half, half, half, half, half]), \
                patch.object(batches, "operate"), patch.object(batches.time, "sleep"):
            self.assertEqual(batches.settle_worker_tab(tab, full), ("a", "down"))

    def test_spanning_pane_uses_visible_peers(self):
        quarter = dict(cols=77, rows=21)
        sizes = {"a": quarter, "b": quarter}
        stale = dict(cols=195, rows=60)
        for last, expected in [
            (dict(cols=159, rows=21), ("c", "right")),
            (dict(cols=77, rows=46), ("c", "down")),
            (dict(cols=200, rows=120), None),
            (dict(cols=200, rows=21), None),
            (dict(cols=159, rows=46), None),
        ]:
            with self.subTest(last=last):
                self.assertEqual(batches.worker_split({**sizes, "c": last}, stale), expected)

    def test_place_selects_and_settles_before_returning_to_master(self):
        def pane(t):
            return {"terminal": t, "pane": "p" + t}

        master = {"id": "m", "name": "master", "terminals": [pane("lead")]}
        workers = {"id": "w", "name": "workers-01", "terminals": list(map(pane, "abc"))}
        space = {"id": "s", "tabs": [master, workers]}
        actions = []
        active = "w"
        redraws = 0
        lead = iter([195, 159, 159])

        def operate(action, **params):
            nonlocal active
            actions.append((action, params))
            active = "m" if params.get("pane") == "plead" else "w"

        def get(exe, op, address, *args):
            nonlocal redraws
            if address == "lead":
                self.assertEqual(active, "m")
                return dict(cols=next(lead, 159), rows=46)
            self.assertEqual(active, "w")
            if address == "d":
                redraws += 1
                if redraws <= 2:
                    return dict(cols=200, rows=120)
            if address == "c" and redraws < 2:
                return dict(cols=159, rows=21)
            return dict(cols=77, rows=21)

        def keep(address, direction):
            self.assertEqual(actions[-1], ("pane.focus", {"pane": "pc"}))
            self.assertEqual((address, direction), ("d", "right"))
            workers["terminals"].append(pane(address))
            return space, workers

        with patch.multiple(batches, command=get, operate=operate, topology=lambda: [space],
                            keep_terminal=keep, is_live_worker=lambda *_: True), patch.object(batches.time, "sleep"):
            batches.place_worker("lead", "d")
            self.assertGreaterEqual(redraws, 4)
            self.assertEqual(active, "m")
            self.assertEqual(actions.count(("tab.select", {"id": "w"})), 2)
            # A place retry on an existing pane refreshes dimensions without another keep.
            batches.place_worker("lead", "d")
            self.assertGreaterEqual(redraws, 6)
            self.assertEqual(active, "m")
            with patch.object(batches, "grid_ready", return_value=False), self.assertRaisesRegex(ValueError, "place"):
                batches.place_worker("lead", "d")
            self.assertEqual(active, "m")

    def test_shared_master_measurement_restores_zoom(self):
        tab = {"terminals": [{"terminal": "lead", "pane": "p"}, {"terminal": "child"}]}
        half, full = dict(cols=77, rows=46), dict(cols=159, rows=46)
        with patch.object(batches, "command", side_effect=[half, half, full, full]), \
                patch.object(batches, "operate") as op, patch.object(batches.time, "sleep"):
            self.assertEqual(batches.master_size(tab, "lead"), full)
        self.assertEqual([call.args[0] for call in op.call_args_list], ["pane.focus", "pane.zoom", "pane.zoom"])


class DispatchIntervalTest(unittest.TestCase):
    def test_competing_cli_processes_space_out_handoffs(self):
        probe = """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
import batches
batches.DB = Path(sys.argv[2]) / 'batches.sqlite3'
batches.DISPATCH_INTERVAL = 0.12
with batches.dispatch_slot():
    print(batches.time.monotonic())
"""
        with TemporaryDirectory() as home:
            processes = [subprocess.Popen([sys.executable, "-IBc", probe, str(script.parent), home],
                                          text=True, stdout=subprocess.PIPE) for _ in range(3)]
            times = sorted(float(p.communicate(timeout=10)[0]) for p in processes)
            self.assertTrue(all(p.returncode == 0 for p in processes))
            self.assertTrue(all(b - a >= .119 for a, b in zip(times, times[1:])), times)


class WorkerPathTest(unittest.TestCase):
    def test_decodes_long_path_before_merging_caller_tools(self):
        core = [f"/opt/tool-{i}/bin" for i in range(24)] + ["/工具", "/bin"]
        raw = os.pathsep.join(core + ["/bin"]) + "\n"
        payload = base64.b64encode(os.fsencode(raw)).decode("ascii")
        self.assertGreater(len(payload), 255)
        result = dict(code=0, stdout=payload, truncated=False)
        with patch.object(batches, "command", return_value=result), \
                patch.object(os, "get_exec_path", return_value=["/bin", ".", "rel", "/extra", "/extra"]):
            self.assertEqual(batches.worker_path(), os.pathsep.join(core + ["/extra"]))

    def test_unset_or_empty_path_uses_default(self):
        for code, stdout in [(1, ""), (0, ""), (0, "Cg==")]:
            result = dict(code=code, stdout=stdout, truncated=False)
            with self.subTest(result=result), patch.object(batches, "command", return_value=result), \
                    patch.object(os, "get_exec_path", return_value=["/extra"]):
                self.assertEqual(batches.worker_path(), os.defpath + os.pathsep + "/extra")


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
        self.path_result = dict(code=0, stdout="L2Jpbgo=", truncated=False)
        self.real_start = batches.start_worker

        overrides = patch.multiple(
            batches, APP_HOME=self.home, DB=self.home / "batches.sqlite3",
            DISPATCH_INTERVAL=0,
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
        if op == "exec":
            self.assertEqual((address, *args), ("--json", "--", "/usr/bin/printenv", "PATH"))
            return self.path_result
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

    def start(self, main, worker, batch, cwd, name, argv, path):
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

    def edit(self, version=1, name="reviewer", duty="review", launch="codex --no-daemon"):
        self.cli("save-profile", "--id", self.profile, "--version", str(version), "--name", name,
                 "--duty", duty, "--agent", "codex", "--launch", launch)

    def remove(self):
        self.cli("remove-profile", "--id", self.profile, "--version", "1")

    def test_dispatch_sends_decoded_path_to_terminal_run(self):
        self.path_result["stdout"] = base64.b64encode(b"/core:/bin\n").decode("ascii")
        self.terminal = {"pid": 123}
        with patch.object(batches, "start_worker", self.real_start), \
                patch.object(os, "get_exec_path", return_value=["/bin", "/extra"]), \
                patch.object(subprocess, "Popen") as connect:
            proc = connect.return_value.__enter__.return_value
            proc.stdout = [json.dumps({"id": 1, "result": {"address": self.address}})]
            self.dispatch("01")
        request = json.loads(proc.stdin.write.call_args.args[0])
        self.assertEqual(request["method"], "terminal.run")
        params = request["params"]
        self.assertEqual(params["env"], {"PATH": "/core:/bin:/extra"})
        self.assertEqual(params["argv"][:2], ["codex", "--no-daemon"])
        self.assertEqual((params["parent"], params["caller"]), (self.main, self.main))
        self.assertEqual(params["labels"], {"worker": self.profile, "batch": "01"})

    def test_invalid_path_stops_dispatch_before_launch(self):
        for i, result in enumerate([
            dict(code=2, truncated=False, stdout=""),
            dict(code=0, truncated=True, stdout=""),
            dict(code=0, truncated=False, timed_out=True, stdout=""),
            dict(truncated=False, stdout=""),
            dict(code=0, stdout=""),
            dict(code=0, truncated=False),
            dict(code=0, truncated=False, stdout=42),
            dict(code=0, truncated=False, stdout="L2Jpbgo=!"),
            dict(code=0, truncated=False, stdout="AA=="),
        ], 1):
            batch = f"{i:02}"
            with self.subTest(result=result):
                self.path_result = result
                with self.assertRaisesRegex(ValueError, "PATH|搜索路径|stdout"):
                    self.dispatch(batch)
                self.assertIsNone(self.terminal)
                row = self.row(batch)
                self.assertEqual((row["state"], row["unsent"]), ("dispatch_failed", 1))

    def test_profile_version_pins_the_brief_even_after_equivalent_edit(self):
        self.edit()
        with self.assertRaisesRegex(ValueError, "版本"):
            self.dispatch("01", "--profile-version", "1")
        self.assertIsNone(self.terminal)
        self.assertEqual(json.loads(self.cli("list")), [])
        self.dispatch("01", "--profile-version", "2")

    def test_edit_during_topology_lookup_rejects_new_and_resumed_batches(self):
        def rename():
            self.edit(version=1 if self.terminal is None else 2, name="new reviewer")
            return [self.space]

        with patch.object(batches, "topology", rename), self.assertRaisesRegex(ValueError, "变更"):
            self.dispatch("01")
        self.assertIsNone(self.terminal)
        self.assertEqual(json.loads(self.cli("list")), [])
        self.dispatch("01")
        self.reply("01", "QUESTION")
        with patch.object(batches, "topology", rename), self.assertRaisesRegex(ValueError, "变更"):
            self.dispatch("02", "--resume", self.address, "--keep-launch")
        self.assertEqual(self.terminal["labels"]["batch"], "01")
        self.assertEqual(len(json.loads(self.cli("list"))), 1)
        self.assertFalse(self.sends)

    def test_removal_after_recording_prevents_argv_launch(self):
        with patch.object(batches, "worker_path", self.remove), self.assertRaisesRegex(ValueError, "删除"):
            self.dispatch("01")
        self.assertIsNone(self.terminal)
        self.assertEqual(self.row("01")["state"], "dispatch_failed")

    def test_wait_rechecks_current_profile_and_preserves_unsent(self):
        def during_wait(exe, op, *args, **kwargs):
            if op == "wait":
                change()
            return self.core(exe, op, *args, **kwargs)

        for batch, change in [
            ("01", lambda: self.edit(duty="implementation")),
            ("02", lambda: self.edit(version=2, name="new role")),
            ("03", lambda: self.edit(version=3, launch="codex --model newer")),
            ("04", lambda: self.cli("remove-profile", "--id", self.profile, "--version", "4")),
        ]:
            with self.subTest(batch=batch), patch.object(batches, "command", during_wait):
                self.address = "t" + batch
                with self.assertRaisesRegex(ValueError, "配置"):
                    self.dispatch(batch, "--delivery", "send")
                row = self.row(batch)
                self.assertEqual((row["state"], row["unsent"]), ("dispatch_failed", 1))
                with self.assertRaisesRegex(ValueError, "配置"):
                    self.cli("deliver", self.address, batch)
                self.assertEqual(self.row(batch), row)
                self.assertFalse(self.sends)

    def test_wait_with_unchanged_role_sends_once(self):
        self.dispatch("01", "--delivery", "send")
        self.assertEqual(self.row("01")["state"], "dispatched")
        self.assertEqual(len(self.sends), 1)

    def test_profile_can_change_while_redelivery_queues(self):
        self.wait_status = {"reason": "status", "status": "blocked"}
        with self.assertRaisesRegex(ValueError, "尚未发送"):
            self.dispatch("01", "--delivery", "send")
        before = self.row("01")
        with patch.object(batches, "DISPATCH_INTERVAL", 60), \
                patch.object(batches.time, "sleep", side_effect=lambda _: self.edit()), \
                self.assertRaisesRegex(ValueError, "版本"):
            self.cli("deliver", self.address, "01")
        self.assertFalse(self.sends)
        self.assertEqual(self.row("01"), before)

    def test_interrupted_readiness_can_be_retried_but_transport_is_uncertain(self):
        def interrupt(exe, op, *args, **kwargs):
            if op == "wait":
                raise KeyboardInterrupt()
            return self.core(exe, op, *args, **kwargs)

        with patch.object(batches, "command", interrupt), self.assertRaises(KeyboardInterrupt):
            self.dispatch("01", "--delivery", "send")
        self.assertEqual(self.row("01")["unsent"], 1)
        self.send_error = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.cli("deliver", self.address, "01")
        self.assertEqual(self.row("01")["unsent"], 0)
        with self.assertRaisesRegex(ValueError, "仅可补投"):
            self.cli("deliver", self.address, "01")
        self.assertEqual(len(self.sends), 1)

    def test_retry_cannot_use_a_stale_claim(self):
        self.wait_status = {"reason": "status", "status": "blocked"}
        with self.assertRaisesRegex(ValueError, "尚未发送"):
            self.dispatch("01", "--delivery", "send")
        with closing(sqlite3.connect(batches.DB)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("select rowid,* from batches").fetchone()
            self.cli("deliver", self.address, "01")
            with self.assertRaisesRegex(ValueError, "批次状态"):
                batches.deliver(db, row)
        self.assertEqual(len(self.sends), 1)

    def test_placement_failure_after_delivery_only_needs_place(self):
        with patch.object(batches, "place", side_effect=ValueError("redraw")):
            self.dispatch("01")
        row = self.row("01")
        self.assertEqual((row["state"], row["unsent"]), ("dispatched", 0))
        self.assertIn("redraw", row["note"])
        with self.assertRaisesRegex(ValueError, "仅可补投"):
            self.cli("deliver", self.address, "01")
        self.cli("place", self.address)
        self.assertIsNone(self.row("01")["note"])
        self.assertFalse(self.sends)

    def test_edit_before_retry_or_recovery_cannot_reach_old_terminal(self):
        self.wait_status = {"reason": "status", "status": "blocked"}
        with self.assertRaisesRegex(ValueError, "尚未发送"):
            self.dispatch("01", "--delivery", "send")
        before = self.row("01")
        self.edit(duty="implementation")
        self.terminal["status"] = {"state": "idle"}
        with self.assertRaisesRegex(ValueError, "职责"):
            self.cli("deliver", self.address, "01")
        with self.assertRaisesRegex(ValueError, "尚未发送"):
            self.reply("01")
        with self.assertRaisesRegex(ValueError, "职责"):
            self.dispatch("02", "--resume", self.address, "--keep-launch")
        self.assertEqual(self.row("01"), before)
        self.assertFalse(self.sends)

    def test_removed_profile_cannot_be_resumed_as_manual_worker(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")
        self.remove()
        with self.assertRaisesRegex(ValueError, "--worker"):
            self.cli("dispatch", "--worker", self.profile, "--batch", "02", "--resume", self.address,
                     "--cwd", str(self.project), "--task", str(self.task))
        self.assertFalse(self.sends)

    def test_recheck_profile_after_relabel(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")

        def during_label(exe, op, *args, **kwargs):
            result = self.core(exe, op, *args, **kwargs)
            if op == "label":
                self.edit(duty="different")
            return result

        with patch.object(batches, "command", during_label), self.assertRaisesRegex(ValueError, "职责"):
            self.dispatch("02", "--resume", self.address)
        self.assertFalse(self.sends)
        self.assertFalse(self.row("01")["historical"])

    def test_keep_launch_tracks_actual_version_across_followups(self):
        self.dispatch("01")
        self.reply("01", "QUESTION")
        for version, batch in [(1, "02"), (2, "03")]:
            self.edit(version=version, launch=f"codex --model test{version}")
            with self.assertRaisesRegex(ValueError, "--keep-launch"):
                self.dispatch(batch, "--resume", self.address)
            self.dispatch(batch, "--resume", self.address, "--keep-launch")
            snapshot = json.loads(self.row(batch)["snapshot"])
            self.assertEqual((snapshot["version"], snapshot["launch_version"]), (version + 1, 1))
            self.assertEqual(snapshot["launch"], "codex --no-daemon")
            self.reply(batch, "QUESTION")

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

    def test_legacy_writer_after_upgrade_can_still_be_reviewed(self):
        self.dispatch("01")
        for state in ("已派发", "待验收"):
            with closing(sqlite3.connect(batches.DB)) as db, db:
                self.assertEqual(db.execute("pragma user_version").fetchone()[0], 1)
                db.execute("update batches set state=?, note='旧备注', delivery='旧回执'", (state,))
            if state == "已派发":
                self.assertEqual(self.row("01")["state"], "dispatched")
        self.cli("review", self.address, "01", "pass", "已核对")
        row = self.row("01")
        self.assertEqual((row["state"], row["note"], row["delivery"]), ("approved", "已核对", "旧回执"))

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
        argv = self.terminal["argv"]
        self.terminal["argv"] = ["codex", "--model", "different"]
        with self.assertRaisesRegex(ValueError, "启动命令"):
            self.reply("01")
        self.terminal["argv"] = argv
        self.edit(duty="new duty")  # Verify the original launch, even after a later edit.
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
