---
name: herdr-nexus
description: Coordinate local Workers in Herdr App with Herdr Nexus and hc. Use to inspect profiles and Task Batches, delegate design and review, manage Worker sessions, coordinate development and independent testing, verify delivery, request fixes or recover interrupted work.
license: Apache-2.0
compatibility: Requires an installed Herdr Nexus layout, a running local Herdr App and hc core, and POSIX Python 3 with sqlite3 and fcntl. The lead and Workers need access to the same absolute paths.
---

# Herdr Nexus

A **profile** defines a role, responsibilities, agent and launch command. A **Worker** is a terminal running that agent. A **batch** tracks one assignment, its brief, receipt and review.

- **Worker receiving `[TASK_DISPATCH]`** — Read the named brief by itself first. Follow the [Worker protocol](#worker-protocol).
- **Status or planning without delegation** — [Inspect the Space](#inspect-the-space), answer the request and stop. Leave profiles, tabs, terminals and reviews unchanged.
- **Lead coordinating work** — Verify the Space and roles, [choose the work needed](#plan-the-work), then [choose a session](#choose-a-session) before dispatch. If asked only for design or review, deliver that result and stop before implementation.

## Inspect the Space

Read the project instructions and the running Herdr configuration directory's `AGENTS.md` and optional `AGENTS.local.md`. Use the same absolute configuration directory as Herdr in every shell.

```sh
nexus_home="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
batchctl="$nexus_home/mods/nexus-orchestrate/batches.py"
herdr-app status
herdr-app ls
hc server status
python3 "$batchctl" dispatch --help
```

Check for errors. Locate the intended **local** Space by ID, tab and pane. Set `space` to that ID. Use this installed command in every project, even with the panel hidden. If it is missing or lacks `--profile-version`, check the installation before delegating.

```sh
python3 "$batchctl" profiles
python3 "$batchctl" list --space "$space"
```

Profiles are shared across local Spaces. The gear in **Task Batches** opens **Configure Workers**. Preserve the language of user-entered names, responsibilities, commands and reports. Omit secrets and unrelated records from summaries.

### Read the timeline

Results are newest first. Match `space`, `main` (lead terminal), `worker` (profile ID), `address` (Worker terminal) and `batch`.

| State | Panel label | Lead action |
| --- | --- | --- |
| `dispatching` | Dispatching | Check whether launch or delivery finished |
| `dispatched` | Dispatched | Wait for a verified receipt |
| `needs_input` | Needs input | Answer the question in a new brief |
| `blocked` | Blocked | Resolve the obstacle within scope |
| `awaiting_review` | Awaiting review | Check the report and the work |
| `approved` | Approved | Check the findings before releasing dependent work |
| `needs_revision` | Needs revision | Give the Worker a new batch with specific fixes |
| `dispatch_failed` | Dispatch failed | Check whether the task reached the terminal |
| `superseded` | Superseded | Consult the earlier record for context |

**Running** and **Blocked · Check terminal** reflect a matching live terminal. **Waiting for readiness**, **Unsent** and **Unsent · Check terminal** indicate pending delivery. Verify the actual turn and saved state before acting. A later delivered batch moves earlier work on that terminal into **History**. Check **No live terminal** for unresolved work.

## Plan the work

The lead owns the user goal, constraints, decisions across batches, final acceptance and user communication. Write down observable acceptance checks and identify which are required. Use only the roles needed for this goal.

- **Design.** Reuse an agreed plan or decide a straightforward change directly. For consequential trade-offs, cross-module changes or specialist work, ask a matching designer for a recommendation, alternatives, risks, implementation steps and a way to verify them.
- **Review.** For high-risk or disputed choices, prefer a fresh review by someone uninvolved in the design. Give them the goal, constraints and proposal. Ask for concrete gaps, unnecessary complexity and simpler options. Resolve findings and record the chosen approach in dependent briefs before implementation. Arrange a separate code review when implementation risk warrants it.
- **Verification.** For a local low-risk change, use developer self-checks and lead inspection. For cross-component behavior, critical user journeys, data integrity or release candidates, plan independent verification by a Worker uninvolved in implementation. Identify this role before development.

If a role is missing, the lead may cover the work within scope. Disclose the gap and label lead checks accurately. If independence is required and unavailable, leave that requirement open.

## Prepare a delegation

1. Locate the lead using `herdr-app ls` and `hc get "$main" --json`. Set `main` to the verified terminal address. Match the conversation, working directory, live program and pane. Focus and `HC_TERMINAL_ID` can be stale. Ask if ownership remains ambiguous.
2. Give the lead a dedicated tab. Resolve any conflicting `master` ownership. On first delegation or a change of lead, register the terminal and compare the returned Space ID with `space`. Registration labels the lead, names its tab `master` and may move its Workers to separate tabs.

```sh
python3 "$batchctl" --main "$main" register
```

### Check the profile

- Read `profiles` before each dispatch, revision, retry or resume. Match the task to the saved duty. Set `profile_id` and `profile_version` from the same row. If no role fits, report the missing capability.
- Use `--profile` and `--profile-version` together. Preserve the full saved command, program, model, account, provider, reasoning level and permission mode. Never override a configured role or reuse a deleted role with `--worker`. Re-read the profile on a version conflict.
- Commands split into quoted arguments. Shell features require an explicit trusted wrapper. Keep secrets out of briefs and launch arguments. Consult `hc --skill` for local startup requirements such as Codex support for `--no-daemon`.
- For a broken command, verify the executable, error and equivalent syntax with the installed CLI. Within authorization, save a private copy and repair only the launch field with `save-profile`, the current ID, version and unchanged metadata. Verify in a fresh harmless session. If verification fails, revert only your edit with its matching version. Leave uncertain changes alone. Report the cause, redacted change and outcome.

### Write one brief per batch

Use the verified absolute project or worktree root as `project`. For a Git project, check the baseline and protect existing edits and stashes. Create a private directory for briefs and reports.

```sh
project=$(git rev-parse --show-toplevel)
git status --porcelain
git stash list
job=$(mktemp -d "${TMPDIR:-/tmp}/herdr-nexus.XXXXXX")
```

Choose a fresh batch ID matching `[0-9]{1,3}[a-z]?(?:-[a-z0-9_-]+)?`, such as `01-api`. Save the brief before dispatch. Its first level-one heading becomes the card title. Specify the profile ID, version and duty, allowed reads and writes, inputs, acceptance checks and absolute report path. Give parallel Workers disjoint writes and separate reports. Assign shared resources to one owner at a time. Wait for prerequisite approval.

Include the applicable [Worker instructions](#worker-protocol) in the brief, especially for restricted reads. For development, name the agreed approach and self-checks. For a fix, link the original batch, reproduction evidence and required retest.

Before integrated testing, confirm the prerequisite changes are accepted and identify the running candidate (build ID or artifact digest, including uncommitted changes). Give the tester the goal, required checks, entry point, environment, test data, regression scope and evidence paths. Keep the candidate stable. Allow writes only to assigned reports, evidence and isolated test data.

Example brief for `$job/01-api.md`. Replace every placeholder with a verified value, including the absolute paths.

```markdown
# Check response fields

Batch 01-api. Use profile <id>, version <version> for API contract review.
Read only <project>/docs/api.md and <project>/api/schema.json.
Compare required response fields and types. Cite file and line numbers.
Write only <job>/01-api-report.md. Identify missing inputs or uncertainties.
```

### Choose a session

Decide separately for each Worker. A terminal address selects a destination. `--resume` does not reset the conversation.

- **New goal, phase, independent review or verification.** Start a fresh conversation even with the same role and files. Prefer a new terminal using the command below without `--resume`. Check the saved launch for automatic history restoration before dispatch. If freshness is uncertain, use a verified alternative within the saved role or report the gap.
- **Unfinished goal.** For a question, resolved blocker or targeted revision that needs prior dialogue, record the prior batch, remaining work and reason in the new brief. Otherwise start fresh.
- **Reuse a terminal for a fresh conversation.** Save the handoff first. Verify ownership, completed prior review where applicable, empty input and no active work, approvals or dialogs. Use only a locally confirmed reset command such as `/new`. Type it with `hc keys`, inspect with `hc read` before Enter and check the result. Require an explicit new-session confirmation or changed conversation ID. Idle status, cleared output and command echo are insufficient. If uncertain, preserve the terminal and open a new one. Record the evidence before [resuming](#continue-or-recover).
- **Interrupted delivery or missing receipt.** [Recover the original batch](#continue-or-recover) before starting another. Preserve its conversation.

## Dispatch and wait

```sh
worker=$(python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --profile-version "$profile_version" \
  --batch 01-api --cwd "$project" --task "$job/01-api.md")
```

Check the exit status and returned address. Track each Worker separately. Submit independent briefs in order. The helper spaces launch and send requests at least two seconds apart across processes sharing a database. Workers can run in parallel. Tabs start at `workers-01` and hold up to four terminals each.

First delivery normally passes the task at launch. A direct `kimi` launch defaults to interactive delivery. Use `--delivery send` for other agents that must report readiness first.

**Check each new session before waiting**, including recovery launches. Repeat these checks on a blocked event.

```sh
hc get "$worker" --json
hc read "$worker" --lines 60
```

- Match parent, labels, PID, directory, foreground program, actual arguments (excluding the task envelope), snapshot, model and permission mode.
- Read the screen even if status is missing. Trust only the exact authorized project or worktree. Check each separate action against the user's authorization. Pause when a path or permission is unclear. Preserve the configured mode. For example, when Claude Code offers Enter to stay in Auto, avoid switching modes.
- Read again after each action. Respect drafts and pending approvals. On narrow panes, temporarily zoom to verify clipped choices or wrapped receipts, then restore the layout and lead focus.

Wait for a single Worker or the next child event. Use `all` instead of `any` for a group checkpoint. Timeouts are in seconds.

```sh
hc wait "$worker" --timeout 900 --json
hc wait "$main" --children any --timeout 900 --json
```

On timeout, check progress and continue waiting if needed. A notification, idle status or exit calls for inspection. Use `hc get "$worker" --json` and `hc read "$worker" --lines 200` to check the latest turn and report.

## Worker protocol

Read the brief first. Verify the target and scope. Stop and flag work outside your role. Leave commits, publishing, deployment, delegation and permission changes to the lead unless explicitly authorized.

- **Development.** Check the diff, run relevant tests and fix in-scope failures. Report actual commands, outcomes, evidence and anything untested.
- **Independent verification.** Confirm the running version and data. Derive cases from the user goal before consulting developer results. Exercise the real entry point, relevant boundaries, failure recovery and regressions. Leave the implementation unchanged. For each check record pass, fail, blocked or untested with evidence. For defects include the version, steps, expected and actual results and impact.
- **Design or review.** Explain the recommendation or findings with evidence, consequences and actionable next steps. Stay within the requested phase.

For completion, write a nonempty report at the agreed path with deliverables, checks, evidence and gaps. For questions and blockers, explain the impact and available options. End your terminal reply with exactly one unquoted line using the actual batch and result.

```text
[WORKER_COMPLETE] batch=01-api report=/absolute/path/to/report.md
[WORKER_QUESTION] batch=01-api <question>
[WORKER_BLOCKED] batch=01-api <reason>
```

## Record and review

Set `receipt` to the verified final line from the Worker’s latest turn. Ignore examples, quoted prompts and old turns. For completion, confirm the exact report path is within scope and resolves to a nonempty regular file. Record the receipt once against the matching batch.

```sh
python3 "$batchctl" --main "$main" reply "$worker" 01-api "$receipt"
```

Only **Awaiting review** accepts a decision. Compare the report, actual work and evidence with the brief and baseline. Check write boundaries and reconcile reported totals. Set `decision` to `pass` or `rework` and `conclusion` to evidence and any requested changes. After a recorded question or blocker, resolve it and use a new batch and brief.

```sh
python3 "$batchctl" --main "$main" review "$worker" 01-api "$decision" "$conclusion"
python3 "$batchctl" list --space "$space"
```

### Decide whether to deliver

`WORKER_COMPLETE` submits a report. `pass` accepts that assignment. The lead decides whether the user goal is met. A thorough test report can pass while the product fails. For example, record “Testing complete. Build 7 duplicated a record on retry. Hold delivery pending fix and retest.” Keep the finding open across batches.

| Finding | Next action |
| --- | --- |
| Implementation defect | Assign a new fix batch to the responsible developer. Require self-tests, then verify the fix and related regressions on the new candidate with the planned level of independence. |
| Design defect | Pause affected work, revise the decision and review the changed assumptions. Update affected briefs, implementation and checks. |
| Missing evidence or inconsistent results | Request specific corrections from the reporting Worker. Use a new batch after a recorded review. |
| Environment blocked | Restore prerequisites within scope and rerun outstanding checks. Keep blocked or skipped required checks open. |
| Candidate changed | Confirm the new version, repeat affected checks and critical regressions, and justify any evidence carried forward. |

Continue authorized fixes and retests without waiting for routine approval. If attempts stall, reassess the cause and change approach. Escalate unresolved decisions with options and impact.

Inspect the critical path and high-risk evidence. Deliver only when all required checks hold for the current result and no blocking findings remain. Summarize the result, version where relevant, evidence, limitations and remaining risks. Otherwise identify the open checks and next action.

## Continue or recover

**Follow-up or revision.** Use a new ID and brief covering the previous decision and updated baseline. Recheck profiles, lead, project, foreground program, outstanding work, approvals and drafts. Use the following command only after [choosing a session](#choose-a-session) and recording a verified reset or a reason to retain the conversation.

```sh
python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --profile-version "$profile_version" \
  --batch 02-api --cwd "$project" --task "$job/02-api.md" --resume "$worker"
```

**Changed context.** Hand off evidence and edit ownership. Start a fresh session for a changed role name or duty, a different model, an exited Worker or uncertain identity. Use `--keep-launch` only when explicitly asked to retain the original launch for an unchanged role. In resumed snapshots, `version` identifies the reviewed profile and `launch_version` the running process.

**Interrupted dispatch.** Check the latest turn, batch and report before retrying. Never resend on an uncertain outcome. If delivery succeeded but the pane is missing, use `place` alone. If a receipt already arrived, use `reply` with the original identifiers. If only the receipt is missing and the Worker has finished, ask that Worker for just the receipt in the same batch.

```sh
python3 "$batchctl" --main "$main" place "$worker"
```

**Unsent task.** A trust prompt or timeout alone cannot establish delivery. Use `deliver` only for `dispatch_failed` with `unsent=1` after checking the original terminal is ready and never received the task. Recheck profile ID, version, name, duty, agent and command against the snapshot. On deletion or change, preserve the failed record and reassess the task for a new session and batch.

```sh
python3 "$batchctl" --main "$main" deliver "$worker" 01-api
```

**Changed lead.** Find the original `main`, `address` and `batch` with `list --space`. Use the recorded lead for outstanding replies and reviews. Register the new lead for new assignments.

Report each decision, evidence, unresolved risks and remaining work. Preserve user terminals and drafts. Closing a local Space can remove its batch records. Save durable evidence separately.
