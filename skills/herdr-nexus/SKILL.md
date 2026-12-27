---
name: herdr-nexus
description: Coordinate local Herdr App Workers with Herdr Nexus and hc. Use when asked to inspect Worker profiles or Task Batches, set up master and workers tabs, delegate by role, run parallel reviews in Herdr, collect reports, request revisions, resume a Worker, or recover an interrupted batch.
license: Apache-2.0
compatibility: Requires an installed Herdr Nexus layout, a running local Herdr App and hc core, and POSIX Python 3 with sqlite3 and fcntl. All participants need the same absolute project and report paths.
---

# Herdr Nexus

## Mandatory Worker configuration rules

- Before each dispatch, retry, revision or resume, read `profiles`. Match the work to the saved duty. Record the profile ID, version and relevant responsibility in the brief. A Worker must flag out-of-scope work before acting.
- Dispatch with `--profile` and the full saved command. Compare the snapshot, terminal arguments (excluding the task envelope), displayed model and permission mode. Never bypass a profile with a temporary command. Use `--keep-launch` only when explicitly requested.
- During orchestration, independently correct confirmed launch incompatibilities such as renamed flags, moved binaries or broken quoting. Verify equivalence using the installed CLI help, executable identity and error output. Preserve duties, wrapper behavior, agent, account, provider, model, reasoning level, permission policy and all other intended behavior. Never treat a gateway denial as permission to change modes.
- Check whether the previous task started before retrying. Preserve the original profile privately. Update only the launch field using `save-profile` with the existing ID, version and unchanged metadata. On a version conflict, re-read and reassess. Verify the saved command in a fresh session with a harmless probe, then continue without pausing for routine confirmation. If verification fails, revert only your own edit using the matching version.
- When equivalence cannot be established, preserve the original settings and continue independent work. In the final report include the cause, redacted changes, verification, rollback and remaining limitations. Never count a degraded run as a pass.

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

**Running** appears while a matching live Worker reports `working` during dispatch or after delivery. **Blocked · Check terminal** reflects a live prompt. Inspect the terminal before acting. Only a verified Worker receipt changes the recorded batch state. A later delivered batch on the same terminal moves earlier entries into **History**. Pending and failed sends leave the previous entry visible. Check **No live terminal** for unresolved work. The approval count covers current live cards.

## Prepare a delegation

1. Use `herdr-app` for window structure and `hc` for programs, status and messages. Compare `herdr-app ls` with `hc get "$main" --json` for the candidate lead. Match the conversation, live program, working directory and pane. Focus and `HC_TERMINAL_ID` can be stale. Ask which pane owns the task if ambiguity remains.
2. Choose profiles by responsibility and launch command. Verify the requested program and model. Workers use the configured account, permissions and resources. Limit automatic edits to the compatibility repairs above. If no profile fits, identify the missing role or launch setting. Preserve model choices on failure.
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

For synthetic exercises, list the only allowed inputs, commands and report path. Supply the baseline yourself. Example for a question drill: “Use only this brief. The simulated sample size is missing. Explain the impact and suggest a value. Return QUESTION without searching the repository, running commands or writing a report.” Supply the missing input in a new follow-up batch.

Use a fresh number such as `01-api` or `02-ui` for every assignment, including follow-ups. Before writing the brief, match the entire ID against `[0-9]{1,3}[a-z]?(?:-[a-z0-9_-]+)?`. For example, `2b-ui` is valid and `v1-3` is invalid. Write the file before dispatch. Its first level-one heading becomes the card title. Replace all example paths with agreed absolute paths, including the actual report path under `$job`. Verify both processes can access them.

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

For first delivery, the helper normally appends the task as an argument. A direct `kimi` launch defaults to interactive delivery. Use `--delivery send` for other agents that need to report readiness first.

**Check every fresh session before a long wait**, including recovery launches. Run `hc get ADDRESS --json` to verify parent, batch, program and working directory. Run `hc read ADDRESS --lines 60` even if status is missing. Repeat on a blocked event. If options are clipped, temporarily zoom the target pane, then restore the layout and lead focus.

1. Match the trust prompt to the exact authorized project or worktree. Apply existing authorization directly. For Pi’s `Trust project folder?`, use `hc keys ADDRESS enter` once when project-level `Trust` is selected and authorized. For session-only authorization select `Trust (this session only)`. Never trust the parent. Pause on ambiguous paths or insufficient authorization.
2. When Claude Code shows `Auto mode can't check actions in this session` with `enter to stay in auto mode`, press Enter once to preserve Auto. This can appear on first tool use. Avoid Shift+Tab, which changes modes.
3. Read the screen after each key action. A separate approval may default to No. Check the exact command or file and scope. Select one-time Yes only for necessary authorized actions, verify the selection, then confirm. Decline unrelated exploration. Report gateway limitations and any manual approvals.
4. Verify whether the original assignment started or finished before retrying. Trust and approval dialogs alone do not justify changing the launch command or resending the task.

After filling a Worker tab, compare the four terminals’ rows and columns with the lead using `hc get ADDRESS --json`. Each should occupy about half the width and height. Four addresses alone do not confirm a grid.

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

On narrow panes, check for visual wrapping of the final line against the exact batch and report path. Never infer missing text from the dispatch prompt. Set `receipt` to the verified final line. For completion, check that the resolved path matches the agreed report, is within scope and contains a nonempty regular file. Record the original line against the latest batch for that Worker.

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
