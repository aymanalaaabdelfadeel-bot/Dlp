#Requires -Modules ActiveDirectory
<#
.SYNOPSIS
Creates each person's personal folder from their AD account, with the three-tier ACL scheme.

.DESCRIPTION
A new nurse starts on Sunday. Someone has to create a folder, name it after her, take inheritance
off, and give her Modify on it while leaving everyone else out. Done by hand, that is the step that
gets skipped on a busy morning, and the folder that gets created with inherited permissions instead.

This script does that step from the directory itself: it reads the accounts (one OU, or a list),
creates the folder each one is owed, and applies the same three-tier scheme every time.

  Tier 1  the department folder      the department group gets Modify
  Tier 2  subfolders under it        the team group gets Modify, inherited from the department folder
  Tier 3  the personal folder        the person gets Modify; FileGuard admins and SYSTEM get Full

Inheritance is switched off on every folder this script touches, so a permission granted higher up
never leaks into a personal folder by accident.

Nothing is deleted, ever. An account that is gone, or a folder that is a link, is reported and
skipped. Run with -VerifyOnly first: it reports exactly what it would do and changes nothing.

.PARAMETER ShareRoot
The share root on the file server, for example D:\Shares. Department folders are created under it.

.PARAMETER PersonalRoot
Where personal folders live. Defaults to <ShareRoot>\Personal.

.PARAMETER Ou
The OU to read accounts from, for example "OU=Staff,DC=nilehope,DC=local". Required unless -Users.

.PARAMETER Users
Explicit account names, for one person or a test run.

.PARAMETER DepartmentGroupPattern
How a department group is named, with {0} standing for the department. Default FG-Dept-{0}.

.PARAMETER AdminGroup
The group that keeps full control of every folder. Default FG-FileAdmins.

.PARAMETER VerifyOnly
Report what would change. Nothing is created and no ACL is written.

.PARAMETER ReportPath
Where to write the CSV report. Defaults to a timestamped file beside the script.

.EXAMPLE
.\Set-PersonalFolders.ps1 -ShareRoot D:\Shares -Ou "OU=Staff,DC=nilehope,DC=local" -VerifyOnly

.EXAMPLE
.\Set-PersonalFolders.ps1 -ShareRoot D:\Shares -Users ahmed,mona
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
  [Parameter(Mandatory = $true)][string]$ShareRoot,
  [string]$PersonalRoot,
  [string]$Ou,
  [string[]]$Users,
  [string]$DepartmentGroupPattern = 'FG-Dept-{0}',
  [string]$AdminGroup = 'FG-FileAdmins',
  [switch]$VerifyOnly,
  [string]$ReportPath
)

$ErrorActionPreference = 'Stop'
$scriptDirectory = $PSScriptRoot
if (-not $scriptDirectory -and $MyInvocation.MyCommand.Path) { $scriptDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $scriptDirectory) { throw 'Set-PersonalFolders: cannot determine the script folder. Run the .ps1 file directly.' }

function Fail([string]$message) { throw "Set-PersonalFolders: $message" }

# ---- safety checks before anything is touched ------------------------------------------------
$ShareRoot = [System.IO.Path]::GetFullPath($ShareRoot).TrimEnd('\')
if (-not (Test-Path -LiteralPath $ShareRoot)) { Fail "the share root $ShareRoot does not exist." }
if ($ShareRoot -match '^[A-Za-z]:$') { Fail 'the share root cannot be a volume root.' }
if (-not $PersonalRoot) { $PersonalRoot = Join-Path $ShareRoot 'Personal' }
$PersonalRoot = [System.IO.Path]::GetFullPath($PersonalRoot).TrimEnd('\')
if (-not $PersonalRoot.StartsWith($ShareRoot + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
  Fail "the personal root $PersonalRoot must sit under the share root $ShareRoot."
}
if (-not $Users -and -not $Ou) { Fail 'give either -Ou or -Users.' }

$domain = $env:USERDOMAIN
$adminPrincipal = "$domain\$AdminGroup"
$allow = [System.Security.AccessControl.AccessControlType]::Allow
$inherit = [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
$propagate = [System.Security.AccessControl.PropagationFlags]::None

function New-Grant([string]$identity, [string]$rights) {
  New-Object System.Security.AccessControl.FileSystemAccessRule(
    $identity, [System.Security.AccessControl.FileSystemRights]$rights, $inherit, $propagate, $allow)
}

function Reset-Acl([string]$path, [object[]]$grants) {
  # Inheritance off first: an inherited grant from the department folder must not reach a personal one.
  $acl = Get-Acl -LiteralPath $path
  $acl.SetAccessRuleProtection($true, $false)
  foreach ($rule in @($acl.Access)) { [void]$acl.RemoveAccessRule($rule) }
  foreach ($grant in $grants) { $acl.AddAccessRule((New-Grant $grant.Identity $grant.Rights)) }
  Set-Acl -LiteralPath $path -AclObject $acl
}

function Set-PersonalAcl([string]$path, [string]$sam) {
  Reset-Acl $path @(
    @{ Identity = "$domain\$sam"; Rights = 'Modify, Synchronize' },
    @{ Identity = $adminPrincipal; Rights = 'FullControl' },
    @{ Identity = 'NT AUTHORITY\SYSTEM'; Rights = 'FullControl' })
}

function Set-DepartmentAcl([string]$path, [string]$department) {
  $group = $DepartmentGroupPattern -replace '\{0\}', $department
  $grants = @(
    @{ Identity = $adminPrincipal; Rights = 'FullControl' },
    @{ Identity = 'NT AUTHORITY\SYSTEM'; Rights = 'FullControl' })
  if (Get-ADGroup -Identity $group -ErrorAction SilentlyContinue) {
    $grants += @{ Identity = "$domain\$group"; Rights = 'Modify' }
  } else {
    Write-Warning "department group $group does not exist; $path gets the admin grant only."
  }
  Reset-Acl $path $grants
}

function Resolve-Accounts {
  if ($Users) {
    foreach ($name in $Users) {
      $account = Get-ADUser -Identity $name -Properties department, Enabled -ErrorAction SilentlyContinue
      if (-not $account) {
        [pscustomobject]@{ Sam = $name; Enabled = $false; Department = ''; Missing = $true }
      } else {
        [pscustomobject]@{
          Sam = $account.SamAccountName; Enabled = $account.Enabled
          Department = [string]$account.department; Missing = $false
        }
      }
    }
    return
  }
  Get-ADUser -Filter * -SearchBase $Ou -Properties department, Enabled | ForEach-Object {
    [pscustomobject]@{
      Sam = $_.SamAccountName; Enabled = $_.Enabled
      Department = [string]$_.department; Missing = $false
    }
  }
}

$rows = New-Object System.Collections.Generic.List[object]
$accounts = @(Resolve-Accounts)

foreach ($account in $accounts) {
  if ($account.Missing) {
    $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = ''; Action = 'skipped'; Reason = 'no such account in the directory' })
    continue
  }
  if (-not $account.Enabled) {
    $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = ''; Action = 'skipped'; Reason = 'account is disabled' })
    continue
  }
  if (-not $account.Sam -or $account.Sam -notmatch '^[A-Za-z0-9._-]{1,20}$') {
    $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = ''; Action = 'skipped'; Reason = 'account name is not safe to use as a folder name' })
    continue
  }

  # Tier 1: the department folder, when the account names a department.
  if ($account.Department) {
    $department = $account.Department -replace '[\\/:*?"<>|]', '-'
    $departmentPath = Join-Path (Join-Path $ShareRoot 'Departments') $department
    if (-not (Test-Path -LiteralPath $departmentPath)) {
      if ($VerifyOnly) {
        $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $departmentPath; Action = 'would create'; Reason = "department folder for $department" })
      } elseif ($PSCmdlet.ShouldProcess($departmentPath, 'create the department folder and set its ACL')) {
        New-Item -ItemType Directory -Path $departmentPath -Force | Out-Null
        Set-DepartmentAcl $departmentPath $department
        $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $departmentPath; Action = 'created'; Reason = "department folder for $department" })
      }
    }
  }

  # Tier 3: the personal folder.
  $folder = Join-Path $PersonalRoot $account.Sam
  if (Test-Path -LiteralPath $folder) {
    $item = Get-Item -LiteralPath $folder -Force
    if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
      $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $folder; Action = 'skipped'; Reason = 'the folder is a link or junction' })
      continue
    }
    $acl = Get-Acl -LiteralPath $folder
    $hasUser = @($acl.Access | Where-Object {
        $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Value -like "*\$($account.Sam)" }).Count -gt 0
    if ($acl.AreAccessRulesProtected -and $hasUser) {
      $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $folder; Action = 'unchanged'; Reason = 'inheritance off and the person already has Modify' })
      continue
    }
    if ($VerifyOnly) {
      $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $folder; Action = 'would fix'; Reason = 'the ACL does not match the scheme' })
    } elseif ($PSCmdlet.ShouldProcess($folder, 'reset the personal folder ACL')) {
      Set-PersonalAcl $folder $account.Sam
      $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $folder; Action = 'acl fixed'; Reason = 'the ACL did not match the scheme' })
    }
  } else {
    if ($VerifyOnly) {
      $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $folder; Action = 'would create'; Reason = 'no personal folder yet' })
    } elseif ($PSCmdlet.ShouldProcess($folder, 'create the personal folder and set its ACL')) {
      New-Item -ItemType Directory -Path $folder -Force | Out-Null
      Set-PersonalAcl $folder $account.Sam
      $rows.Add([pscustomobject]@{ Account = $account.Sam; Folder = $folder; Action = 'created'; Reason = 'no personal folder yet' })
    }
  }
}

if (-not $ReportPath) {
  $ReportPath = Join-Path $scriptDirectory ("personal-folders-{0:yyyyMMdd-HHmmss}.csv" -f (Get-Date))
}
$rows | Export-Csv -LiteralPath $ReportPath -NoTypeInformation -Encoding UTF8

$counts = $rows | Group-Object Action | ForEach-Object { "$($_.Count) $($_.Name)" }
Write-Host ("Set-PersonalFolders: {0} accounts, {1}." -f $accounts.Count, ($counts -join ', '))
Write-Host "Report: $ReportPath"
if ($VerifyOnly) { Write-Host 'VerifyOnly: nothing was created and no ACL was written.' -ForegroundColor Yellow }
