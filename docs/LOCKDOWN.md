# Panic button

A ransomware run is measured in minutes. The automatic response waits for a threshold to be
crossed, and the settings pages are the wrong thing to be reading while a share is being encrypted.
The panic button is the deliberate version: one action, one written reason, every enrolled file
server told to close its SMB sessions, and the accounts the operator names disabled in the
directory.

It lives on the Settings page and needs an administrator.

## What it does

1. Records the reason. It is required, and it goes into the audit trail with who pressed the button.
2. Queues `isolate_smb` on every enrolled file server: the server closes all SMB sessions on its
   next heartbeat.
3. Disables each account the operator names in Active Directory, over the configured directory
   connection.
4. Writes one step per machine and per account, including the ones it did not touch, with the
   reason: on the allowlist, not enrolled, remote commands off, directory refused.

## What it deliberately does not do

- It never deletes anything and never touches the repository.
- It does not reach a machine the console cannot command. The step says so instead of pretending.
- It respects the allowlists: a backup service account or a known-good machine is never cut.
- It does not disable accounts it was not given. Guessing which accounts to disable in a directory
  of hundreds is how an outage becomes an incident.

## Lifting it

Lifting ends the lockdown and re-enables only the accounts that this run disabled, and only the
ones whose step recorded a successful disable. Accounts that were already disabled before the
lockdown stay disabled: the console cannot tell why they were off, so it does not touch them.

Machines are not re-opened by lifting. Sessions reconnect on their own once the encryption process
is gone; if it is not gone, reconnecting is the thing that spreads it.

## Settings

- Cut sessions: on by default. Off leaves only the account step.
- Disable accounts: on by default. Off leaves only the machine step.
- Allowed machines and accounts, comma separated: never cut, whatever is pressed.

## Testing it

The automated tests cover the cut, the allowlists, an unenrolled machine, remote commands switched
off, the double-press refusal, and that lifting re-enables only what the run disabled. On a real
machine, run it in the isolated-machine stage of the rollout plan: press it with one test account
and one test server, confirm the sessions drop, confirm the account is disabled and then re-enabled
by lifting, and read the audit trail.
