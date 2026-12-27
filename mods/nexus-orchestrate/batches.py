"""Local Herdr desktop dispatch, placement and batch review."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import uuid

APP_HOME = Path(os.environ.get("HERDR_APP_HOME", Path.home() / ".config/herdr-app"))
DB = APP_HOME / "herdr-nexus" / "batches.sqlite3"
MASTER_TAB = "master"
WORKER_TAB = re.compile(r"workers-(\d{2,})")


def command(*args, timeout=20):
    out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise ValueError((out.stderr or out.stdout).strip() or f"{args[0]} exited {out.returncode}")
    return json.loads(out.stdout or "{}")


def operate(action, **params):
    return command("herdr-app", "do", action, json.dumps(params))


def locations(spaces):
    for space in spaces:
        for tab in space["tabs"]:
            for pane in tab["terminals"]:
                if pane.get("terminal"):
                    yield pane["terminal"], space, tab


def topology():
    return command("herdr-app", "ls")["spaces"]


def locate(spaces, address):
    matches = [(space, tab) for terminal, space, tab in locations(spaces) if terminal == address]
    if len(matches) > 1:
        raise ValueError(f"无法唯一定位终端 {address} 的窗格。")
    return next(iter(matches), None)


def main_location(spaces, main):
    found = locate(spaces, main)
    if found is None:
        raise ValueError(f"找不到主终端 {main} 的窗格。请核对当前会话，再显式传入 --main 终端地址。")
    return found


def tab_terminals(tab):
    return [pane.get("terminal") for pane in tab["terminals"]]


@contextmanager
def layout_lock():
    with (DB.parent / "layout.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def is_live_worker(main, address):
    if not address:
        return False
    terminal = command("hc", "get", address, "--json")
    return terminal["state"] == "live" and terminal["parent"] == main and bool(terminal["labels"].get("worker"))


def register(db, main):
    with layout_lock():
        space, tab = main_location(topology(), main)
        space_id = space["id"]
        if command("hc", "get", main, "--json")["state"] != "live":
            raise ValueError("主终端已退出。请确认当前主终端并传入 --main。")
        siblings = [address for address in tab_terminals(tab) if address != main]
        if any(not is_live_worker(main, address) for address in siblings):
            raise ValueError("主会话页签还有其他窗格。请先让当前主会话使用独占页签，再登记 master。")

        old = db.execute("select main from space_mains where space=?", (space_id,)).fetchone()
        previous = [other for other in space["tabs"] if other["id"] != tab["id"] and other["name"] == MASTER_TAB]
        if previous and (len(previous) != 1 or not old or tab_terminals(previous[0]) != [old["main"]]):
            raise ValueError("所在 Space 的 master 名称已被其他页签使用。请核对主会话归属。")
        for address in siblings:
            place_worker(main, address, migrating=True)
        _, current = main_location(topology(), main)
        if current["id"] != tab["id"] or tab_terminals(current) != [main]:
            raise ValueError("主会话窗格布局已变化，请核对后重新登记。")
        if previous:
            operate("tab.rename", id=previous[0]["id"], name="")
        if current["name"] != MASTER_TAB:
            operate("tab.rename", id=current["id"], name=MASTER_TAB)
        command("hc", "label", main, "role=main", "--json")
        db.execute("delete from space_mains where main=? and space<>?", (main, space_id))
        db.execute("""insert into space_mains(space,main) values(?,?)
                      on conflict(space) do update set main=excluded.main""", (space_id, main))
        db.commit()
    print(space_id)


def migrate_history(db):
    # Only unassigned records can move. A later Space rename or terminal move
    # must never rewrite the ownership of an already filed batch.
    owners = {}
    for terminal, space, _ in locations(topology()):
        owners.setdefault(terminal, set()).add(space["id"])
    changed = 0
    for main, spaces in owners.items():
        if len(spaces) == 1:
            changed += db.execute("update batches set space=? where space is null and main=?",
                                  (next(iter(spaces)), main)).rowcount
    print(json.dumps({"assigned": changed, "unassigned": db.execute(
        "select count(*) from batches where space is null").fetchone()[0]}))


def worker_tab_number(tab):
    match = WORKER_TAB.fullmatch(tab["name"])
    if match:
        number = int(match[1])
        if number and tab["name"] == f"workers-{number:02d}":
            return number
    return None


def focus_terminal(tab, address):
    pane = next(p for p in tab["terminals"] if p.get("terminal") == address)
    operate("pane.focus", pane=pane["pane"])


def wait_for_placement(address, *, placed):
    for _ in range(40):
        found = locate(topology(), address)
        if bool(found) == placed:
            return found
        time.sleep(.1)
    raise ValueError(f"终端 {address} 的{'放置' if placed else '移出'}尚未确认。")


def keep_terminal(address, direction):
    # The window learns of a new core address asynchronously.
    for attempt in range(20):
        try:
            operate("terminal.keep", terminal=address, place=direction)
            return wait_for_placement(address, placed=True)
        except ValueError as exc:
            if "no running terminal" not in str(exc) or attempt == 19:
                raise
            time.sleep(.15)


def spanning_worker(sizes, dimension):
    largest = max(sizes, key=lambda address: sizes[address][dimension])
    others = [size[dimension] for address, size in sizes.items() if address != largest]
    extent = sizes[largest][dimension]
    if extent > max(others) + 1 and extent >= sum(others) - 2:
        return largest
    return None


def worker_split(sizes, full):
    # A focus change is not evidence of pane geometry during a redraw.
    first = next(iter(sizes))
    if len(sizes) == 2:
        horizontal = all(s["cols"] < full["cols"] * .8 and
                         s["rows"] >= full["rows"] * .9 for s in sizes.values())
        vertical = all(s["rows"] < full["rows"] * .8 and
                       s["cols"] >= full["cols"] * .9 for s in sizes.values())
        if horizontal:
            return first, "down"
        if vertical:
            return first, "right"
    else:
        wide = spanning_worker(sizes, "cols")
        tall = spanning_worker(sizes, "rows")
        if wide and not tall and sizes[wide]["cols"] >= full["cols"] * .9:
            return wide, "right"
        if tall and not wide and sizes[tall]["rows"] >= full["rows"] * .9:
            return tall, "down"


def split_worker_tab(tab, main):
    addresses = tab_terminals(tab)
    if len(addresses) == 1:
        return addresses[0], "right"
    full = command("hc", "get", main, "--json")
    previous = None
    for _ in range(20):
        sizes = {address: command("hc", "get", address, "--json") for address in addresses}
        split = worker_split(sizes, full)
        if split and split == previous:
            return split
        previous = split
        time.sleep(.1)
    raise ValueError(f"无法确认 {tab['name']} 的空余分格。请检查布局后重试 place。")


def place_worker(main, address, *, migrating=False):
    spaces = topology()
    space, master = main_location(spaces, main)
    if not migrating and (master["name"] != MASTER_TAB or tab_terminals(master) != [main]):
        raise ValueError("当前主会话需要独占 master 页签。请核对布局后重新 register。")
    if not is_live_worker(main, address):
        raise ValueError(f"{address} 不是该主会话的在运行 worker。")
    existing = locate(spaces, address)
    if existing and existing[0]["id"] != space["id"]:
        raise ValueError(f"worker {address} 已在另一个 Space 中，请核对归属。")

    tabs = sorted((tab for tab in space["tabs"] if worker_tab_number(tab) and tab["id"] != master["id"]),
                  key=worker_tab_number)
    try:
        if existing:
            tab = existing[1]
            if worker_tab_number(tab) and len(tab["terminals"]) <= 4 and all(
                    is_live_worker(main, child) for child in tab_terminals(tab)):
                return
        target = next((tab for tab in tabs if 1 <= len(tab["terminals"]) < 4 and all(
            is_live_worker(main, child) for child in tab_terminals(tab))), None)
        number = worker_tab_number(tabs[-1]) + 1 if tabs else 1
        name = f"workers-{number:02d}"
        if not target and existing and existing[1]["id"] != master["id"] and tab_terminals(existing[1]) == [address]:
            # A confirmed worker tab may already exist after a manual keep or a rename failure.
            operate("tab.rename", id=existing[1]["id"], name=name)
            return
        if existing:
            operate("terminal.park", terminal=address)
            wait_for_placement(address, placed=False)
        if target:
            focus_terminal(target, tab_terminals(target)[0])
            anchor, direction = split_worker_tab(target, main)
            focus_terminal(target, anchor)
        else:
            if tabs:
                # A new tab is inserted next to the selected one.
                operate("tab.select", id=tabs[-1]["id"])
            else:
                focus_terminal(master, main)
            direction = "tab"
        placed_space, placed_tab = keep_terminal(address, direction)
        if placed_space["id"] != space["id"] or (target and placed_tab["id"] != target["id"]):
            raise ValueError(f"worker {address} 的放置位置发生变化，请核对其实际页签。")
        if not target:
            if tab_terminals(placed_tab) != [address] or placed_tab["id"] in {tab["id"] for tab in space["tabs"]}:
                raise ValueError(f"worker {address} 的新页签尚未确认。")
            operate("tab.rename", id=placed_tab["id"], name=name)
    finally:
        focus_terminal(master, main)


def place(main, address):
    # Keep operations use the focused pane. Serialize layout changes across dispatches.
    with layout_lock():
        place_worker(main, address)


def launch_args(text):
    argv = shlex.split(text)
    if not argv or not argv[0].strip():
        raise ValueError("请填写启动命令。")
    return argv


def start_worker(main, worker, batch, cwd, name, argv):
    # terminal.run preserves the configured argv, including hc's template lookup.
    # Keep the core's search order; supplement it with this local caller's tools.
    path_result = command("hc", "exec", "--json", "--", "/usr/bin/printenv", "PATH")
    if path_result["code"] not in (0, 1) or path_result.get("truncated"):
        raise ValueError("无法读取本机 core 的程序搜索路径。")
    core_path = path_result["stdout"].rstrip("\n") or os.defpath
    paths = core_path.split(os.pathsep) + [p for p in os.get_exec_path() if os.path.isabs(p)]
    params = {"argv": argv, "parent": main, "caller": main, "cwd": cwd, "name": name,
              "keep": True, "die_with_parent": True, "wait": False,
              "labels": {"worker": worker, "batch": batch},
              "env": {"PATH": os.pathsep.join(dict.fromkeys(paths))}}
    request = {"jsonrpc": "2.0", "id": 1, "method": "terminal.run", "params": params}
    # A template may wait for readiness and an unfinished draft in the core.
    with subprocess.Popen(["hc", "connect"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        proc.stdin.write(json.dumps(request) + "\n")
        proc.stdin.flush()
        try:
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == 1:
                    if "error" in response:
                        raise ValueError(json.dumps(response["error"], ensure_ascii=False))
                    return response["result"]
        finally:
            proc.stdin.close()
    raise ValueError("启动回执中断，请先按父终端及批次标签核对实际终端。")


def task_envelope(row):
    role = json.loads(row["snapshot"])["name"] if row["snapshot"] else row["worker"]
    batch = row["batch"]
    return (f"[TASK_DISPATCH] batch={batch} worker={role}. Read {row['task']} by itself first. "
            "Follow its read/write scope before any workspace inspection or other checks. "
            "End your reply with exactly one unquoted line, substituting actual values: "
            f"[WORKER_COMPLETE] batch={batch} report=<absolute report path>, "
            f"[WORKER_QUESTION] batch={batch} <question>, or "
            f"[WORKER_BLOCKED] batch={batch} <reason>.")


def check_owner(terminal, row, batch):
    labels = terminal["labels"]
    if (terminal["parent"] != row["main"] or labels.get("worker") != row["worker"]
            or labels.get("batch") != batch or not terminal.get("cwd")
            or Path(terminal["cwd"]).resolve() != Path(row["cwd"]).resolve()):
        raise ValueError("终端的父项、角色、批次标签或启动目录与记录不符。")


def program_name(value):
    name = Path(value).name.casefold()
    if re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", name):
        return "python"
    return name


def check_recipient(terminal, row, batch):
    check_owner(terminal, row, batch)
    if terminal["state"] != "live" or (row["launch_pid"] and row["launch_pid"] != terminal.get("pid")):
        raise ValueError("原 worker 已退出或被替换，请按原配置新开终端。")
    fg = terminal.get("foreground") or {}
    if fg.get("cwd"):
        directory = Path(fg["cwd"]).resolve()
        project = Path(row["cwd"]).resolve()
        if directory != project and project not in directory.parents:
            raise ValueError("worker 前台工作目录已离开本批项目。")
    profile = json.loads(row["snapshot"]) if row["snapshot"] else {}
    actual = terminal.get("argv") or []
    configured = json.loads(row["start_argv"]) if row["start_argv"] else []
    if not configured and profile:
        configured = launch_args(profile["launch"])
    if not actual:
        raise ValueError("无法核对 worker 启动命令。")
    if terminal.get("template"):
        expected = configured[0] if configured else row["program"]
        if (terminal["template"] != expected or len(actual) != 3
                or program_name(actual[0]) != "sh" or actual[1] != "-c"):
            raise ValueError("worker 模板与原启动记录不符。")
        command_line = launch_args(actual[2])
    else:
        command_line = actual[:-1] if actual[-1].startswith("[TASK_DISPATCH] ") else actual
        if (configured and command_line != configured) or (
                not configured and program_name(actual[0]) != program_name(row["program"] or "")):
            raise ValueError("worker 启动命令与原记录不符。")
    exe = program_name(command_line[0])
    front = fg.get("argv") or []
    names = {program_name(s) for s in (fg.get("name"), *front[:1]) if s}
    shells = {"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "csh"}
    interpreters = {"python", "node", "ruby", "perl"}
    if exe in interpreters:
        # An interpreter alone does not identify the running script.
        arguments = front[1:]
        if arguments and arguments[-1].startswith("[TASK_DISPATCH] "):
            arguments = arguments[:-1]
        matches = exe in names and bool(front) and arguments == command_line[1:]
    else:
        agents = {exe, program_name(profile.get("agent", ""))} - shells - interpreters - {""}
        if "kimi" in agents:
            agents.add("kimi-code")  # Kimi 2 reports this process title under Node.
        matches = bool(names & agents)
        if not matches and len(front) > 1 and names & interpreters:
            matches = program_name(front[1]) in agents
    if not matches:
        raise ValueError("前台程序与原 worker 不符或无法确认，请核对终端后新开批次。")


def migrate_batch_states(db):
    """Upgrade pre-English ledgers once, before any state-dependent operation."""
    if db.execute("pragma user_version").fetchone()[0] >= 1:
        return
    legacy = {
        "派发中": "dispatching", "已派发": "dispatched", "待验收": "awaiting_review",
        "已通过": "approved", "待答复": "needs_input", "需返修": "needs_revision",
        "受阻": "blocked", "派发异常": "dispatch_failed", "已接续": "superseded",
    }
    db.execute("begin immediate")
    if db.execute("pragma user_version").fetchone()[0] == 0:
        db.executemany("update batches set state=? where state=?",
                       [(new, old) for old, new in legacy.items()])
        db.execute("pragma user_version = 1")
    db.commit()


def timeline(rows):
    """Rows are newest first. Only a delivered batch supersedes earlier work."""
    seen = set()
    for row in rows:
        terminal = (row["space"], row["main"], row["address"])
        historical = row["state"] == "superseded" or terminal in seen
        yield {**row, "historical": historical}
        if row["address"] and row["state"] not in {"dispatching", "dispatch_failed"}:
            seen.add(terminal)


def send_envelope(address, row):
    # hc owns draft_wait, including changes to it while a person's draft is active.
    command("hc", "send", address, task_envelope(row), "--json", timeout=None)


def manage_profiles(db, a):
    if a.action == "profiles":
        rows = db.execute("select * from profiles order by rowid")
        print(json.dumps([dict(row) for row in rows], ensure_ascii=False))
        return
    if a.action == "remove-profile":
        changed = db.execute("delete from profiles where id=? and version=?", (a.id, a.version))
    else:
        values = tuple(text.strip() for text in (a.name, a.duty, a.agent, a.launch))
        if not all(values):
            raise ValueError("请填写名称、职责、Agent 和启动命令。")
        launch_args(values[-1])
        if not a.id:
            profile_id = "role-" + uuid.uuid4().hex[:12]
            db.execute("insert into profiles(id,name,duty,agent,launch) values(?,?,?,?,?)",
                       (profile_id, *values))
            print(profile_id)
            return
        changed = db.execute("""update profiles set name=?, duty=?, agent=?, launch=?, version=version+1
                                where id=? and version=?""", (*values, a.id, a.version))
    if changed.rowcount != 1:
        raise ValueError("配置已变更，请重新打开后再编辑。")
    print(a.id)


def dispatch(db, a):
    task = Path(a.task)
    if not task.is_absolute() or not Path(a.cwd).is_absolute():
        raise ValueError("Expected absolute task and project paths")
    brief = task.read_text(encoding="utf-8")
    if not brief.strip() or not Path(a.cwd).is_dir():
        raise ValueError("需要非空任务单和存在的项目目录。")
    profile = None
    if a.profile:
        profile_row = db.execute("select * from profiles where id=?", (a.profile,)).fetchone()
        if not profile_row:
            raise ValueError("找不到指定的 Worker 配置。")
        if a.argv:
            raise ValueError("配置派发使用保存的启动命令。")
        profile = dict(profile_row)
        a.worker = profile["id"]
    elif db.execute("select 1 from profiles where id=?", (a.worker,)).fetchone():
        raise ValueError("已有角色必须使用 --profile 派发。")
    if a.keep_launch and not (profile and a.resume):
        raise ValueError("--keep-launch 仅用于续派已有配置的终端。")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,29}", a.worker):
        raise ValueError("Invalid worker name")
    if not re.fullmatch(r"[0-9]{1,3}[a-z]?(?:-[a-z0-9_-]+)?", a.batch):
        raise ValueError("Invalid batch number")
    key = (a.main, a.worker, a.batch)
    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
    if profile:
        argv = launch_args(profile["launch"])
        if a.resume:
            previous = db.execute("""select snapshot from batches where main=? and worker=? and address=?
                                     and snapshot is not null order by rowid desc limit 1""",
                                  (a.main, a.worker, a.resume)).fetchone()
            if not previous:
                raise ValueError("此终端没有该角色的启动快照，请按配置新开会话。")
            original = json.loads(previous["snapshot"])
            if any(original.get(k) != profile[k] for k in ("name", "duty")):
                raise ValueError("角色名称或职责已变更，请核对任务范围后按新配置新开会话。")
            changed = (original["agent"] != profile["agent"] or launch_args(original["launch"]) != argv)
            if changed and not a.keep_launch:
                raise ValueError("启动配置已变更。用新配置新开会话，或以 --keep-launch 明确沿用原终端的启动配置。")
            profile = {**profile, "agent": original["agent"], "launch": original["launch"]}
    program = profile["agent"] if profile else (Path(argv[0]).name if argv else None)
    snapshot = json.dumps(profile, ensure_ascii=False) if profile else None
    parent_space, master = main_location(topology(), a.main)
    space = parent_space["id"]
    db.execute("begin immediate")
    owner = db.execute("select main from space_mains where space=?", (space,)).fetchone()
    if not owner or owner["main"] != a.main:
        raise ValueError("当前终端尚未登记为所在 Space 的主会话。")
    if master["name"] != MASTER_TAB or tab_terminals(master) != [a.main]:
        raise ValueError("当前主会话需要独占 master 页签。请核对布局后重新 register。")
    previous = None
    if a.resume:
        previous = db.execute("""select rowid, * from batches where main=? and address=?
                                 order by rowid desc limit 1""", (a.main, a.resume)).fetchone()
        if not previous or previous["worker"] != a.worker or Path(previous["cwd"]).resolve() != Path(a.cwd).resolve():
            raise ValueError("此终端不属于该角色或项目。")
        if previous["state"] not in {"needs_input", "blocked", "approved", "needs_revision", "dispatch_failed"}:
            raise ValueError("上一批尚未交付或验收，请先核对台账。")
        terminal = command("hc", "get", a.resume, "--json")
        check_recipient(terminal, previous, previous["batch"])
    start_argv = previous["start_argv"] if previous else json.dumps(argv)
    pid = terminal.get("pid") if previous else None
    title = next((s.lstrip("# ").strip() for s in brief.splitlines() if s.startswith("# ")), task.stem)
    cursor = db.execute("""insert into batches(main,worker,batch,task,cwd,title,state,created_at,program,snapshot,
                           space,address,start_argv,launch_pid) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (*key, str(task), a.cwd, title, "dispatching", int(time.time()), program or (previous["program"] if previous else None),
                         snapshot, space, a.resume, start_argv, pid))
    rowid = cursor.lastrowid
    db.commit()
    row = db.execute("select rowid,* from batches where rowid=?", (rowid,)).fetchone()
    address = a.resume
    unsent = False
    placed = False
    try:
        parent = command("hc", "get", a.main, "--json")
        if parent["state"] != "live" or parent["labels"].get("role") != "main":
            raise ValueError("Registered main terminal is unavailable")
        if a.resume:
            check_recipient(command("hc", "get", address, "--json"), previous, previous["batch"])
            command("hc", "label", address, f"batch={a.batch}", "--json")
            check_recipient(command("hc", "get", address, "--json"), row, a.batch)
            send_envelope(address, row)
        else:
            if not argv:
                raise ValueError("Missing agent command")
            interactive = a.delivery == "send" or (a.delivery is None and Path(argv[0]).name == "kimi")
            slug = a.worker[:23].replace(".", "-")
            name = f"w-{slug}-{uuid.uuid4().hex[:6]}"
            result = start_worker(a.main, a.worker, a.batch, a.cwd, name,
                                  argv if interactive else [*argv, task_envelope(row)])
            address = result["address"]
            receipt = result.get("first_message") or {}
            unsent = interactive or receipt.get("sent") is False
            if receipt.get("sent") is False:
                raise ValueError(f"{address} 首条消息未送达：{receipt.get('reason') or 'core 未提供原因'}")
            db.execute("update batches set address=? where rowid=?", (address, rowid))
            db.commit()
            terminal = command("hc", "get", address, "--json")
            db.execute("update batches set launch_pid=? where rowid=?", (terminal.get("pid"), rowid))
            db.commit()
            if interactive:
                # Show readiness/trust dialogs while the worker is waiting for input.
                place(a.main, address)
                placed = True
                ready = command("hc", "wait", address, "--timeout", "60", "--json", timeout=65)
                if ready.get("reason") != "status" or ready.get("status") not in {"idle", "done"}:
                    raise ValueError(f"{address} 首条任务尚未发送，请检查就绪界面：{ready}")
                row = db.execute("select rowid,* from batches where rowid=?", (rowid,)).fetchone()
                check_recipient(command("hc", "get", address, "--json"), row, a.batch)
                unsent = False  # From here a transport failure has an unknown delivery outcome.
                send_envelope(address, row)
        set_dispatched(db, rowid)
    except Exception as exc:
        db.execute("""update batches set address=coalesce(address,?), state='dispatch_failed', note=?, unsent=?
                      where rowid=? and state='dispatching'""", (address, str(exc), int(unsent), rowid))
        db.commit()
        raise
    if not placed:
        try:
            place(a.main, address)
        except Exception as exc:
            status = command("hc", "get", address, "--json")
            if status.get("state") == "finished" and status.get("exit_code") not in (None, 0):
                reason = f"{address} 启动后退出（{status['exit_code']}），请用 hc read {address} 查看程序输出。"
                db.execute("update batches set state='dispatch_failed', note=? where rowid=? and state='dispatched'", (reason, rowid))
                db.commit()
                raise ValueError(reason) from exc
            db.execute("update batches set note=? where rowid=? and state='dispatched'",
                       (f"已派发，窗格放置待核实：{exc}", rowid))
            db.commit()
    print(address)


def set_dispatched(db, rowid):
    # A verified reply may have arrived while the sender was still returning.
    db.execute("update batches set state='dispatched', unsent=0, note=null where rowid=? and state='dispatching'", (rowid,))
    db.commit()


def deliver(db, row):
    if row["state"] != "dispatch_failed" or not row["unsent"]:
        raise ValueError("仅可补投明确未送达的首条任务；请先核对当前回合和报告。")
    main, address, batch = row["main"], row["address"], row["batch"]
    space, tab = main_location(topology(), main)
    owner = db.execute("select main from space_mains where space=?", (space["id"],)).fetchone()
    if (not owner or owner["main"] != main or space["id"] != row["space"] or
            tab["name"] != MASTER_TAB or tab_terminals(tab) != [main]):
        raise ValueError("请在仍登记为当前主会话的原终端补投。")
    if not Path(row["task"]).read_text(encoding="utf-8").strip():
        raise ValueError("原任务单为空。")
    terminal = command("hc", "get", address, "--json")
    check_recipient(terminal, row, batch)
    status = (terminal.get("status") or {}).get("state")
    if status not in (None, "idle", "done"):
        raise ValueError(f"{address} 尚未就绪：{status}")
    # The caller holds BEGIN IMMEDIATE and has already selected the latest row.
    db.execute("update batches set state='dispatching', unsent=0 where rowid=?", (row["rowid"],))
    db.commit()
    try:
        send_envelope(address, row)
    except Exception as exc:
        db.execute("update batches set state='dispatch_failed', note=? where rowid=? and state='dispatching'",
                   (str(exc), row["rowid"]))
        db.commit()
        raise
    set_dispatched(db, row["rowid"])
    print(address)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--main", default=os.environ.get("HC_TERMINAL_ID"))
    sub = p.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("list")
    scope = listing.add_mutually_exclusive_group()
    scope.add_argument("--space")
    scope.add_argument("--unassigned", action="store_true")
    sub.add_parser("register")
    sub.add_parser("migrate-history")
    sub.add_parser("recorded-spaces")
    purge = sub.add_parser("purge-closed")
    purge.add_argument("spaces", nargs="+")
    assign = sub.add_parser("assign-history")
    for field in ("space", "source-main", "worker", "batch"):
        assign.add_argument("--" + field, required=True)
    sub.add_parser("place").add_argument("address")
    d = sub.add_parser("dispatch")
    role = d.add_mutually_exclusive_group(required=True)
    role.add_argument("--profile")
    role.add_argument("--worker")
    d.add_argument("--keep-launch", action="store_true")
    for name in ("batch", "cwd", "task"):
        d.add_argument("--" + name, required=True)
    d.add_argument("--delivery", choices=["argv", "send"], help="首次启动时追加封套或就绪后发送")
    d.add_argument("--resume")
    d.add_argument("argv", nargs=argparse.REMAINDER)
    for name in ("reply", "review", "deliver"):
        s = sub.add_parser(name)
        for arg in ("address", "batch"):
            s.add_argument(arg)
        if name == "review":
            s.add_argument("decision", choices=["pass", "rework"])
        if name != "deliver":
            s.add_argument("text")
    sub.add_parser("profiles")
    save = sub.add_parser("save-profile")
    save.add_argument("--id")
    save.add_argument("--version", type=int)
    for name in ("name", "duty", "agent", "launch"):
        save.add_argument("--" + name, required=True)
    remove = sub.add_parser("remove-profile")
    remove.add_argument("--id", required=True)
    remove.add_argument("--version", required=True, type=int)
    a = p.parse_args()
    config_action = a.action in {"profiles", "save-profile", "remove-profile"}
    scoped_list = a.action == "list" and (a.space or a.unassigned)
    if not a.main and not (config_action or scoped_list or a.action in {"migrate-history", "assign-history", "recorded-spaces", "purge-closed"}):
        p.error("Missing main terminal")
    DB.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""create table if not exists profiles(
            id text primary key, name text not null, duty text not null, agent text not null,
            launch text not null, version integer not null default 1)""")
        if config_action:
            manage_profiles(db, a)
            return
        db.execute("""create table if not exists batches(main text, worker text, batch text, task text,
                    cwd text, title text, state text, address text, delivery text, note text,
                    primary key(main,worker,batch))""")
        db.execute("create table if not exists space_mains(space text primary key, main text unique not null)")
        fields = {"space": "text", "created_at": "integer", "program": "text", "snapshot": "text",
                  "start_argv": "text", "launch_pid": "integer", "unsent": "integer"}
        def columns():
            return {r["name"] for r in db.execute("pragma table_info(batches)")}
        if fields.keys() - columns():
            db.execute("begin immediate")
            for name in fields.keys() - columns():
                db.execute(f"alter table batches add column {name} {fields[name]}")
            db.commit()
        db.execute("create index if not exists batches_space on batches(space)")
        migrate_batch_states(db)
        if a.action == "register":
            register(db, a.main)
        elif a.action == "migrate-history":
            migrate_history(db)
        elif a.action == "recorded-spaces":
            rows = db.execute("select space from space_mains union select space from batches where space is not null")
            print(json.dumps([row["space"] for row in rows]))
        elif a.action == "purge-closed":
            # The mod supplies only IDs missing from a ready local layout. Recheck
            # with the running window before deleting these specific IDs together.
            topology = command("herdr-app", "ls")["spaces"]
            present = {space["id"] for space in topology}
            closed = [(s,) for s in set(a.spaces) - present if s and "/" not in s]
            db.executemany("delete from batches where space=?", closed)
            db.executemany("delete from space_mains where space=?", closed)
        elif a.action == "assign-history":
            spaces = command("herdr-app", "ls")["spaces"]
            if not any(s["id"] == a.space for s in spaces):
                raise ValueError("找不到目标 Space ID。")
            changed = db.execute("""update batches set space=? where space is null
                                    and main=? and worker=? and batch=?""",
                                 (a.space, a.source_main, a.worker, a.batch))
            if changed.rowcount != 1:
                raise ValueError("找不到这条未归属批次。")
        elif a.action == "dispatch":
            dispatch(db, a)
        elif a.action == "place":
            place(a.main, a.address)
            db.execute("update batches set note=null where main=? and address=? and note like '已派发，窗格放置待核实%'", (a.main, a.address))
        elif a.action == "list":
            if a.unassigned:
                rows = db.execute("select * from batches where space is null order by rowid desc")
            elif a.space:
                rows = db.execute("select * from batches where space=? order by rowid desc", (a.space,))
            else:
                rows = db.execute("select * from batches where main=? order by rowid desc", (a.main,))
            print(json.dumps(list(timeline(rows)), ensure_ascii=False))
        else:
            key = (a.main, a.address, a.batch)
            db.execute("begin immediate")
            row = db.execute("select rowid,* from batches where main=? and address=? order by rowid desc limit 1",
                             key[:2]).fetchone()
            if not row and a.action == "reply" and db.execute(
                    """select 1 from batches where main=? and batch=? and address is null
                       and state in ('dispatching','dispatch_failed')""", (a.main, a.batch)).fetchone():
                # A fresh argv launch can receive its task before we persist its address.
                terminal = command("hc", "get", a.address, "--json")
                row = db.execute("""select rowid,* from batches where main=? and worker=? and batch=?
                                    and address is null and state in ('dispatching','dispatch_failed')""",
                                 (a.main, terminal["labels"].get("worker"), a.batch)).fetchone()
                if row:
                    check_owner(terminal, row, a.batch)
                    db.execute("update batches set address=?, launch_pid=? where rowid=?",
                               (a.address, terminal.get("pid"), row["rowid"]))
            if not row or row["batch"] != a.batch:
                raise ValueError("Stale or unknown batch")
            if a.action == "deliver":
                deliver(db, row)
                return
            if a.action == "review":
                if row["state"] != "awaiting_review" or not a.text.strip():
                    raise ValueError("Expected a delivered batch and review conclusion")
                state = "approved" if a.decision == "pass" else "needs_revision"
                field = "note"
            else:
                marker = re.fullmatch(r"\[WORKER_(COMPLETE|QUESTION|BLOCKED)\] batch=(\S+) (.+)", a.text)
                if not marker or marker[2] != a.batch or row["state"] not in {"dispatched", "dispatch_failed", "dispatching"}:
                    raise ValueError("Invalid sentinel or batch state")
                if row["state"] == "dispatching" and row["address"]:
                    check_owner(command("hc", "get", a.address, "--json"), row, a.batch)
                if marker[1] == "COMPLETE" and not re.fullmatch(r"report=/\S.*", marker[3]):
                    raise ValueError("Expected absolute report path")
                if marker[1] == "COMPLETE":
                    report = Path(marker[3][len("report="):])
                    if not report.is_file() or not report.stat().st_size:
                        raise ValueError("报告须为本机存在且非空的文件。")
                state = {"COMPLETE":"awaiting_review", "QUESTION":"needs_input", "BLOCKED":"blocked"}[marker[1]]
                field = "delivery"
            db.execute(f"update batches set state=?, {field}=?, unsent=0 where rowid=?", (state, a.text, row["rowid"]))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(str(error))
