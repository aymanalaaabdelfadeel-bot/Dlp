# Off-site copy of the recovery repository

The repository is the one thing on a file server that ransomware cannot recreate: the stored
copies of every file before it was touched. Keeping a second copy of it in the same building
means one incident, one fire or one stolen server takes the originals and the way back together.

This feature writes an encrypted copy of the repository to a destination you choose: another
server, a NAS, or a removable drive that leaves the building. It is part of the recovery worker,
so it runs on the file server itself and needs no console round trip.

## What gets copied

The repository stores one object per distinct file content, named after its SHA-256:
`<repositoryRoot>\objects\<sha256>.blob`. The off-site copy writes one file per object:

```
<destinationRoot>\<sha256>.fgo      AES-256-GCM: "FGO1" | 12-byte nonce | ciphertext | 16-byte tag
<destinationRoot>\manifest.json     which objects are off site, their size, and the last run
```

Each copy is verified before the run counts it: the worker decrypts what it just wrote, hashes
it, and compares that hash with the object's name. A copy that does not verify is reported as a
failure, not counted as done.

Content addressing means a file that has not changed is copied once and never again, whatever
number of versions the repository holds for it. A second run with nothing new copies nothing.

## What does not happen

- No unencrypted mode. If the key file is missing or is not 32 bytes (raw or base64), the copy is
  refused and the reason appears beside the agent status in the console.
- The destination cannot be inside the repository or the protected tree: a copy next to the thing
  it copies is not an off-site copy, and it doubles the disk the incident wipes.
- The copy never holds up capture or restore. It runs on its own interval in the worker; a slow or
  unreachable destination delays the copy, never the protection.
- The key is never written to the destination. Keep it somewhere else: a password manager, a
  sealed envelope in the IT office, or the domain's backup of a key file on a different host.

## Installing it

On the file server, with the destination reachable:

```powershell
.\Install-RecoveryWorker.ps1 -PreflightOnly -ProfilePath .\recovery-profile.json
.\Install-RecoveryWorker.ps1 -ProfilePath .\recovery-profile.json
```

with `offsite` in the profile (see `recovery-profile.example.json`), or on the command line:

```powershell
.\Install-RecoveryWorker.ps1 -ServerUrl https://fileguard.nilehope.local -EnrollToken TOKEN `
  -ProtectedRoot E:\Shares\NileHope -RepositoryRoot F:\FileGuard\repository `
  -StateRoot C:\ProgramData\NileHopeFileGuard\state `
  -OffsiteDestination \\nas01\fileguard-offsite -OffsiteIntervalMinutes 60
```

When `-OffsiteDestination` is set and the key file does not exist, the installer generates 32
random bytes at `C:\ProgramData\NileHopeFileGuard\offsite.key`, grants only SYSTEM and
Administrators access, and prints the warning that matters: copy that key off this server.

## Reading a copy back

A copy is only useful if someone can restore from it. On a machine that is not the file server,
with the key file:

```
FileGuard.Recovery.exe --config <config pointing at an empty repository>
```

then decrypt each `.fgo` object and place it under `objects\<sha256>.blob`. The manifest lists
what should be there. Because every object is named after its hash, a restored repository is
verified by the same check the agent uses on every restore.

Test this on a spare machine before you need it. A backup nobody has restored from is a guess.

## Limits worth stating

- The copy is a copy of the repository, not of the shares. A file that was never captured is not
  in it.
- Encryption protects the copy at rest and in transit to the destination. It does not stop someone
  who has both the copy and the key.
- Large objects are read into memory whole for encryption. With the default 100 MB file limit that
  is fine; if you raise `maxFileBytes` far above that, size the file server's memory for it.
