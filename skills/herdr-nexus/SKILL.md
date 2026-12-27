---
name: herdr-nexus
description: Coordinate local Herdr App Workers with Herdr Nexus and hc. Use when asked to inspect Worker profiles or Task Batches, set up master and workers tabs, delegate by role, run parallel reviews in Herdr, collect reports, request revisions, resume a Worker, or recover an interrupted batch.
license: Apache-2.0
compatibility: Requires an installed Herdr Nexus layout, a running local Herdr App and hc core, and POSIX Python 3 with sqlite3 and fcntl. All participants need the same absolute project and report paths.
---

# Herdr Nexus

A **profile** stores a role, responsibilities, agent and launch command. A **Worker** is one terminal using that profile. A **batch** tracks one assignment, its brief, receipt and review.

- **Worker receiving a task** — Read the indicated brief first. Follow [Worker protocol](#worker-protocol) and stop after your receipt.
- **Status or planning request** — Inspect the requested Space and report what you found. Leave terminals, profiles, tabs and reviews unchanged.
- **Lead coordinating work** — Own the plan, assign independent work, verify evidence and communicate the result. For existing work, inspect the timeline before [recovery](#continue-or-recover).

## Inspect the installation

Read the applicable project instructions and the running window's `AGENTS.md` and optional `AGENTS.local.md`. Use the same environment for every command. If a shell starts fresh, restore the verified variables.

```sh
nexus_home="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
batchctl="$nexus_home/mods/nexus-orchestrate/batches.py"
herdr-app status
herdr-app ls
hc server status
```

Check errors and locate the intended **local** Space by ID, tab and pane. Set `space` to its ID. For another layout or a missing helper, check the installed layout's panel and helper path before querying. The public helper uses `herdr-nexus/batches.sqlite3` under the app home. Earlier custom panels may use a separate database. Querying a different helper can create an empty ledger and hide existing work from your view.

```sh
python3 "$batchctl" profiles
python3 "$batchctl" list --space "$space"
```

Profiles are shared across local Spaces. Open **Task Batches** beside the tab bar's plus button. The **Configure Workers** gear manages profiles. Preserve user-entered names, responsibilities, commands and reports in their original language. Summarize relevant roles, outstanding decisions and review results. Omit sensitive arguments and unrelated records.

### Read the timeline

The helper returns newest first. Match `space`, `main`, `worker` (profile ID), `address` (terminal) and `batch`. SQLite and `list` use the same lowercase English keys. The first batch command upgrades known legacy keys in place. Profile names, responsibilities, receipts and review notes keep their original text. Use the panel labels when reporting in English.

| Stored state | Panel label | Lead action |
| --- | --- | --- |
| `dispatching` | Dispatching | Check launch progress before retrying |
| `dispatched` | Dispatched | Wait for a verified receipt |
| `needs_input` | Needs input | Resolve the question and send a new brief |
| `blocked` | Blocked | Resolve the obstacle within scope |
| `awaiting_review` | Awaiting review | Check the report and actual work |
| `approved` | Approved | Release dependent work |
| `needs_revision` | Needs revision | Give the Worker a new batch with specific fixes |
| `dispatch_failed` | Dispatch failed | Check whether the task reached the terminal |
| `superseded` | Superseded | Consult the previous record for context |

**Running** appears while a matching live Worker reports `working` during dispatch or after delivery. A later delivered batch on the same terminal moves earlier entries into **History**. Pending and failed sends leave the previous entry visible. Check **No live terminal** for unresolved work. The approval count covers current live cards.

## Prepare a delegation

1. Use `herdr-app` for window structure and `hc` for programs, status and messages. Compare `herdr-app ls` with `hc get "$main" --json` for the candidate lead. Match the conversation, live program, working directory and pane. Focus and `HC_TERMINAL_ID` can be stale. Ask which pane owns the task if ambiguity remains.
2. Choose profiles by responsibility and launch command. Verify the requested program and model. Workers use the configured account, permissions and resources. Only edit profiles when requested. If no profile fits, identify the missing role or launch setting. Preserve model choices on failure.
3. Check the lead has a dedicated tab and resolve any conflicting `master` ownership. Register on first delegation or a change of lead. Registration labels the terminal `role=main`, names its tab `master` and may move its own Workers into separate tabs. Compare the returned ID with the intended Space before continuing.

```sh
python3 "$batchctl" --main "$main" register
```

Launch commands split into quoted arguments. Shell aliases, redirection and variable expansion require an explicit trusted wrapper. Keep secrets out of commands because snapshots include arguments. Consult `hc --skill` for local agent requirements, including Codex support for `--no-daemon`.

### Write a separate brief for each batch

Use the verified project or worktree root as `project`. For Git projects, start with the following checks.

```sh
project=$(git rev-parse --show-toplevel)
git status --porcelain
git stash list
job=$(mktemp -d "${TMPDIR:-/tmp}/herdr-nexus.XXXXXX")
```

Record relevant staged and unstaged changes in allowed paths, ownership and the starting revision. Redact private data. Preserve existing changes and stashes. Parallelize independent assignments with disjoint writes. Give shared interfaces, ports, simulators, databases and build directories one owner at a time. Hold dependent work until its prerequisite passes review.

Use a fresh number such as `01-api` or `02-ui` for every assignment, including follow-ups. Write the file before dispatch. Its first level-one heading becomes the card title. Replace all example paths with agreed absolute paths, including the actual report path under `$job`. Verify both processes can access them.

```markdown
# Check response fields

Batch 01-api. Review /work/project/docs/api.md against
/work/project/api/schema.json at the agreed revision. Read only these
two inputs. Write only /work/review/01-api-report.md.

Compare every required field and type. Report mismatches with file and
line references, checks performed, results and remaining uncertainties.
Stop and identify any missing input.

End with one of the following lines, filling in the actual result.
[WORKER_COMPLETE] batch=01-api report=/work/review/01-api-report.md
[WORKER_QUESTION] batch=01-api <question>
[WORKER_BLOCKED] batch=01-api <reason>
```

For implementation, add write boundaries, baseline, dependencies, acceptance criteria and verification commands. For UI checks, specify the build, entry point, data source, device and evidence paths. Keep durable evidence outside temporary storage.

## Dispatch and wait

Set `profile_id` to the selected profile's `id`. Save the example brief as `$job/01-api.md`. Check the exit status and returned address before using it.

```sh
worker=$(python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --batch 01-api --cwd "$project" \
  --task "$job/01-api.md")
```

The helper launches a direct child via `hc connect` and places it with `terminal.keep`. Tabs start at `workers-01` and hold up to four Workers each. Track each address separately even when several Workers share a profile. Inspect the ledger and screen on failure before retrying.

For first delivery, the helper normally appends the task as an argument. A direct `kimi` launch defaults to interactive delivery. Use `--delivery send` for other agents that need to report readiness first. Check any trust or permission prompt with the user when required.

Choose one wait command for the situation. Timeouts are in seconds.

```sh
hc wait "$worker" --timeout 900 --json
hc wait "$main" --children any --timeout 900 --json
hc wait "$main" --children all --timeout 900 --json
```

Use `any` for the next child event and `all` for a group checkpoint. If the host returns a running process handle, continue waiting on that process. On timeout, check progress and wait again if work continues. Handle user messages promptly. A core note, idle status or exit is a signal to inspect the actual turn.

```sh
hc get "$worker" --json
hc read "$worker" --lines 200
```

Check the parent, labels, PID, launch arguments, foreground program, project and latest turn. For programs without status events, inspect the output and report. Ignore example markers in prompts, stale turns and quoted messages. Leave approvals and unsent drafts intact.

## Worker protocol

Read the brief in isolation first. Confirm the target and scope. Perform only the assigned work. Leave commits, publication, deployment, further delegation and permission changes to the lead unless explicitly authorized.

Write a nonempty report at the agreed path before claiming completion. Include deliverables, inputs, actual environment, commands or manual steps, observed results, evidence and gaps. Explain the impact and options for any question or blocker. Reply in the Worker terminal so the lead can collect the result through core notes or the screen.

End with exactly one unquoted line, substituting the actual batch and result. Send no trailing text.

```text
[WORKER_COMPLETE] batch=01-api report=/absolute/path/to/report.md
[WORKER_QUESTION] batch=01-api <question>
[WORKER_BLOCKED] batch=01-api <reason>
```

## Record and review

Set `receipt` to the verified final line. For completion, check that the resolved path matches the agreed report, is within scope and contains a nonempty regular file. Record the original line against the latest batch for that Worker.

```sh
python3 "$batchctl" --main "$main" reply "$worker" 01-api "$receipt"
```

Questions and blockers need a decision and follow-up brief. Only **Awaiting review** accepts a review. Compare the report with the brief, inspect the actual changes against the baseline, and independently repeat relevant checks. Use `pass` when the acceptance criteria hold or `rework` with specific gaps. Include evidence and requested changes in `conclusion`.

```sh
python3 "$batchctl" --main "$main" review "$worker" 01-api "$decision" "$conclusion"
python3 "$batchctl" list --space "$space"
```

## Continue or recover

**Follow-up or revision.** Confirm the same lead, role, project, foreground program and available terminal. Check for outstanding work, approvals or drafts. Write a new brief identifying the prior batch, decision, remaining work and updated baseline.

```sh
python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --batch 02-api --cwd "$project" \
  --task "$job/02-api.md" --resume "$worker"
```

**Changed context.** Save a handoff with evidence and edit ownership before changing sessions. Start a new terminal for an exited Worker, uncertain identity, a different model or an isolated task. Use `--keep-launch` only on a resumed profile when the user wants its original launch settings.

**Interrupted dispatch.** Inspect the ledger, terminal and report. If the task arrived and only the pane is missing, restore placement. If a receipt already arrived, verify it and use the original identifiers with `reply`, even if launch bookkeeping was interrupted.

```sh
python3 "$batchctl" --main "$main" place "$worker"
```

**Unsent first task.** Use the following command only for a recorded dispatch failure with `unsent=1`, after checking the original terminal is ready and the task was never received. A timeout alone leaves delivery uncertain. Never force a send past an approval or draft.

```sh
python3 "$batchctl" --main "$main" deliver "$worker" 01-api
```

**Changed lead.** Find the original `main`, `address` and `batch` with `list --space`. Use the recorded lead for outstanding replies and reviews. Register the new lead for new assignments. Inspect legacy records with `list --unassigned` before considering any migration.

Finish with each batch's decision, evidence, unresolved risks and remaining work. Preserve user terminals and drafts. Closing a local Space can remove its batch records, so retain important evidence separately.
