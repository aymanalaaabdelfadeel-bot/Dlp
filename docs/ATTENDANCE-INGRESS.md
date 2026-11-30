# Attendance feed from FingerTec Ingress (design)

Purpose: give the after-hours watch each person's real shift instead of one hospital-wide day, so a
nurse on 19:00-07:00 is judged against 19:00-07:00 and work outside it still alerts.

Hardware in the hospital: FingerTec Face ID 2 terminals (face + fingerprint, TCP/IP). Software:
**Ingress** (version to be confirmed on the attendance PC - About screen).

## The three possible paths, and which one to use

| Path | What it needs | Cost | Verdict |
| --- | --- | --- | --- |
| **Ingress Export Scheduler** writing the raw transaction log (Data Audit List) to a folder | Ingress build that has the scheduler (introduced around 2019), a folder on a machine FileGuard can read, hourly cadence, append on | Nothing per message; no credentials | **Preferred** |
| Read-only MySQL account on the Ingress database | MySQL version of Ingress (not the Access/MDB build), host, port, database, a read-only user | One DB account; couples FileGuard to an undocumented schema | Fallback |
| FingerTec BioBridge SDK over TCP/IP (port 4370, comm key) | A Windows service holding device keys, polling each terminal | SDK dependency, per-device fragility | Only for live "who is on site now" |

## Preferred path, in detail

1. On the attendance PC: Ingress -> Attendance module -> **Export Scheduler** -> Add Scheduler.
2. Report type: **Data Audit List** (raw clockings: User ID, Name, Clocking Time, Check Type).
3. Export Type 1, with the fields above; export path a share FileGuard can read; Auto Export period
   **Hourly**; **Append Data** on so one file grows instead of a thousand files.
4. FileGuard reads the new lines, maps `User ID -> Windows account`, and writes each person's
   working window into the after-hours overrides. It never writes to Ingress.

Reading is idempotent: FileGuard remembers the last line it processed per file and ignores anything
it has seen, so a re-run or a duplicate export changes nothing.

## Checking whether the build has the scheduler

Ingress -> About (or Help -> About) gives the version. If the Attendance module has no
**Export Scheduler** entry under it, the build is older than the feature and the MySQL path applies.
The version number goes in the setup note either way, so a later upgrade can switch paths.

## Fallback path (MySQL)

- Ingress MySQL defaults to port 3306; its installer default account is `fingertec` - do **not** use
  that. Create a dedicated read-only account for FileGuard (`GRANT SELECT` on the Ingress database
  only) and give the console those credentials through the environment, never the database.
- Inspect the schema read-only first, then read only the transaction-log table and the user table.
  Ingress has changed table shapes between builds, so the reader must fail loudly and say which
  column is missing rather than silently reporting nobody at work.

## What the hospital has to provide

1. Ingress version (About screen) and whether the database is Access (MDB) or MySQL.
2. If the scheduler exists: a folder on a share FileGuard can read, plus confirmation that append is
   on and the cadence is hourly.
3. If not: host, port, database name, and a read-only account created for FileGuard.
4. **The mapping between the terminal's User ID and the Windows account** FileGuard sees in file
   events. Without it, attendance cannot be tied to a person's file activity. This is the one
   load-bearing unknown; a small export of the Ingress user list is enough to start.
5. Whether shifts are already defined in Ingress. If they are, read them instead of asking anyone to
   retype them.

## Limits, stated

- Attendance says when someone clocked in, not when they were at a keyboard. A person can clock in
  and then read files from home; the feed narrows the window, it does not prove presence.
- A terminal that is offline loses clockings until it reconnects; the export catches up, the alert
  window does not.
- Night shifts that cross midnight are supported (the after-hours watch already handles a working day
  that crosses midnight).
