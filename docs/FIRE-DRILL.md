# Fire-drill mode

A hospital that has never heard its own alarm cannot tell a working system from a quiet one. Fire-drill
mode runs a simulated ransomware burst so the chain is seen working, on decoy names, with nothing real
touched.

## What one drill does

1. **Setup.** Clears any synthetic events a crashed run left behind, and records the run.
2. **Detect.** Writes `file_count` delete events (500 by default) for decoy file names under
   `D:\Shares\FireDrill` on the drill machine, then calls the same burst detector the worker calls.
3. **Alert.** The detector raises a real `security_alerts` row, marked `drill=1` and prefixed `DRILL:`,
   and sends the real email with `[DRILL]` in the subject and a banner in the body.
4. **Respond.** The response chain reaches its decision and records what it *would* have done:
   `drill - would cut sessions`, `drill - would disable account`. No command is queued and the
   directory is never contacted. `response.reenable` refuses a drill row, so a drill can never put a
   real account back either.
5. **Cleanup.** Deletes the synthetic events and checks that no real alert and no device command was
   created during the run.

The run is `pass` only if every step passed. Each step's detail is kept in `drill_steps`, and the run
is written to the audit trail as `drill.run` with `PASS` or `FAILED` in the target.

## What it proves, and what it does not

Proves: detection fires at the configured threshold; the alert reaches the console and the inbox; the
response chain reaches a decision; the audit trail records all of it; and the drill itself leaves no
trace in the event stream.

Does not prove: that a real machine's agent reports events (that is the isolated-machine attack
simulation), and that a real restore returns real bytes (that is the recovery lab, where the owner's
own scenario runs: 500 files deleted in one pass and every one restored hash for hash, reported as
`recovered 500/500`).

## Settings

- **Allow fire drills** - off by default. Nothing runs while it is off; the endpoint refuses with a
  plain message rather than pretending.
- **Decoy files deleted in the drill** - 10 to 5,000, default 500.
- **Account named in the drill record** - defaults to `NILEHOPE\fire-drill`. It is a name in a record,
  never an account that exists.
- **Drill machine** - must start with `DRILL`, so no real server name can appear in a drill record.
- **Send the drill email** - on by default; the mail is marked DRILL in subject and body.

## Deliberate behaviour worth knowing

- A drill is not suppressed by the response allowlist or the nightly backup window. Those exist to keep
  a real backup quiet; a drill that gets suppressed proves nothing.
- The burst cooldown does not apply to a drill, so two drills in a row both run.
- If burst detection is switched off, the drill fails at the detect step and says so. That is the
  honest result: the chain is not armed.
- Drill alerts are excluded from every incident count in the console and in the GAHAR evidence pack. The
  IMT.11 page of the pack reports drills separately, as `passed/total`.
