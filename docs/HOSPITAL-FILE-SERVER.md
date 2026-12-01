# FileGuard on a hospital file server

This is the recovery worker's deployment guide. The console (the web application and database) runs
somewhere else: a Docker host or a native Windows install, covered by `LOCAL-WINDOWS.md`,
`WINDOWS_DEPLOYMENT.md` and `deploy/windows/HOSPITAL_SETUP.md`. This document only covers the agent
that runs on the file server and protects a folder tree.

## 1. What the worker does, and what it does not

It keeps a content copy of every file under one folder tree, verifies every copy by SHA-256, and puts
a deleted file back when the next scan finds it missing. That is the whole job.

It does **not**:

- block a delete, or change a share or NTFS permission. A user with Delete permission can still delete.
  FileGuard recovers afterwards.
- restore a folder. If the parent directory is gone, the worker reports `restore_failed` and waits for
  an administrator, because recreating directory structure is a policy decision it does not make.
- keep full metadata. Content and the modification time are preserved; ACLs, owner, alternate streams
  and creation time are not.
- follow links, junctions or reparse points. Those paths are skipped on purpose.
- protect files larger than `maxFileBytes` (default 100 MiB), or of a type outside an optional
  `includeExtensions` allowlist. Those are **policy skips**: counted, summarised at most every 15
  minutes, and they do not mark the agent degraded. Older copies of a path that grows past the limit
  stop being restored.
- run two instances over the same state folder. A second instance refuses to start.

## 2. Size the job before installing

The worker re-reads and re-hashes every protected file on every scan. There is no size or timestamp
shortcut. Cost per scan therefore tracks total bytes, not what changed.

Measured in the development lab (single vCPU Linux box, warm page cache, not a hospital server):

| Tree | First pass | Unchanged pass |
| --- | --- | --- |
| 5,000 files x 2 KB | 1.2 s | 0.6 s |
| 50,000 files x 1 KB | 14.3 s | 6.5 s (about 0.13 ms per file) |
| 100 files x 1 MB (100 MB) | 0.14 s | 0.10 s |

A first pass also writes a full copy of everything into the repository, so the repository volume must
have room for the protected data before day one.

A single pass over a whole volume, at realistic storage speeds:

| Storage | 1 TB | 5 TB | 25 TB |
| --- | --- | --- | --- |
| 1 GB/s (local SSD, warm cache) | 17 min | 1.4 h | 7 h |
| 300 MB/s (SAN) | 56 min | 4.6 h | 23 h |
| 150 MB/s (file server HDD) | 1.9 h | 9.3 h | 46 h |
| 100 MB/s (1 GbE) | 2.8 h | 14 h | 69 h |

The scan loop starts the next pass as soon as one finishes, so a tree that takes longer than the
interval is scanned continuously.

**Scoping.** The only scope knob is `protectedRoot`: one folder tree per worker, recursively. There is
no per-subfolder rule inside a tree. To cover several document folders, run one worker per subtree,
each with its own repository and state folder. Two optional filters narrow what gets captured:

- `includeExtensions`: for example `[".docx", ".xlsx", ".pdf"]`. When set, only those types are captured.
  Empty (the default) captures every type. This is the precise way to protect documents on a mixed share.
- `maxFileBytes`: a safety cap that applies on top of the allowlist. Default 100 MiB.

Files excluded by either filter are counted as policy skips, never as errors. They cost one stat per
scan, no reads, and the agent stays healthy.

**Practical guidance:** point the worker at the document share that needs per-file recovery, not at a
bulk archive or an imaging volume. For anything in the tens of terabytes, Volume Shadow Copy and the
existing backup are the right tools; FileGuard's value is a per-file, post-delete restore of documents.
If the whole tree must be covered, treat that as a development item (USN journal change tracking),
not a configuration change.

Record these two numbers on the server before deploying: file count and total size. They decide
everything below.

## 3. Permissions plan

Three separate folders, and only one of them is on the share:

| Folder | Example | Who may write |
| --- | --- | --- |
| Protected tree | `E:\Shares\NileHope` | Domain users, per the share policy; the worker only reads |
| Repository | `F:\FileGuard\repository` | SYSTEM and local Administrators only |
| State | `C:\ProgramData\NileHopeFileGuard\state` | SYSTEM and local Administrators only |

The installer applies those ACLs to the repository and state folders. Ordinary share users must never
reach them: the repository holds a copy of every protected document.

On the share itself, NTFS decides who can delete. Two honest options:

- **Domain users keep Modify** (edit, rename and delete all work), and FileGuard is the safety net.
  This is the option that fits the product: it recovers, it does not prevent.
- **Deny Delete and Delete subfolders and files** for domain users, with IT keeping Full control.
  Deletion becomes impossible for users, and so does renaming, because renaming a file requires the
  Delete permission in NTFS.

A third folder for approved deletes is not needed: that is a console action, not a share permission
(see section 6).

## 4. Prepare the console

On the console host:

1. Enrollment is closed until you open it: console Settings, **Agent enrollment**, choose the hours and
   copy the token shown once. The worker needs that token once, to enroll, and the window closes itself
   when it ends. For a scripted install, `ENROLLMENT_ENABLED=1` plus `ENROLL_TOKEN` in `.env` (Docker) or
   `runtime.json` (native Windows install) keeps the older path working.
2. `ENABLE_APPROVED_DELETE=1` if IT staff will use approved delete. Off by default.
3. At least one console account exists for the person who will approve deletes. That account name is
   what appears in the hash-chained audit log as the actor.

Console accounts have one of three roles: `viewer` reads every page and changes nothing, `approver`
approves and revokes deletes, changes settings, adds shares and decides uploads, and `admin` also
creates accounts, changes roles and disables people. Accounts are created on **Console accounts** with
a generated password shown once. The last active admin cannot be demoted or disabled, and a disabled
account loses its session immediately. Accounts created before roles existed keep full admin rights.

## 5. Install

1. Download the release asset for the version you want:
   `FileGuard-Recovery-vX.Y.Z-win-x64-self-contained.zip` (no .NET runtime needed) or
   `...-framework-dependent.zip` (requires the .NET 10 and ASP.NET Core 10 runtimes).
2. Verify it against `SHA256SUMS.txt` from the same release:
   `Get-FileHash .\FileGuard-Recovery-*.zip -Algorithm SHA256`
3. Unzip on the file server, for example to `C:\FileGuard\recovery`.
4. Copy `recovery-profile.example.json` to `recovery-profile.json` and fill it in. Keep it out of source
   control; it holds the enrollment token.
5. Preflight. This changes nothing:
   ```powershell
   .\Install-RecoveryWorker.ps1 -PreflightOnly -ProfilePath .\recovery-profile.json
   ```
6. Read the warnings, then install:
   ```powershell
   .\Install-RecoveryWorker.ps1 -ProfilePath .\recovery-profile.json
   ```

The installer copies the binaries into `C:\ProgramData\NileHopeFileGuard\recovery\bin`, writes the
configuration, secures the folders, registers the scheduled task `NileHopeFileGuard-Recovery` (runs as
SYSTEM at startup, restarts on failure, one instance only) and starts it. It writes
`install.json` with the paths it used, which the uninstaller reads.

For a folder already added under **Shared folders** on a PC that already has the monitoring agent,
the release zip also has a one-command path. Run it on that PC from the unzipped release folder:

```powershell
.\Enable-MonitoredFolderRecovery.ps1 -ProtectedRoot 'C:\Users\windows\Desktop\PrimeCareStg' -TestRoundTrip
```

The script checks that the console assigned that exact folder to this PC, asks the console for a
separate recovery-worker identity using the monitor's existing credential, installs a worker with
auto-restore on, and runs an optional create/delete/restore round trip. It never prints an agent key.
Each monitored folder gets its own worker, state folder and repository. Copies contain the protected
files, so they stay restricted to SYSTEM and local Administrators; size the repository for a full
copy plus the versions you keep.

The same executable also supports registration as a Windows service through `sc.exe` if your team
prefers services to scheduled tasks. The scheduled task is what the installer sets up, because it
matches the rest of the project's Windows tooling.

## 6. Verify

1. Console **Devices**: the file server appears online within a minute.
2. Console **Recovery**: the agent is listed, and the version count grows during the first pass.
3. Round trip: create a small text file under the protected tree, wait for a scan, delete it, and
   confirm the console shows `restored` and the file is back with the same content. Auto-restore is
   on by default; set `autoRestore: false` only for a monitoring-only lab.

## 7. Approved delete for IT staff

This is the console path for "delete this file for real, do not bring it back":

1. IT signs in to the console and opens **Recovery → Approved delete**.
2. They enter the device, the relative path inside the protected tree, a reason, and a window
   (1 to 1440 minutes, default 60).
3. The grant is audited with their console username, then delivered to the agent on its next heartbeat
   (every 5 seconds). Nothing connects in to the agent.
4. On its next scan the agent drops that file's stored copies and stops capturing or restoring that
   path while the grant is active.
5. IT then deletes the file normally. It is not restored. When the window ends, protection resumes.

Two things to say out loud: purging stored copies is irreversible, and a grant matches the exact path
string, so renaming instead of deleting leaves the file protected under its new name.

## 8. Disk growth

- Default `maxVersionsPerFile: 0` keeps every version forever. Set a number (3 is a reasonable start)
  before deploying to a share with real editing traffic. `1` is refused: it would drop the last good
  copy on the next change.
- The console Settings page also configures offline email alerts: SMTP server, sender, recipients, the
  silence threshold (30 seconds by default) and the repeat cooldown. The SMTP password is set as
  `FC_SMTP_PASSWORD` in the console's environment, not in the page.
- The console Settings page is the normal place to change the file-type policy: everything is protected except
  video by default, and a save reaches every connected worker on its next heartbeat without a restart. The
  worker's own profile still decides paths, `maxFileBytes` and restore limits.
- `includeExtensions` cuts the repository to the types you list. On a mixed share that is the difference
  between a few terabytes and a few hundred gigabytes.
- Copies are deduplicated only by exact content hash. Two byte-identical files share one copy; two
  documents that differ by one character do not.
- Plan the repository volume from measured churn, not from share size: a week of watching the console
  version count tells you more than any table. As a starting point, keep the repository on its own
  volume with free-space alerting, and never on the protected volume.

## 9. Upgrade

1. Stop the task: `Stop-ScheduledTask -TaskName NileHopeFileGuard-Recovery`
2. Replace the contents of the `bin` folder with the new release.
3. Start the task: `Start-ScheduledTask -TaskName NileHopeFileGuard-Recovery`

State, manifest and stored copies are untouched by an upgrade; the configuration file stays as it is.
The engine validates the manifest at startup and refuses to run on a manifest it cannot parse, so a
bad upgrade fails loudly instead of quietly losing history.

## 10. Rollback and uninstall

```powershell
.\Uninstall-RecoveryWorker.ps1              # stops the task, removes program and configuration, keeps copies
.\Uninstall-RecoveryWorker.ps1 -RemoveData  # also deletes state and repository: no recovery history remains
```

The protected folder is never modified by either script. After uninstalling, the console still lists
the device until it stops reporting.

## 11. What still needs validation in a Windows lab

These are not covered by the Linux test suite and must be checked on a real server before a pilot:

- Real NTFS behaviour: long paths through `\\?\`, locked files held open by Excel or Word, ACL-denied
  reads, junctions and DFS namespaces.
- FileSystemWatcher under real user load. The default buffer is 8 KB; when it overflows the worker logs
  a gap and relies on the periodic full scan, which is the cost in section 2.
- Service lifecycle: start at boot, crash and restart, reboot in the middle of a first pass.
- Antivirus or EDR scanning every stored copy as it is written.
- A 24 to 48 hour soak on the real share, watching CPU, memory, repository growth and console lag.
- One pass over the real tree, timed, with the numbers from section 2 recorded next to it.
- The policy-skip path on real data: confirm that oversized or unlisted files are counted and summarised
  rather than reported per file, and that the console shows the agent healthy.

## 12. ملخص بالعربي

- الـAgent بيتشغّل على سيرفر الملفات، بيحمي فولدر واحد، وبيسترجع الملف بعد ما يتشال. مش بيمنع الحذف.
- لازم تجهّز تلات فولدرز منفصلين: المحمي، مجلد النسخ (Repository)، ومجلد الحالة (State). مجلد النسخ
  والحالة ممنوع يوصلهم حد غير SYSTEM والـAdministrators.
- البرنامج بيقرا كل ملف في كل مسحة، فحجم الشير هو اللي بيحدد الوقت. على شير بحجم تيرابايتات كبيرة،
  ده مش مناسب: نخصصه لشير المستندات اللي محتاج استرجاع ملف ملف، والباقي يتغطى بـVSS والباكاب.
- التثبيت: نزّل الـzip من الـRelease، شغّل `Install-RecoveryWorker.ps1 -PreflightOnly` الأول، وبعدين
  من غير `-PreflightOnly`.
- اختبار القبول: ملف تجربة يتمسح ويرجع. الاسترجاع التلقائي شغال افتراضياً، وتوقفه فقط في معمل مراقبة.
- الحذف المعتمد لـIT: من الكونسول، بسبب ومدة، ومتسجل باسم المستخدم في سجل التدقيق، ومش بيرجع الملف.
