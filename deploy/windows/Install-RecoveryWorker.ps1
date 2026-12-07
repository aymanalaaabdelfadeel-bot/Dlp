#Requires -RunAsAdministrator
<#
.SYNOPSIS
Installs the FileGuard recovery worker on a Windows file server.

.DESCRIPTION
Copies a published FileGuard.Recovery.exe from a release zip into a protected program folder,
writes its configuration, secures the folders only the worker may write, and registers a startup
task that runs the worker as SYSTEM with restart on failure.

The worker protects one folder tree: it keeps content copies and restores a file that was deleted.
It never blocks a delete, never changes a share permission, and never restores a folder.
This is post-delete recovery, not prevention.

Run with -PreflightOnly first. It reports every check and changes nothing.

.PARAMETER InstallSource
Folder holding FileGuard.Recovery.exe: the unzipped release asset, or a dotnet publish output.

.PARAMETER ProfilePath
Optional JSON profile (copy recovery-profile.example.json). Values passed as parameters win.

.PARAMETER ServerUrl
Console origin, for example https://fileguard.nilehope.local. HTTPS is required unless
-AllowInsecureLoopback is used with a loopback address for a test machine.

.PARAMETER EnrollToken
Enrollment token from the console: Settings, Agent enrollment, Open enrollment (shown once, closes itself).

.PARAMETER ProtectedRoot
The one folder tree to protect, for example E:\Shares\NileHope. Must exist and must not be a
volume root.

.PARAMETER RepositoryRoot
Where stored copies live. Never inside the protected tree, and ideally its own volume: the first
pass writes a full copy of everything it protects.

.PARAMETER StateRoot
Where the manifest, audit trail and outbox live. Separate from the other two.

.PARAMETER RegisteredHostname
A recovery-worker device name already issued by the console. Enable-MonitoredFolderRecovery.ps1 uses
this path, so no console enrollment token appears in the installed configuration.

.PARAMETER TaskName
The scheduled task name. Keep the default for one worker; use the generated per-folder name for more.

.PARAMETER DisableAutoRestore
Record deletions without restoring files. Omit this for normal protection: auto-restore is on by default.

.PARAMETER OffsiteDestination
Optional encrypted copy of the repository: another server, a NAS, or a drive kept off the file
server. Every object is copied as its own AES-256-GCM file. Leave empty for no copy.

.PARAMETER OffsiteKeyFile
Key file for the off-site copy. Generated here (32 random bytes) when the copy is enabled and no
key file exists yet. Keep it off the copy itself: without it the copy cannot be read.

.PARAMETER OffsiteIntervalMinutes
How often the copy runs. 60 by default.

.EXAMPLE
.\Install-RecoveryWorker.ps1 -PreflightOnly -ProfilePath .\recovery-profile.json

.EXAMPLE
.\Install-RecoveryWorker.ps1 -InstallSource .\recovery -ServerUrl https://fileguard.nilehope.local -EnrollToken TOKEN -ProtectedRoot E:\Shares\NileHope -RepositoryRoot F:\FileGuard\repository -StateRoot C:\ProgramData\NileHopeFileGuard\state
#>
[CmdletBinding()]
param(
  [string]$InstallSource = '',
  [string]$ProfilePath = '',
  [string]$ServerUrl = '',
  [string]$EnrollToken = '',
  [string]$ProtectedRoot = '',
  [string]$RepositoryRoot = '',
  [string]$StateRoot = '',
  [string]$RegisteredHostname = '',
  [ValidatePattern('^[A-Za-z0-9-]{1,80}$')][string]$TaskName = 'NileHopeFileGuard-Recovery',
  [switch]$EnableAutoRestore,
  [switch]$DisableAutoRestore,
  [switch]$AllowInsecureLoopback,
  [switch]$PreflightOnly,
  [int]$ScanSeconds = 0,
  [int]$SettleMilliseconds = -1,
  [int]$MaxFileBytes = 0,
  [int]$MaxRestoresPerMinute = 0,
  [int]$MaxVersionsPerFile = -1,
  [string[]]$IncludeExtensions = @(),
  [string]$OffsiteDestination = '',
  [string]$OffsiteKeyFile = '',
  [int]$OffsiteIntervalMinutes = 60,
  [int]$OffsiteMaxFilesPerRun = 2000,
  [switch]$OffsiteVerifyEverything
)
$ErrorActionPreference = 'Stop'
if ($EnableAutoRestore -and $DisableAutoRestore) { throw 'Choose either -EnableAutoRestore or -DisableAutoRestore, not both.' }
$defaultTaskName = 'NileHopeFileGuard-Recovery'
$programLeaf = if ($TaskName -eq $defaultTaskName) { 'recovery' } else { Join-Path 'recovery-instances' $TaskName }
$programRoot = Join-Path $env:ProgramData (Join-Path 'NileHopeFileGuard' $programLeaf)
$binDir = Join-Path $programRoot 'bin'
$configPath = Join-Path $programRoot 'recovery-config.json'
$stampPath = Join-Path $programRoot 'install.json'

function Resolve-Absolute([string]$Path, [string]$Label) {
  if (-not $Path) { throw "$Label is required." }
  if (-not [System.IO.Path]::IsPathRooted($Path)) { throw "$Label must be an absolute path: $Path" }
  return [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
}

function Test-Overlap([string]$Left, [string]$Right) {
  $l = $Left.TrimEnd('\') + '\'
  $r = $Right.TrimEnd('\') + '\'
  return ($l.StartsWith($r, [System.StringComparison]::OrdinalIgnoreCase) -or $r.StartsWith($l, [System.StringComparison]::OrdinalIgnoreCase))
}

function Get-VolumeRoot([string]$Path) {
  return [System.IO.Path]::GetPathRoot($Path)
}

if ($ProfilePath) {
  if (-not (Test-Path $ProfilePath)) { throw "Profile not found: $ProfilePath" }
  $profile = Get-Content $ProfilePath -Raw | ConvertFrom-Json
  if (-not $InstallSource -and $profile.installSource) { $InstallSource = [string]$profile.installSource }
  if (-not $ServerUrl -and $profile.serverUrl) { $ServerUrl = [string]$profile.serverUrl }
  if (-not $EnrollToken -and $profile.enrollToken) { $EnrollToken = [string]$profile.enrollToken }
  if (-not $ProtectedRoot -and $profile.protectedRoot) { $ProtectedRoot = [string]$profile.protectedRoot }
  if (-not $RepositoryRoot -and $profile.repositoryRoot) { $RepositoryRoot = [string]$profile.repositoryRoot }
  if (-not $StateRoot -and $profile.stateRoot) { $StateRoot = [string]$profile.stateRoot }
  # The default is restore-on-delete. A profile can deliberately opt out with autoRestore: false.
  if ($profile.autoRestore -eq $false -and -not $EnableAutoRestore) { $DisableAutoRestore = [switch]$true }
  if ($profile.allowInsecureLoopback -eq $true) { $AllowInsecureLoopback = [switch]$true }
  if ($ScanSeconds -le 0 -and $profile.scanSeconds) { $ScanSeconds = [int]$profile.scanSeconds }
  if ($SettleMilliseconds -lt 0 -and $null -ne $profile.settleMilliseconds) { $SettleMilliseconds = [int]$profile.settleMilliseconds }
  if ($MaxFileBytes -le 0 -and $profile.maxFileBytes) { $MaxFileBytes = [int]$profile.maxFileBytes }
  if ($MaxRestoresPerMinute -le 0 -and $profile.maxRestoresPerMinute) { $MaxRestoresPerMinute = [int]$profile.maxRestoresPerMinute }
  if ($MaxVersionsPerFile -lt 0 -and $null -ne $profile.maxVersionsPerFile) { $MaxVersionsPerFile = [int]$profile.maxVersionsPerFile }
  if ($IncludeExtensions.Count -eq 0 -and $profile.includeExtensions) { $IncludeExtensions = @($profile.includeExtensions) }
  if (-not $OffsiteDestination -and $profile.offsite -and $profile.offsite.destinationRoot) { $OffsiteDestination = [string]$profile.offsite.destinationRoot }
  if (-not $OffsiteKeyFile -and $profile.offsite -and $profile.offsite.keyFile) { $OffsiteKeyFile = [string]$profile.offsite.keyFile }
  if ($OffsiteIntervalMinutes -eq 60 -and $profile.offsite -and $profile.offsite.intervalMinutes) { $OffsiteIntervalMinutes = [int]$profile.offsite.intervalMinutes }
  if ($OffsiteMaxFilesPerRun -eq 2000 -and $profile.offsite -and $profile.offsite.maxFilesPerRun) { $OffsiteMaxFilesPerRun = [int]$profile.offsite.maxFilesPerRun }
}
if ($EnrollToken -match 'SET_LOCALLY|CHANGE_ME|YOUR_TOKEN') { throw 'Replace the placeholder enrollment token with the value from the console host.' }

# Defaults mirror agents/windows-recovery/config.example.json. Auto-restore is on unless deliberately disabled.
if ($ScanSeconds -le 0) { $ScanSeconds = 2 }
if ($SettleMilliseconds -lt 0) { $SettleMilliseconds = 500 }
if ($MaxFileBytes -le 0) { $MaxFileBytes = 104857600 }
if ($MaxRestoresPerMinute -le 0) { $MaxRestoresPerMinute = 3 }
if ($MaxVersionsPerFile -lt 0) { $MaxVersionsPerFile = 0 }
if ($MaxVersionsPerFile -eq 1) { throw 'maxVersionsPerFile cannot be 1: one version would discard the last good copy on the next change. Use 0 to keep every version, or 2 or more.' }
if (-not $ServerUrl) { throw 'ServerUrl is required.' }
if ($RegisteredHostname -and $RegisteredHostname -notmatch '^[A-Za-z0-9_-]{1,63}$') { throw 'RegisteredHostname is not a valid device name.' }
if (-not $RegisteredHostname -and -not $EnrollToken) { throw 'EnrollToken is required unless the worker credential was registered by Enable-MonitoredFolderRecovery.ps1.' }

$ServerUrl = $ServerUrl.TrimEnd('/')
$uri = [uri]$ServerUrl
$loopbackOnly = $uri.IsLoopback
if ($uri.Scheme -ne 'https' -and -not ($AllowInsecureLoopback -and $uri.Scheme -eq 'http' -and $loopbackOnly)) {
  throw 'Use HTTPS. A plain-HTTP console is only allowed for a loopback test with -AllowInsecureLoopback.'
}
if ($uri.AbsolutePath -ne '/' -or $uri.Query -or $uri.Fragment -or $uri.UserInfo) {
  throw 'ServerUrl must be the console origin only: no path, query, credentials or fragment.'
}

$ProtectedRoot = Resolve-Absolute $ProtectedRoot 'ProtectedRoot'
$RepositoryRoot = Resolve-Absolute $RepositoryRoot 'RepositoryRoot'
$StateRoot = Resolve-Absolute $StateRoot 'StateRoot'

if (-not (Test-Path $ProtectedRoot)) { throw "ProtectedRoot does not exist: $ProtectedRoot" }
if ((Get-VolumeRoot $ProtectedRoot) -eq $ProtectedRoot) { throw 'Never protect a whole volume. Point ProtectedRoot at the share folder itself.' }
if (Test-Overlap $ProtectedRoot $RepositoryRoot) { throw 'RepositoryRoot must not be inside the protected tree, and must not contain it.' }
if (Test-Overlap $ProtectedRoot $StateRoot) { throw 'StateRoot must not be inside the protected tree, and must not contain it.' }
if (Test-Overlap $RepositoryRoot $StateRoot) { throw 'RepositoryRoot and StateRoot must be separate folders.' }

$offsiteEnabled = $false
if ($OffsiteDestination) {
  if (-not $OffsiteKeyFile) { $OffsiteKeyFile = Join-Path $env:ProgramData 'NileHopeFileGuard\offsite.key' }
  $OffsiteDestination = [System.IO.Path]::GetFullPath($OffsiteDestination).TrimEnd('\')
  if (Test-Overlap $RepositoryRoot $OffsiteDestination) { throw 'OffsiteDestination must not be inside the repository, and must not contain it.' }
  if (Test-Overlap $ProtectedRoot $OffsiteDestination) { throw 'OffsiteDestination must not be inside the protected tree.' }
  if ($OffsiteIntervalMinutes -lt 1) { throw 'OffsiteIntervalMinutes must be at least 1.' }
  if ($OffsiteMaxFilesPerRun -lt 1) { throw 'OffsiteMaxFilesPerRun must be at least 1.' }
  $offsiteEnabled = $true
} elseif ($OffsiteKeyFile) {
  throw 'OffsiteKeyFile was given without OffsiteDestination. Set both, or neither.'
}

$warnings = @()
if ((Get-VolumeRoot $ProtectedRoot) -eq (Get-VolumeRoot $RepositoryRoot)) {
  $warnings += "RepositoryRoot is on the same volume as the protected data. Stored copies grow with every change; a separate volume keeps one disk full problem from becoming two."
}
if ($uri.Scheme -eq 'http') { $warnings += 'The console URL is plain HTTP on loopback. Use HTTPS before this leaves a test machine.' }

$sourceReady = $false
if ($InstallSource) {
  $InstallSource = Resolve-Absolute $InstallSource 'InstallSource'
  if (-not (Test-Path (Join-Path $InstallSource 'FileGuard.Recovery.exe'))) {
    throw "FileGuard.Recovery.exe was not found in $InstallSource. Unzip the release asset, or publish with: dotnet publish agents/windows-recovery/FileGuard.Recovery.csproj -c Release -r win-x64 --self-contained true -o publish"
  }
  $sourceReady = $true
} elseif (Test-Path (Join-Path $binDir 'FileGuard.Recovery.exe')) {
  $warnings += 'No InstallSource given and a previous install is present; the existing binaries will be reused.'
} else {
  throw 'InstallSource is required: point it at the unzipped release folder that holds FileGuard.Recovery.exe.'
}

$repositoryFree = $null
$repositoryVolume = Get-VolumeRoot $RepositoryRoot
$existingRepository = Test-Path $RepositoryRoot
if ($existingRepository) {
  $repositoryFree = (Get-PSDrive -Name $repositoryVolume.TrimEnd(':\') -ErrorAction SilentlyContinue).Free
} else {
  $drive = Get-PSDrive -Name $repositoryVolume.TrimEnd(':\') -ErrorAction SilentlyContinue
  if ($drive) { $repositoryFree = $drive.Free }
}
if ($null -ne $repositoryFree -and $repositoryFree -lt 1GB) {
  $warnings += "The repository volume has less than 1 GB free. The first pass writes a full copy of every protected file."
}

Write-Host 'FileGuard recovery worker'
Write-Host "  console        : $ServerUrl"
Write-Host "  protected      : $ProtectedRoot"
Write-Host "  repository     : $RepositoryRoot ($(if ($null -ne $repositoryFree) { '{0:N0} GB free' -f ($repositoryFree / 1GB) } else { 'free space unknown' }))"
Write-Host "  state          : $StateRoot"
$autoRestore = $EnableAutoRestore -or -not $DisableAutoRestore
Write-Host "  auto-restore   : $autoRestore"
Write-Host "  retention      : $(if ($MaxVersionsPerFile -eq 0) { 'keep every version' } else { "newest $MaxVersionsPerFile per file" })"
Write-Host "  max file size  : $([math]::Round($MaxFileBytes / 1MB)) MB"
Write-Host "  file types     : $(if ($IncludeExtensions.Count -eq 0) { 'every type' } else { $IncludeExtensions -join ', ' })"
Write-Host "  scan interval  : $ScanSeconds s (the watcher wakes it sooner)"
Write-Host "  off-site copy  : $(if ($offsiteEnabled) { "$OffsiteDestination every $OffsiteIntervalMinutes min, key $OffsiteKeyFile" } else { 'off' })"
if ($offsiteEnabled -and -not (Test-Path $OffsiteKeyFile)) {
  $warnings += "The off-site key file does not exist yet: the install generates one at $OffsiteKeyFile. Copy it off this server afterwards."
}
foreach ($warning in $warnings) { Write-Warning $warning }

if ($PreflightOnly) {
  Write-Host ''
  Write-Host 'Preflight only: nothing was created, copied or registered.'
  Write-Host 'Remove -PreflightOnly to install.'
  return
}

if (-not $sourceReady) { throw 'No binaries to install.' }

New-Item -ItemType Directory -Force $programRoot | Out-Null
New-Item -ItemType Directory -Force $binDir | Out-Null
New-Item -ItemType Directory -Force $StateRoot | Out-Null
New-Item -ItemType Directory -Force $RepositoryRoot | Out-Null

# Only SYSTEM and local Administrators may read or change the program, the state and the stored copies.
# Ordinary share users must never reach the repository: it holds every protected document.
foreach ($folder in @($programRoot, $StateRoot, $RepositoryRoot)) {
  & icacls.exe $folder /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Cannot secure $folder" }
}

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
Copy-Item (Join-Path $InstallSource '*') $binDir -Recurse -Force

$config = [ordered]@{
  protectedRoot        = $ProtectedRoot
  repositoryRoot       = $RepositoryRoot
  stateRoot            = $StateRoot
  autoRestore          = $autoRestore
  scanSeconds          = $ScanSeconds
  settleMilliseconds   = $SettleMilliseconds
  maxFileBytes         = $MaxFileBytes
  maxRestoresPerMinute = $MaxRestoresPerMinute
  maxVersionsPerFile   = $MaxVersionsPerFile
  includeExtensions    = @($IncludeExtensions)
  serverUrl            = $ServerUrl
  enrollmentToken      = $EnrollToken
  hostname             = $(if ($RegisteredHostname) { $RegisteredHostname } else { $env:COMPUTERNAME })
  allowInsecureLoopback = [bool]$AllowInsecureLoopback
}
if ($offsiteEnabled) {
  $config.offsite = [ordered]@{
    enabled           = $true
    destinationRoot   = $OffsiteDestination
    keyFile           = $OffsiteKeyFile
    intervalMinutes   = $OffsiteIntervalMinutes
    maxFilesPerRun    = $OffsiteMaxFilesPerRun
    verifyEverything  = [bool]$OffsiteVerifyEverything
  }
}
if ($offsiteEnabled -and -not (Test-Path $OffsiteKeyFile)) {
  $keyFolder = Split-Path -Parent $OffsiteKeyFile
  if ($keyFolder -and -not (Test-Path $keyFolder)) { New-Item -ItemType Directory -Path $keyFolder -Force | Out-Null }
  $key = New-Object byte[] 32
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $rng.GetBytes($key)
  [System.IO.File]::WriteAllBytes($OffsiteKeyFile, $key)
  & icacls.exe $OffsiteKeyFile /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Cannot secure the off-site key file: $OffsiteKeyFile" }
  Write-Host "Generated the off-site key at $OffsiteKeyFile. Copy it off this server: without it the off-site copy cannot be read, and with it on the same disk a ransomware run takes both." -ForegroundColor Yellow
}

# Written without a BOM: the worker parses this file as strict JSON.
[System.IO.File]::WriteAllText($configPath, ($config | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
& icacls.exe $configPath /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Cannot secure the worker configuration file.' }

$stamp = [ordered]@{
  installedAt     = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  installedBy     = "$env:USERDOMAIN\$env:USERNAME"
  hostname        = $env:COMPUTERNAME
  protectedRoot   = $ProtectedRoot
  repositoryRoot  = $RepositoryRoot
  stateRoot       = $StateRoot
  serverUrl       = $ServerUrl
  autoRestore     = $autoRestore
  maxVersionsPerFile = $MaxVersionsPerFile
  offsiteDestination = $OffsiteDestination
  taskName        = $TaskName
}
[System.IO.File]::WriteAllText($stampPath, ($stamp | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))

$action = New-ScheduledTaskAction -Execute (Join-Path $binDir 'FileGuard.Recovery.exe') -Argument ('--config "{0}"' -f $configPath) -WorkingDirectory $binDir
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([timespan]::Zero) -RestartCount 100 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Start-Sleep -Seconds 3
$task = Get-ScheduledTask -TaskName $TaskName
Write-Host ''
Write-Host "Installed. Task '$TaskName' is $($task.State)."
Write-Host 'The worker enrolls on its first heartbeat, then starts its first full pass.'
Write-Host ''
Write-Host 'Verify, in this order:'
Write-Host "  1. Console Devices page shows $env:COMPUTERNAME online within a minute."
Write-Host '  2. Console Recovery page shows this agent and a growing version count.'
Write-Host "  3. Create a test file under $ProtectedRoot, wait for a scan, delete it, and confirm the console reports a restore."
Write-Host "  4. State and copies: $StateRoot\manifest.json and $RepositoryRoot\objects."
Write-Host ''
Write-Host 'Approved delete for IT staff needs ENABLE_APPROVED_DELETE=1 on the console host.'
Write-Host "Rollback: .\Uninstall-RecoveryWorker.ps1 (add -RemoveData to delete stored copies as well)."
