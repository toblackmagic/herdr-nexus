# Changelog

## v0.2.2 (2027-01-02)

- The orchestration skill now guides the lead through delegating design, review and independent testing according to the risk of the change.
- Start new goals and independent checks in fresh conversations. The skill explains when to retain context for a follow-up and how to verify a reset before reusing a terminal.
- Review each Worker’s assignment separately from final delivery. A test report can pass review while a defect still blocks delivery. The skill covers fixes, design revisions and retesting when the build changes.

## v0.2.1 (2027-01-02)

- Fix `ENAMETOOLONG` when newly launched Workers look up tools such as `tar`, `rg` and `fd`. Nexus now decodes the core's PATH before adding local tool directories. Existing Workers keep their original environment.

## v0.2.0 (2026-12-30)

- Task Batches now shares a resizable right sidebar with Files and Changes. All three buttons show an icon and label. Click the highlighted button again to close the sidebar.
- Each Space remembers which right sidebar panel it last showed or whether it was closed.
- Retire the optional ⌘⇧B shortcut. Upgrading removes the original binding when it was installed by Nexus and is unchanged.
- Fix Worker profile reordering after scrolling the list.

## v0.1.0 (2026-12-29)

Configure Worker profiles once, run parallel reviews across local projects and follow each batch in its Herdr Space.

Download `herdr-nexus.tar.gz` and `SHA256SUMS` from this release. On macOS, run `shasum -a 256 -c SHA256SUMS` in the download directory. Extract the archive and follow the installation instructions in `README.md` or `README.zh-CN.md`.

### Added

- Upgrade or roll back the installed program while keeping Worker profiles, batch history, shortcuts and preferences. Upgrades check for local changes before replacing files.
- Pass `--profile-version` with `--profile` to dispatch against the exact role reviewed for a task.

### Fixed

- Dispatch, follow-ups and redelivery recheck the Worker profile when it changes mid-task. An interrupted launch can accept a verified receipt without sending the task twice.
- Launch and send requests sharing a database stay at least two seconds apart, even across processes.
- Worker placement waits for the selected tab to finish resizing before returning focus to the lead.
- Task Batches distinguishes an unsent assignment from a delivered task awaiting permission.
- Uninstall stops when another layout still needs Nexus modules.

## 2026-12-28

### Fixed

- Worker tabs now wait for consistent pane dimensions before choosing a split direction. This keeps the four-pane grid aligned during redraws.
- Task Batches shows `Blocked · Check terminal` when a matching live Worker needs attention. Live status leaves the recorded batch state and historical entries intact.

### Changed

- Dispatch requires `--profile` for configured Workers. A change to a profile’s name or duties requires a fresh session.
- The skill explains how to check launch commands, handle project trust and permission prompts, and verify receipts in narrow terminals.
