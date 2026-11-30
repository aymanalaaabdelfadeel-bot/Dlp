# Personal folders from Active Directory

A new person starts, and someone has to make their folder. Done by hand on a busy morning, that is
the step that gets skipped, and the folder that gets created with inherited permissions instead, so
the whole department can read a nurse's appraisal.

`deploy/windows/Set-PersonalFolders.ps1` does it from the directory: it reads the accounts, creates
the folder each one is owed, and applies the same scheme every time. `-VerifyOnly` reports what it
would do and changes nothing.

## The three tiers

| Tier | Folder | Who gets Modify | Why |
| --- | --- | --- | --- |
| 1 | `<ShareRoot>\Departments\<department>` | `FG-Dept-<department>` | the department works together here |
| 2 | subfolders under it | the team group, inherited | one team, one folder, no per-person ACLs |
| 3 | `<ShareRoot>\Personal\<sam>` | that person only | private by construction |

Every folder the script touches has inheritance switched off, so a grant made higher up never
reaches a personal folder by accident. `FG-FileAdmins` and `SYSTEM` keep Full control at every tier:
without them nobody can repair a broken ACL, and the recovery worker cannot read what it protects.

Group naming is a parameter (`-DepartmentGroupPattern`, default `FG-Dept-{0}`) because every site
names its groups differently. The department comes from the account's `department` attribute, which
is also what the console's after-hours and baseline reports group by.

## What it will not do

- It never deletes a folder, and never takes away access to files a person already has.
- It skips disabled accounts, accounts that do not exist, names that are not safe as folder names,
  and folders that are links or junctions.
- It does not write to Active Directory at all: no `homeDirectory`, no `homedrive`. Those are a
  separate decision, and a script that quietly changes an account is a script nobody trusts.

## Running it

```powershell
# What would change, changing nothing
.\Set-PersonalFolders.ps1 -ShareRoot D:\Shares -Ou "OU=Staff,DC=nilehope,DC=local" -VerifyOnly

# One person, for a test
.\Set-PersonalFolders.ps1 -ShareRoot D:\Shares -Users ahmed

# The whole staff OU
.\Set-PersonalFolders.ps1 -ShareRoot D:\Shares -Ou "OU=Staff,DC=nilehope,DC=local"
```

Run it on the file server, as an account that can read the OU and change NTFS permissions there. The
CSV report beside the script lists every account with `created`, `acl fixed`, `unchanged`,
`would create`, `would fix`, or `skipped` and the reason.

Schedule it weekly so a folder created in a hurry gets corrected, and run it after every intake of
new staff.

## What to verify in the lab before the hospital

1. `-VerifyOnly` against the real OU: the accounts and department folders it names should match what
   the hospital actually has.
2. Create one test account, run it for real, and confirm the folder has inheritance off and exactly
   three grants: the person, `FG-FileAdmins`, `SYSTEM`.
3. Sign in as a second test account and confirm it is refused on the first person's folder.
4. Confirm the recovery worker can still read the folder it protects, and that a delete inside it
   still restores.
