# NileHope FileGuard

File monitoring, version history, and **restore-after-delete recovery** for a controlled lab. React console, Python management/agent APIs, MySQL, Windows and Linux monitor agents, and a C#/.NET recovery worker.

The recovery worker preserves stable content in a separate repository, verifies SHA-256, and restores a deleted file when its local policy allows it. It never silently overwrites a same-name destination. This is post-delete recovery, not pre-delete blocking.

An administrator can also approve a single file for deletion **without** recovery from the console (`ENABLE_APPROVED_DELETE=1`). The grant is audited with the approver's name, expires on its own, and is pulled by the named agent on its next heartbeat: the agent drops that file's stored copies and stops protecting it, so the file is then deleted normally and is never restored. The console never deletes a file itself.

**Windows PC:** follow [local installation steps](docs/LOCAL-PC.md), then run `Start-Console-Only.bat`.

![Recovery workspace showing disposable lab validation](docs/screenshots/recovery.png)

## Start the console locally

Requires Docker Engine with Linux containers and Compose v2. Windows PCs can use Docker Desktop/WSL 2.

```bash
python scripts/configure_stack.py
docker compose up -d --build --wait --wait-timeout 240
```

Open `http://localhost:8080` **on the machine running Docker**. The generated, ignored `.env` contains the console login and database credentials. On Windows, `Start-Local.bat` performs configuration and startup without host Python or Node; use `-SkipWindowsAgent` when starting only the console.

For clearly labeled synthetic monitoring data:

```bash
docker compose --profile demo up -d --wait
```

No hospital server, share, or directory integration is registered by default. Endpoint commands and directory writes are disabled. The console listens on loopback; HTTPS configuration is separate.

## Run the recovery lab

Requires the supported .NET 10 SDK. This script builds the C# agent, creates three disposable directories under `.local/recovery-lab/`, and starts the recovery worker in the foreground. It reads this installation's enrollment token from `.env`; tokens are not included in source.

```bash
python scripts/start_recovery_lab.py
```

Then, in another terminal:

```bash
python scripts/check_recovery_lab.py
```

The validation creates, edits, and deletes a disposable sample, verifies restored content and SHA-256, and writes `.local/recovery-lab/validation.json`. Open **Recovery & versions** to see actual agent reports. Ctrl+C stops the foreground agent. Linux validates the recovery logic; Windows Service installation and NTFS behavior require a Windows lab.

## Project layout

```text
apps/console/              React dashboard
services/management/app/   Flask console API, agent API, audit, worker
agents/windows-monitor/   PowerShell device/SMB metadata monitoring
agents/windows-recovery/  .NET Windows-Service-capable recovery worker
agents/linux/             System health and selected-folder monitoring
deploy/containers/        Frontend/proxy images and configuration
deploy/local/             Windows PC and optional LAN setup
deploy/windows/           Native deployment tools and sample profiles
scripts/                  Configuration, lab startup and browser checks
tests/                    Python APIs and C# recovery scenarios
docs/                     Product plan, decisions, test evidence, roadmap
```

The Python console, ingestion API, and background worker run as separate containers with separate roles. They share a Python package and database. The recovery agent runs on the protected host, outside the web containers.

## MySQL Workbench

On the Docker host, connect to `127.0.0.1:13306`, schema `nilehope_fileguard`, using the generated `.env` credentials. **System & database** shows connections, table counts, and a schema download. A PC cannot reach the cloud workspace's loopback address directly. See [Workbench guidance](docs/WORKBENCH.md).

## Validation

```bash
python -m pip install -r requirements.txt pytest ruff
python -m pytest -q
ruff check services tests deploy/windows
npm ci --prefix apps/console
npm run build --prefix apps/console
dotnet run --project tests/recovery-engine/FileGuard.Recovery.Tests.csproj -c Release
```

See [validation evidence](docs/VALIDATION.md), [accepted architecture](docs/ARCHITECTURE.md), and [remaining work](docs/ROADMAP.md).

## Console settings and accounts

The Console has a Settings page for the worker file-type policy (everything is protected except video by
default; saving reaches connected workers on their next heartbeat, no restart) and for changing your own
password. Accounts created in the console start with a generated password that must be replaced at first
sign-in; the `create-admin` CLI remains the bootstrap and reset path.

## Scope and limits

- The lab preserves content and basic modification timestamps. NTFS ACLs, alternate streams, ownership, and clinical application consistency require separate work.
- Periodic complete scans reconcile watcher notifications. Recovery requires a previously captured stable copy. High event volume and downtime need Windows stress testing.
- Rename/move currently appear as a new path and a missing old path; auto-restore can recreate the old name. Directory recovery requires review.
- Links/reparse points are excluded. Path checks do not provide race-proof defense against a malicious local administrator.
- A local repository is suitable for this isolated lab, not ransomware resilience. Production needs hardened external storage and recovery drills.
- Retention is opt-in (`maxVersionsPerFile`, default 0 keeps every version); remote restore commands are still not implemented. Watch lab capacity.
- Console accounts have viewer, approver and admin roles. Responsible-user attribution, signed installers, USN Journal tracking, and production deployment are later phases.

## Directory sign-in (AD over LDAPS, StartTLS or plain LDAP)

The console can authenticate people against Active Directory. Configure it under Settings: server,
transport and port, base DN, bind DN, an optional CA certificate file, and a group-to-role map
(`admin`, `approver`, `viewer`). The transport is switchable at any time and each carries its own port:

- **LDAPS (636)** - the default. TLS from the first byte, certificate verified against the system store
  or the CA file.
- **StartTLS (389)** - a clear connection upgraded before anything is sent, so the bind never crosses
  the network unencrypted.
- **Plain LDAP (389)** - available for an appliance that speaks nothing else, and never the default.
  The bind password crosses the network in clear, so saving it needs an administrator to tick an
  acknowledged-risk box on the page, and the choice is written to the audit trail as
  `plain LDAP acknowledged: bind password unencrypted`.

How a sign-in works: the console binds with the read-only service account over TLS, finds the user by
`sAMAccountName`, binds again as that user to verify the password, then reads `memberOf` and takes the
highest role any mapped group grants. The account is mirrored in `admins` with `source='ad'` and a
random local hash, so it can never be used for a local password sign-in. A local account of the same
name always wins: AD cannot take over the break-glass account. An AD user whose groups map to nothing
is refused and the refusal is audited. Passwords for directory accounts are policed by AD, not by the
console's own length rule.

The service account password is read from `FC_LDAP_PASSWORD` in the console's environment and is never
stored or logged; the bind DN is not a secret, the password is. Sign-ins are audited as `login` with
outcome `success_ad`, `failed`, `ad_denied:<reason>` or `ad_error:<reason>`.

## Offline alerts

The console can email a list of people when a machine stops sending heartbeats. Settings live on the
Settings page: SMTP server, port, security (STARTTLS, SSL/TLS, or none for an internal relay), sender,
recipients, the silence threshold (30 seconds by default) and the repeat cooldown (60 minutes). The SMTP
password is never stored in the database: set `FC_SMTP_PASSWORD` in the console's environment, and the
page tells you whether it is set.

The management worker (`python -m app.worker`) checks every 30 seconds. One message per machine per
cooldown, plus a single "back online" note when it reports again. Every send, failure and recovery is
written to the audit trail as `alert.sent`, `alert.failed` or `alert.recovered`. The same threshold
decides when the console shows a machine offline, so the page and the mail never disagree. The Windows
monitor agent heartbeats every 10 seconds so a 30-second threshold does not flap; the recovery worker
heartbeats every 5 seconds.

## Sensitive file names

FileGuard does not read file contents, and this does not change that: it reads names. Settings ->
**Sensitive file names** holds a list of fragments (`patient`, `salary`, `payroll`, `passport`,
`national-id`, `diagnosis`, `discharge`, `lab-result`, `confidential`, ...) and matches them against
the file name only - never the folder, so a neutral file inside a folder called Patients is not a
hit. A line that starts with `re:` is a regular expression, for hospitals that number their records.

One account touching `min_files` (10 by default) sensitive names on one server inside the window
(10 minutes) is reported, once per account per cooldown, with the patterns and counts that made up
the total. It travels the same channels as a burst and is recorded as `sensitive.detected`.

The point is the volume, not one file: a ward round and a copy of the patient list look identical
file by file, and different by account and folder. Names are also the honest limit - a sensitive
document called `report-11-2026.pdf` is invisible to this, which is why the list is editable.

## Removable drives

A stick plugged into a file server is either a maintenance job or the files leaving the hospital.
Settings -> **Removable drives** covers both halves:

- **Connection**: the agent enumerates removable volumes (`Win32_LogicalDisk`, drive type 2) every
  thirty seconds and reports a volume the console has not seen on that machine. A new serial in the
  same drive letter is a new drive, so swapping sticks is not hidden behind `E:`.
- **Copy**: file events whose path lands on a volume the agent reported as removable are counted per
  account, and a copy of `min_files` (5 by default) inside the window (10 minutes) is reported.

Both are alerts, never blocks, and both travel the same channels as a burst: console, email, and
WhatsApp when that is switched on. Expected drives (label, serial or letter) and expected accounts
(`svc-veeam`) are allowlists, and a per-drive cooldown keeps one copy from producing four messages.

The honest limit: connection alerts need nothing beyond the agent, but copy counting needs the drive
inside the agent's watched paths. A stick nobody added to the monitored folders is reported when it
appears and its contents are not counted - the message says which half fired.

## After-hours access

A burst is loud; an account reading two hundred patient files at 3 AM is quiet. Settings ->
**After-hours access** watches the event stream the agents already send and reports an account
working while the hospital is closed.

The working day (08:00-19:00 by default), the weekend days (Friday and Saturday, as in Egypt) and
the time zone (`Africa/Cairo`) are settings, read in the hospital's clock rather than the server's.
A working day that crosses midnight is handled: 22:00-06:00 means exactly that. All weekend access
counts, not only the hours outside the working day, because a closed hospital has no shift.

Night staff do not work the hospital's hours. **Per-person shifts** give an account its own start
and end (19:00-07:00 for a nurse, say) and, if it differs, its own weekend days: that account is then
judged against its own shift, and work outside it still alerts. The allowlist stays for the cases
that should never alert at all (`svc-veeam`).

Three things keep it from becoming noise: a minimum file count (5 by default), a per-account
cooldown (120 minutes), and two allowlists - accounts that are expected at night (`svc-veeam`) and
machines where night work is normal (a backup host). The alert names the account, the server, the
file count, the time range and the folder, and travels the same channels as a burst: console, email,
and WhatsApp when that is switched on. It is recorded as `afterhours.detected` and appears in the
console's open-alert banner until it is acknowledged.

It is an alert, not a block: night shifts, month-end close and maintenance all look like this, which
is why the message says what was seen and leaves the decision alone.

## WhatsApp alerts

The burst alert and the standalone signals can also reach a phone. Settings -> **WhatsApp alerts**
holds the switch, the numbers and the choice of provider; both providers ship off, and email keeps
working whatever this does.

- **Cloud API (Meta, official)** - a phone number id, an approved utility template with three body
  parameters, and `FC_WHATSAPP_TOKEN` in the console's environment. Meta charges per conversation.
- **Self-hosted gateway (unofficial)** - one JSON POST of `{to, message}` per number to an address on
  the hospital network, optionally with `FC_WHATSAPP_GATEWAY_TOKEN`. No fee and no template approval,
  but WhatsApp can ban the number without warning.

The alert is recorded in the console first; the email leg and the WhatsApp leg report their own
outcome, so a refused message never loses an alert (`console and email; WhatsApp failed: HTTP 401`).
Every attempt is in `whatsapp_log` and the audit trail, and **Send a test message** proves the setup
before an incident does. The full template text, the gateway contract and the ban risk are in
[docs/WHATSAPP-ALERTS.md](docs/WHATSAPP-ALERTS.md).

## Ransomware-pattern burst detection

FileGuard does not read file contents, so it cannot recognise an encrypted byte pattern. It does not
need to: an encryption run has a shape, and the shape is already in the event stream. One machine
touching hundreds of files inside a minute, rewriting each and removing the original, is that shape.

The Settings page holds the threshold (300 distinct files by default), the window (60 seconds) and the
repeat cooldown (30 minutes). The management worker runs the scan every 30 seconds: two grouped
queries over the window, on the console's own database, never on the agent's hot path. When a machine
crosses the threshold the console records a high-priority alert, emails the same recipients as the
offline alerts (one message per machine per cooldown), and writes `burst.detected` to the audit trail.
If SMTP is not configured the alert is still recorded and marked `console only`, so detection never
depends on a mailbox.

Refused events (`result='blocked'`) never count: nothing was destroyed. The alert names the machine,
the busiest account, the file count and the latest folder, and says plainly that a burst can also be a
migration or a backup job, so the first step is to check the account, not to act on the alert. Alerts
are acknowledged in the console by an approver or administrator (`burst.acknowledge`); acknowledged
alerts leave the open list and stay in the audit trail.

## Ransomware signals without a count threshold

A burst needs hundreds of files before it is believed. Some things are damning on their own, and the
Settings page has a block for each:

| Signal | Where it is detected | What it does |
| --- | --- | --- |
| Shadow copy deleted or resized | On the file server: the command line of a running `vssadmin`/`wmic` delete (with the account that ran it), and the shadow copy count dropping between checks | Alerts immediately; enters the full response chain when the account is known, otherwise alerts only |
| File renamed to a known ransomware extension | On the console, from the paths the agent already reports | Alerts immediately, one file |
| Content turned random (entropy) | On the file server, in the recovery worker: the first 4 KB of every captured version, measured as it is written | Adds confidence to a burst, never alerts alone |
| A listed process name doing the writes | On the console, from the process the agent already reports | Adds confidence to a burst, never alerts alone |

The two lists (extensions, process names) and the entropy threshold are editable. A high-confidence
signal goes out the same way a burst does: console, email, audit trail (`signal.detected`), and the
full response chain when the account is known - the same session cut and directory disable, under the
same allowlists, the same backup window and the same off switches. The agent takes the account from
the process that ran the command (`Win32_Process` + `GetOwner`, which reports `DOMAIN\user` on Server
2012 and later), so attribution is available whenever the deletion went through a process the agent
can see. A deletion through a renamed binary or the API leaves no account on that route, and the
shadow copy count still catches it, but the signal then alerts without acting on anyone - and says so
in the alert text. The same file is not emailed twice within the hour.

Entropy is free to collect: the recovery worker already reads every byte it preserves, so the sample
is measured in the same pass and travels with the capture event. The console applies its own threshold
and switch, so changing either takes effect without touching the agent.

Two limits, stated rather than hidden: entropy is measured on a sample, so it catches bulk encryption
and not a careful attacker working slowly; and a process name can be copied by any attacker, which is
exactly why that signal never alerts on its own. Command-line matching is used for shadow copies
instead of reading event text, so a non-English Windows does not lose the signal.

## Automatic ransomware response

A confirmed burst is a machine destroying files, so waiting for someone to read an email costs the
hospital files. The response runs by itself in two independent steps:

1. the file server closes the offending account's SMB sessions (`cut_smb_user`, run by the worker),
2. the console disables the account in Active Directory over the same LDAPS connection sign-in uses.

Either step can fail alone - remote commands turned off on the console, a file server enrolled with the
wrong role, a domain controller that cannot be reached, a service account without rights on the OU -
and the email names exactly which step worked and which did not. Remote commands are on from install
for this reason; `-MonitoringOnly` turns them off for a console that only watches. Reporting "handled" when half of it ran would be worse than not responding.

**Nothing is cut** for an allowlisted account, an allowlisted machine, or inside the nightly backup
window (20:00-06:00 server time by default, wraps past midnight). That is what keeps Veeam and the
other known-good jobs from being stopped mid-run; the suppression is audited as `burst.suppressed`
with the reason, so silence is explainable later. The allowlist, the two toggles and the window are
all on the Settings page, and the panel warns that a false positive stops a working account.

The email goes to the alert recipients with the account, the machine, the file count, the reasons, the
latest file it touched, and a link to the console. A person re-enables a wrongly cut account with one
button (`response.reenable`, audited, idempotent). The service account used for directory changes needs
the right to write `userAccountControl` on accounts in the target OU - delegated account restrictions,
not Domain Admin. Every step is recorded: `response.cut`, `response.skipped`, `response.reenable`,
`response.settings.save`, and a `security_responses` row per event carrying both step outcomes.

## Share usage scan

The console can show who keeps what on the shares: files and bytes per NTFS owner, and one row per
file server for its newest scan. The file server does the counting; the console never walks a share
and never copies a file list.

- **What it reads:** names, sizes and owners. Not contents, not hashes.
- **Where it runs:** on the file-server agent, in its own process, started when a scan is due. The
  watcher and the heartbeat keep running while a 25 TB share is counted.
- **When:** a cadence and a not-before hour on the Settings page (daily from 02:00 server time by
  default), plus a skip list of folder names that are passed over at any depth
  (`$RECYCLE.BIN`, `System Volume Information`, `~snapshots`, `.snapshot` by default).
- **Scope:** the shares registered for monitoring. There is no second list to keep in step; add or
  remove a share on the Shares page and the scan follows it.
- **What it reports:** one summary per share with per-owner totals, plus how many folders it could
  not read. A scan that hits its time limit says so and its totals cover what it walked.
- **Where it lands:** `usage.scan` in the audit trail, one row per share; the page and the weekly
  report read the newest scan per server. Owners show as the server reported them, including a SID
  when an account no longer resolves.

Cadence survives an agent restart: the heartbeat hands the agent the schedule and the time of its
last stored scan, so a worker that was offline during its window catches up instead of skipping the
day. An account with no files never appears; an empty page means no scan has run yet, and it says so
rather than showing zeros.

## Weekly email report

One plain-text email a week to the same recipients as the offline alerts. The Settings page sets the
day and hour (Monday 08:00 server time by default) and can send one immediately with **Send it now**.

It reports the last seven days: files protected (new recovery copies) and the storage those copies
use, restores completed and verified, approved deletes, problems (failed or conflicting restores,
suppressed loops, scan failures), file changes observed by the agents, machines enrolled and online,
the offline notices that were sent, and any burst alert. The same page shows a preview of those
numbers, so nobody has to wait a week to see what the email will claim.

It is honest about its limits: access checks describe permissions evaluated, not confirmed deletions,
and recovery copies stay with the agent while the console holds only metadata. The schedule is checked
by the management worker every 30 seconds; a slot missed because the worker was down sends on the next
pass, and a mail failure is recorded as `report.failed` and retried rather than counted as sent.
`report.sent` and `report.settings.save` are in the audit trail.

## Audit export

The Audit page exports the trail as CSV for a spreadsheet or PDF for a folder, with a date range, an
actor filter and an action filter. Approver and administrator can export; a viewer can read the trail
and cannot take a copy, and the refusal is written as `console.denied`.

The PDF is built with the standard library, since the console container carries no PDF toolkit: A4
landscape, the range on the first page, a page number on each. The CSV guards against a metadata field
being read as a formula. Every export is itself an entry in the trail (`audit.export`) carrying the row
count and the filters used, so a copy of the record cannot leave quietly. Row caps are 5,000 by
default and 50,000 at most.

## Behavioural baseline per account

The burst threshold asks how many files is too many for anyone. **Behavioural baseline per account**
asks the sharper question: how many is too many for *this* account. A radiologist at 900 files is a
Tuesday; the receptionist at 900 files is not.

Each account's own daily volume is learned from finished days only, over a window of 3-90 days
(14 by default). A day alerts when it reaches both the file floor (200 by default) and the sensitivity
times the account's median day (8x by default). The comparison is a median, so one already-unusual day
does not raise the bar for the next, and an account with fewer than three learned days stays quiet
rather than alerting on a history too short to mean anything. One alert per account per day.

It sits beside the fixed threshold, never instead of it: a burst on a machine still raises the burst
alert, and the baseline alert says which account and how far above its own normal it went. The console
shows today against each account's usual day, sorted by how far out it is, so an unusual day is visible
before it becomes an alert. Settings: on/off, learning window, sensitivity, file floor. Alerts are
`kind=baseline_deviation`, written to the audit trail as `baseline.detected`, and the settings save as
`baseline.settings.save`.

## Fire-drill mode

A simulated ransomware burst against decoy file names, so the alarm chain is seen working instead of
assumed. **Fire-drill mode** on the Settings page is off by default; switched on, **Run a drill now**
deletes 500 decoy names on a drill machine (10-5,000, settable), runs the real burst detector, sends the
real email marked `[DRILL]`, and lets the response chain reach its decision while recording only what it
*would* have done. No session is cut, no account is disabled, no command is queued, and the synthetic
events are removed before the run returns.

Each drill reports its five steps (setup, detect, alert, respond, cleanup) with pass or fail and a line
saying what happened; the run is `pass` only if all five passed. Runs are audited as `drill.run`, drill
alerts carry `drill=1` and are excluded from every incident count, and the GAHAR pack's IMT.11 page
reports drills as `passed/total`.

What it proves and what it does not is in [docs/FIRE-DRILL.md](docs/FIRE-DRILL.md). The owner's own
recovery scenario runs in the recovery lab: 500 files deleted in one pass, every one restored hash for
hash, printed as `recovered 500/500` by `tests/recovery-engine`.

## GAHAR evidence pack

The accreditation survey asks for evidence, not assurance. **GAHAR evidence pack** on the Settings
page produces one PDF per period, laid out standard by standard in the order of the GAHAR handbook
(2025 v3): IMT.05, IMT.06, IMT.07, IMT.08, IMT.11, IMT.12, QPI.08, QPI.10, QPI.11.

Each page names the standard, quotes what it asks for, prints the numbers FileGuard recorded in the
period, the table behind them, and the line saying where those numbers come from. Nine section pages
plus a cover and a closing page that lists the sources, what the pack does not show (policies and
signatures, the hospital's authorised-access list, clinical systems, and the compliance judgement
itself) and a box for the quality manager to sign.

The hospital name and the period (1-366 days, 30 by default) are settings. A policy reference per
standard is optional, written as `IMT.05=QM-07` lines; where one is entered the page cites it, and
where it is not the page says so rather than inventing a number. The page above the button previews
what the next pack will print for each standard, so nothing has to be downloaded to be checked.

It counts what already exists: file events and accounts seen, after-hours, sensitive-name and
removable-media alerts, recovery versions and restores, approved deletions with their approver and
reason, decoy files, server heartbeats, alert acknowledgements and automatic responses. It does not
claim a standard is met. Generating the pack is written to the audit trail as `gahar.pack.export`
with the period and the size, and saving the settings as `gahar.settings.save`.

The mapping behind it, including the gaps a surveyor will still ask about, is in
[docs/GAHAR-MAPPING.md](docs/GAHAR-MAPPING.md).

## What a user without rights cannot do, and what none of this stops

Proven by tests (`tests/test_bypass.py`, and the instance-lock and link scenarios in
`tests/recovery-engine`):

- A viewer can read and cannot change anything: every mutating console endpoint and every mutating
  server-rendered page refuses the request, and each refusal is written to the audit trail as
  `console.denied` with the account, the request and the role it needed.
- An agent API key reaches only the agent endpoints. It cannot read console data, change worker
  settings, or act for another machine: the device identity comes from the key, not the request body.
- A device whose key is removed is refused on its next request, so a decommissioned machine cannot keep reporting.
- A second worker instance on the same state folder refuses to start, and links inside the protected
  folder are never traversed, so storage cannot be reached or redirected through one.
- A manifest edited to point outside the protected folder stops the agent instead of being trusted.
- A stopped or killed worker stops heartbeating, and the console marks the machine offline after 90
  seconds without a heartbeat. Nothing polls the machine, so this is the same signal a dead network
  path produces.

What an honest README has to say out loud:

- **A local administrator on the file server can stop the service, delete the state folder, or
  replace the binary.** No user-space agent survives that. What survives is the audit trail: the gap
  shows up as silence, and the machine goes offline in the console.
- **FileGuard is post-delete recovery, not prevention.** Anyone who can delete a file on the share can
  still delete it; the protection is that a captured copy exists and can be restored. Renaming needs
  Delete permission in NTFS, so "edit and rename but never delete" cannot be enforced through NTFS alone.
- **A console admin can approve a delete**, and an approver can change the policy. Both are audited,
  and both are limited by role, but neither is a second person check: an admin account is enough.
- **The local audit file and manifest are protected by folder ACLs, not by cryptography.** The
  server-side audit trail is hash-chained and verified; the agent's local files are not sealed, so a
  local administrator can edit or delete them.
- **The console trusts the machine's report.** Nothing signs agent traffic beyond the API key, so
  whoever holds that key can report as that machine.


The [original product plan](docs/PROJECT-PLAN.md) is proposal material. The accepted implementation retains React/Python/MySQL and adds the C# recovery agent. Its suggested stack and later phases are not claims of implemented behavior.

- **Panic button**: one administrator action that cuts every enrolled file server's sessions and disables the named accounts, with the allowlists respected and every step recorded. See [docs/LOCKDOWN.md](docs/LOCKDOWN.md).
- **Off-site copy**: an encrypted copy of the recovery repository to another server or a drive kept off the file server, verified object by object. See [docs/OFFSITE-COPY.md](docs/OFFSITE-COPY.md).