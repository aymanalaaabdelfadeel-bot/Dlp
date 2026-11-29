# Recovery engine hardening (local development branch)

Base: PR #2 head 74fbdad (includes PR #1) of Ziadsalah25/nilehope-fileguard. The recovery engine and its tests are identical on main (f8368991), PR #1 and PR #2, so the same patch applies to each.

## What changed
1. **Per-file error isolation.** One locked, unreadable, oversized or unsupported-path file is skipped and reported once. The scan continues, so deletions elsewhere are still detected and restored. A file that vanishes mid-scan is decided on the next scan. Status is `degraded` while any file is skipped.
2. **Overlong paths and names the console would reject** (over 400 characters, or containing `:`) no longer crash the worker. The path is shortened inside the event message and the path field is empty.
3. **Rename/move.** If a tracked file disappears and a file with identical content appears in the same scan, it is treated as a move: the old name is not restored and the history follows the new name. Only an unambiguous pair counts: exactly one new file with that content, no other tracked file with the same content, and the same modification time. Anything else is restored, which may leave a duplicate but never loses a file. A file changed during the move, or still inside the settle window, is not matched.
4. **Optional retention.** `maxVersionsPerFile` (default 0 = keep everything, the old behaviour). A positive value of 2 or more keeps the newest N versions per file; 1 is rejected because the next change would discard the last good copy. Stored copies are deleted only after the manifest that no longer lists them is saved, and only if no other file still references them.
5. **Rejected events.** If the console permanently rejects a queued event (HTTP 4xx other than 401, 403, 408, 429) it moves to `state\outbox-rejected` instead of blocking the events behind it.

## Tested on Linux only
`dotnet run --project tests/recovery-engine/FileGuard.Recovery.Tests.csproj -c Release` (22 scenarios, .NET 10.0.404 on Linux) and `python -m pytest -q` plus `ruff check services tests deploy/windows scripts` on Python 3.12 (the code imports `datetime.UTC`, so Python 3.11 or newer is required; no source change was made for that).

## Not validated
Windows NTFS behaviour, share-lock behaviour, the Windows Service, the PowerShell agents, GPO rollout, large volumes, the web console build. Do not use on real hospital files before a Windows lab run.

## Round 2 — Nov 29, 2026

1. **Long paths are now protected, not skipped.** On Windows the worker reaches paths beyond the legacy 260-character limit through the extended-length (`\\?\`) prefix, so such files are captured, SHA-256 verified and restored like any other file. The internal ceiling is 4000 characters, which is exactly what the console can record: the event-path validation was raised from 400 to 4000 and `recovery_events.relative_path` widened to `VARCHAR(4000)` (`schema.sql`, `schema.mysql.sql`, and a startup migration for existing MySQL/PostgreSQL databases). A path longer than 4000 characters is still skipped and reported once with a shortened path inside the message, never captured silently.
2. **Scan cost is linear.** The manifest is written once per scan instead of once per captured file, and the rename/move check counts each content hash once per scan instead of rescanning every history for every missing file. A first scan of a large share no longer rewrites the whole manifest for each file. Copies dropped by retention are deleted only after the manifest that no longer lists them is saved, so the crash-safety rule is unchanged.

Tested on Linux only: 23 recovery-engine scenarios (`dotnet run --project tests/recovery-engine/FileGuard.Recovery.Tests.csproj -c Release`, .NET 10.0.404) and 65 Python tests. The Windows extended-length prefix itself cannot be exercised here; the Windows lab run is still required before hospital use.

## Round 3 — Nov 30, 2026: approved delete

An administrator can authorise **one file** for deletion without recovery. It is a grant, not a remote command, so the project keeps its "no remote commands" posture:

- Console: `POST /api/console/recovery/purges` (session + CSRF) with device, relative path, a required reason and a window of 1-1440 minutes (default 60). `POST .../<key>/revoke` withdraws it before it is applied. Both are written to the hash-chained audit log with the console user's name.
- Delivery: the agent receives its own active grants as `approved_purges` on the heartbeat it already sends. Nothing ever connects in to the endpoint, and the feature is off unless `ENABLE_APPROVED_DELETE=1`.
- Effect on the agent: on its next scan it drops that file's stored copies (the manifest entry and every blob nothing else references) and stops capturing or restoring that path while the grant is active. The file itself is **not** deleted by FileGuard: an IT person deletes it normally in Explorer, and it is not restored. When the grant expires, normal protection resumes.
- Idempotence: the same grant is applied once, tracked in `state/purges.json` so a restart cannot resurrect the file, and reported as `delete_approved` with its grant ID, which marks the grant `applied` on the server.
- Guardrails: the path must be relative and inside the protected folder; an expired or invalid grant changes nothing; a purge is limited to the named device.

Tested: 28 recovery-engine scenarios and 77 Python tests, ruff clean, console production build clean.
