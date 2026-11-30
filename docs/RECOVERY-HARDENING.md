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

## Round 4 — Nov 30, 2026: policy skips, extension allowlist, reporting throughput

1. **Policy skips are not faults.** A file over `maxFileBytes`, or of a type outside `includeExtensions`, is a
   configuration skip. It is counted, it no longer sets the agent to `degraded`, and the status line reports
   `Left out by your settings (size limit or excluded type): N`. Real faults (locked, unreadable, invalid
   path, suspended protection) still degrade.
2. **Skip summaries instead of one event per file.** The first pass over a media-heavy tree used to write one
   `scan_failed` event per oversized file: measured 20,000 events and about 5 s of fsynced writes for 20,000
   skipped files. Now one summary per kind is written at most every 15 minutes, carrying the total and how many
   are new. Per-file detail stays in the local audit trail only when a file is a real fault.
3. **`includeExtensions` allowlist.** Optional list such as `[".docx", ".xlsx", ".pdf"]`; empty captures every
   type. Entries are normalised (a leading dot is added, case is ignored) and a wildcard is refused because an
   empty list already means everything. `maxFileBytes` still applies on top as a safety cap. A file captured
   before the allowlist was set keeps its history.
4. **Outbox batching and a bounded drain.** Events are sent up to 100 per request (the console limit) instead of
   one request each, and the reporter drains up to 10 batches per heartbeat instead of one. Measured: 5,000
   queued events drain in 50 requests and 146 ms locally; the old code made 5,000 requests. The reporting
   ceiling rises from 100 events per 5 s to 1,000.
5. **New scenarios** (38 total): scan cost and manifest size per file, a 2,000-file restore storm, retention
   bounds on disk, a 5,000-event outbox drain, an approved delete arriving through the heartbeat seam, policy
   skip counting and summary behaviour, a real read error still degrading, and the allowlist with its
   normalisation, refusals and interplay with the size limit.

## Round 5 — Nov 30, 2026: console-owned settings, self-service passwords

1. **Settings in the console, not in config files.** The Console has a Settings page. The file-type policy
   lives on the server (`worker_settings`, versioned) and rides the heartbeat the agent already sends: a save
   takes effect on the next heartbeat, usually within seconds, with no restart and no edit on the file server.
   The agent reports the version it is running, so the page shows which machines have caught up.
2. **The default is an exclusion list, not a long allowlist.** Everything is protected except video
   (`.mp4 .mkv .mov .avi .wmv .flv .webm .m4v .mpg .mpeg .3gp`), which is most of the bytes on a mixed share and
   rarely needs per-file restore. Removing an entry from the page protects that type again. An optional
   `includeExtensions` list still exists for a strict deployment: when it is set, only those types are captured.
   A type may not appear in both lists. `maxFileBytes` stays in each worker's local profile as a safety cap.
3. **Self-service passwords.** A console-created account gets a generated password and `must_change_password`.
   Nothing else opens until the person replaces it: the API answers `403 password_change_required` and the
   server-rendered pages redirect to `/account/password`. Any signed-in person can change their own password
   there with the current one. The policy is length (12 characters minimum, not the username, not padded with
   spaces), the change is audited as `user.password` with the actor and no secret, and the session's CSRF token
   is rotated. The `create-admin` CLI stays the bootstrap and reset path.
4. **Tests**: 41 recovery-engine scenarios (three new: console settings applied at runtime, a refused list
   leaving the current policy in force, and an excluded type never captured) and 101 Python tests (password
   flows, the forced-change redirect, the settings endpoints, and the version round-trip through the heartbeat).

## Round 6 — Nov 30, 2026: offline alerts by email

1. **One threshold, two uses.** The silence threshold (30 seconds by default, configurable 20 s – 24 h)
   decides both when the console shows a machine offline and when an alert mail goes out. The Windows
   monitor agent now heartbeats every 10 seconds (event forwarding stays at 30 s, the probe at 1 h), so a
   30-second threshold survives a slow collection pass without flapping; the recovery worker heartbeats
   every 5 seconds.
2. **SMTP settings in the console**: host, port, STARTTLS / SSL / none, username, sender, recipients,
   threshold and cooldown. The password is read from `FC_SMTP_PASSWORD` and never stored in a row or
   returned to the browser.
3. **Delivery**: the management worker loop checks every 30 seconds, sends one message per machine per
   cooldown, sends one "back online" note when the machine reports again, and records `alert.sent`,
   `alert.failed`, `alert.recovered`, `alert.settings.save` and `alert.test` in the audit trail. A refused
   save stores nothing; an SMTP failure is recorded and does not stop the next machine.
4. **Tests**: 117 Python tests (9 new for alerts: silence detection, cooldown, recovery notice, SMTP
   failure isolation, validation, role denial, the test button, and the environment-held password).

## Round 7 — Nov 30, 2026: Active Directory sign-in over LDAPS

1. **LDAPS by default.** `ad_auth` binds over TLS with `CERT_REQUIRED` (optional CA file) on 636, or
   StartTLS on 389. Plain `ldap` is refused by validation, so a bind password cannot cross the network
   in clear.
2. **Two binds, no password stored.** The read-only service account finds the user by `sAMAccountName`;
   a second bind as that user verifies the password; `memberOf` decides the role through the configured
   group map (highest role wins). The user's password only ever reaches the TLS connection.
3. **Mirrored accounts.** A successful AD sign-in creates or updates a local `admins` row with
   `source='ad'` and a random local hash, so it cannot be used for a local password sign-in. A local
   account of the same name always wins, which keeps the break-glass account out of AD's reach. An AD
   user whose groups map to nothing is refused and audited (`ad_denied:no-mapped-group`).
4. **Secrets and audit.** The service account password comes from `FC_LDAP_PASSWORD`; the settings row
   holds the bind DN and never the password. Sign-ins are audited as `login` with `success_ad`,
   `failed`, `ad_denied:<reason>` or `ad_error:<reason>`, and the settings save is audited as
   `ad.settings.save` (admin role only).
5. **Tests**: 9 new Python tests with the directory replaced by a stub (mapped role, wrong password,
   unmapped group, local break-glass precedence, mirrored account cannot use a local password, no
   attempt when switched off, no password in the audit trail, validation and role gating, role
   precedence). The ldap3 calls themselves still need a real domain controller.
