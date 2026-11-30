# GAHAR evidence mapping - draft for review

Source: GAHAR Handbook for Hospital Accreditation Standards, Edition 2025 (v3, December 2024),
General Authority for Healthcare Accreditation and Regulation, Egypt -
<https://admin.gahar.gov.eg/uploads/media/gahar-handbook-for-hospital-accreditation-standards-2025--v3.pdf>

This is a draft. It says what FileGuard already produces, which surveyor question it answers, and
what it does not cover, so that nothing here claims more than the product can show.

## How to read the table

- **Standard**: the GAHAR number and its own statement, in GAHAR's words.
- **What the surveyor asks for**: the evidence-of-compliance item from the handbook.
- **What FileGuard produces**: the artefact, and where in the product it comes from.
- **Gap**: what a surveyor will still want that FileGuard cannot supply.

## Information Management and Technology

### IMT.05 - data and information confidentiality and security

| Evidence of compliance | What FileGuard produces | Where |
| --- | --- | --- |
| 3. A list of authorized individuals with access to the patient's medical record | Not a list FileGuard invents: it shows who *actually* accessed files, per account and per server, from the Windows audit events. That is the check a surveyor performs on the list ("only authorized individuals have access") | Audit trail, per-account activity, the forensic timeline |
| 4. Only authorized individuals have access to patient's medical records | Evidence of access outside working hours or outside a person's shift, access to sensitive-named files by accounts that do not normally touch them, and access from removable media. FileGuard reports; AD and NTFS enforce | After-hours access, Sensitive file names, Removable drives |
| 6. Procedures are followed if confidentiality or security of information has been breached | The alert record itself: what was detected, when, on which server, by which account, what was done automatically (session cut, account disabled), who acknowledged it, and the recovery copies of anything deleted | Security alerts, Automatic ransomware response, Recovery |

Gap: the signed confidentiality agreement and the approved policy are documents, not telemetry.

### IMT.06 - records protected from loss, destruction, tampering, unauthorized access

| Evidence of compliance | What FileGuard produces | Where |
| --- | --- | --- |
| 1-2. Records secured and protected at all times, in all places | Continuous change capture with a version kept for every deleted or overwritten file, plus the agent's own heartbeat so a silent server is visible | Recovery repository, Offline alerts, server health |
| 3. Server storage areas implement measures to ensure integrity | Detection of the shapes a wipe takes: burst deletion, shadow-copy deletion, ransomware extensions, entropy, decoy files, plus the automatic response | Ransomware signals, Decoy files, Automatic response |
| 4. When an integrity issue is identified, actions are taken | The response record: what was cut, what was disabled, what failed, and who re-enabled it | Response history |

Gap: physical protection of the server room (fire, water) is outside the product.

### IMT.07 - retention of records, data and information

| Evidence of compliance | What FileGuard produces | Where |
| --- | --- | --- |
| 4. Data are archived as per policy | Recovery versions retained per policy, with storage size and trend visible | Recovery, share usage |
| 5. Destruction and removal done as per law, regulation and policy | Every deletion is either the agent's own capture (recoverable) or an approved purge: a named approver, a reason, an expiry and an audit entry. Nothing is destroyed silently | Console-approved delete, audit trail |

Gap: the retention *policy* document and the legal retention periods are the hospital's to write;
FileGuard can be configured to match them.

### IMT.08 - patient's medical record managed effectively

| Evidence of compliance | What FileGuard produces | Where |
| --- | --- | --- |
| Movement logbook: who opened, renamed, moved or deleted a record, and when | The event trail per file and per account, with machine, time, action and account - searchable by file name or user name | Audit trail, on-demand forensic timeline |

Gap: FileGuard records file events, not the clinical content of the record.

### IMT.11 - downtime of data systems is tested and evaluated

| Evidence of compliance | What FileGuard produces | Where |
| --- | --- | --- |
| Response to planned and unplanned downtime is tested and evaluated | Evidence that the monitoring itself survives downtime: every server's heartbeat history, the offline alert and its recovery note, and the date of each | Server health, Offline alerts |

Gap: this standard is about the hospital's clinical systems, not the file servers; FileGuard supports
the evidence, it does not replace a downtime drill. The fire-drill mode (planned) produces the drill
record itself.

### IMT.12 - data backup process defined

| Evidence of compliance | What FileGuard produces | Where |
| --- | --- | --- |
| 2. Backups performed on a scheduled basis | The backup account is visible in the event stream, and the nightly window is a configured exclusion so the response never cuts it | Response settings, share usage |
| 3. Restore is tested | Restores performed from the recovery repository, with who restored what and when | Recovery history |
| 5. Backup log reviewed to identify exceptions or failures | The weekly report's per-server summary and the alert list: a backup that stopped running shows up as silence or as a missing account | Weekly report |

Gap: FileGuard is not the backup system; it proves the file-level recovery path and the review habit.

## Quality and Performance Improvement

| Standard | What FileGuard produces | Where |
| --- | --- | --- |
| QPI.08 - data aggregation, analysis and validation | The weekly report: files protected, versions kept, restores, deletions, blocked events, per-server activity, and the alerts of the week, in one page plus a CSV | Weekly email report |
| QPI.10 - incident reporting system | Every security alert is an incident record: timestamp, server, account, what was seen, what was done, who acknowledged it, and its own audit entry | Security alerts, audit trail |
| QPI.11 - sentinel events defined, reported and investigated | A confirmed ransomware burst is the sentinel event FileGuard can name, with the response and the recovery copies attached to it | Burst alerts, Response history, Recovery |

## What this draft still needs from the hospital

1. The retention periods the hospital actually committed to, per record type (IMT.07), so the
   recovery repository and purge approvals can be set to match rather than to a default.
2. The list of accounts authorized to reach patient records (IMT.05 item 3). FileGuard can show who
   *did* access; the list of who *may* is the hospital's, and comparing the two is the surveyor's
   check. A future "authorized list vs actual access" report would close that loop.
3. Whether the hospital's own policy numbers (document control, IMT.03) should appear in the pack, so
   each evidence page cites the policy it belongs to.
