# Changelog

## 2026-12-28

### Fixed

- Worker tabs now wait for consistent pane dimensions before choosing a split direction. This keeps the four-pane grid aligned during redraws.
- Task Batches shows `Blocked · Check terminal` when a matching live Worker needs attention. Live status leaves the recorded batch state and historical entries intact.

### Changed

- Dispatch requires `--profile` for configured Workers. A change to a profile’s name or duties requires a fresh session.
- The orchestration skill now covers launch command repairs, Pi project trust, Claude Code Auto prompts and separate action approvals. It also explains how to validate batch IDs, limit synthetic tasks and verify wrapped receipts.

### Tests

- Added regression tests for split direction, stale pane dimensions, manual launch attempts with configured role IDs and resuming after a duty change.
