#Requires -RunAsAdministrator
<#
.SYNOPSIS
One setup for the FileGuard agent: asks two questions, installs, restarts cleanly, and says whether
it is reporting.

.DESCRIPTION
Run it by double-clicking Setup-FileGuard.cmd in the downloaded folder. It needs no parameters and
no PowerShell knowledge.

It keeps four things apart, so a person can find them and an upgrade cannot overwrite the settings:
  settings  C:\ProgramData\FileGuard\settings\agent.json   the two answers, editable
  state     C:\ProgramData\FileGuard\state\                the agent key and its own bookkeeping
  logs      C:\ProgramData\FileGuard\logs\agent.log        always written, start and hourly
  program   C:\ProgramData\FileGuard\program\              the agent script, replaced on upgrade

An install from the older layout (everything in C:\ProgramData\FileControl) is detected, its key is
reused, and the old folder is left untouched.
#>
param(
  [string]$ServerUrl = '',
  [ValidateSet('', 'workstation', 'fileserver')][string]$Role = '',
  [string]$EnrollToken = '',
  [ValidateSet('pilot', 'ring20', 'ring50', 'all')][string]$Ring = 'pilot',
  [switch]$Unattended
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$scriptDirectory = $PSScriptRoot
if (-not $scriptDirectory -and $MyInvocation.MyCommand.Path) { $scriptDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $scriptDirectory) { throw 'Cannot determine the script folder. Run the .ps1 file directly.' }
$taskName = 'NileHopeFileControl'
$root = Join-Path $env:ProgramData 'FileGuard'
$settingsFile = Join-Path $root 'settings\agent.json'
$stateDir = Join-Path $root 'state'
$logDir = Join-Path $root 'logs'
$programDir = Join-Path $root 'program'
$legacy = Join-Path $env:ProgramData 'FileControl'

function Say($text) { Write-Host $text }

# ---- what is already installed -------------------------------------------------------------
$existing = $null
foreach ($candidate in @($settingsFile, (Join-Path $legacy 'agent-config.json'))) {
  if (Test-Path $candidate) {
    try { $existing = Get-Content $candidate -Raw | ConvertFrom-Json } catch { $existing = $null }
    if ($existing) { break }
  }
}
$keySource = $null
foreach ($candidate in @((Join-Path $stateDir 'key.txt'), (Join-Path $legacy 'key.txt'))) {
  if (Test-Path $candidate) { $keySource = $candidate; break }
}

# ---- the two questions ----------------------------------------------------------------------
if (-not $ServerUrl) {
  $suggested = if ($existing -and $existing.ServerUrl) { [string]$existing.ServerUrl } else { '' }
  $answer = Read-Host ("Console address" + $(if ($suggested) { " [$suggested]" } else { ' (for example https://fileguard.nilehope.local)' }))
  $ServerUrl = if ($answer) { $answer.Trim() } else { $suggested }
}
if (-not $ServerUrl) { throw 'The console address is required.' }
$uri = [uri]$ServerUrl
if ($uri.Scheme -ne 'https') { throw 'The console address must start with https:// and use a certificate this computer trusts; from the extracted project root on the console PC, run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\local\Enable-LanAgents.ps1 -AgentHost YOUR_PC_LAN_IP_OR_NAME -AllowedClientNetworks YOUR_APPROVED_CLIENT_IP_OR_SUBNET" first, then use the printed https:// address.' }
try {
  Invoke-RestMethod "$ServerUrl/healthz" -TimeoutSec 10 | Out-Null
} catch [System.Net.WebException] {
  if ($_.Exception.Status -eq [System.Net.WebExceptionStatus]::SecureChannelFailure) {
    $tlsFixCommand = 'foreach ($key in ''HKLM:\SOFTWARE\Microsoft\.NETFramework\v4.0.30319'',''HKLM:\SOFTWARE\WOW6432Node\Microsoft\.NETFramework\v4.0.30319'') { Set-ItemProperty -Path $key -Name SchUseStrongCrypto -Value 1 -Type DWord; Set-ItemProperty -Path $key -Name SystemDefaultTlsVersions -Value 1 -Type DWord }'
    throw "Windows PowerShell could not negotiate TLS 1.2 with $ServerUrl. Run `"$tlsFixCommand`" in an elevated window, then rerun this setup."
  }
  throw
}

if (-not $Role) {
  $suggestedRole = if ($existing -and $existing.Role) { [string]$existing.Role } else { 'workstation' }
  $menu = @('1 = this is a workstation', '2 = this is a file server that keeps recovery copies')
  Say ''
  Say 'What is this machine?'
  $menu | ForEach-Object { Say "  $_" }
  $answer = Read-Host ("Choose 1 or 2" + $(if ($suggestedRole -eq 'fileserver') { ' [2]' } else { ' [1]' }))
  switch ($answer.Trim()) {
    '1' { $Role = 'workstation' }
    '2' { $Role = 'fileserver' }
    '' { $Role = $suggestedRole }
    default { throw 'Choose 1 or 2.' }
  }
}
if (-not $Ring -and $existing -and $existing.Ring) { $Ring = [string]$existing.Ring }

if (-not $keySource -and -not $EnrollToken) {
  Say ''
  Say 'This machine has not enrolled yet. Open the console: Settings, Agent enrollment, Open enrollment,'
  Say 'and copy the token it shows once.'
  $EnrollToken = Read-Host 'Enrollment token'
  if (-not $EnrollToken) { throw 'The enrollment token is required for a first install.' }
}

# ---- lay the folders out --------------------------------------------------------------------
foreach ($folder in @($root, (Split-Path -Parent $settingsFile), $stateDir, $logDir, $programDir)) {
  New-Item -ItemType Directory -Force $folder | Out-Null
}
& icacls.exe $root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Cannot secure the FileGuard folder.' }
if ($keySource -and -not (Test-Path (Join-Path $stateDir 'key.txt'))) {
  Copy-Item $keySource (Join-Path $stateDir 'key.txt') -Force
  Say "Reused the existing agent key from $keySource"
}
@{
  ServerUrl = $ServerUrl
  Role = $Role
  Ring = $Ring
  DirectConnection = [bool]($existing -and $existing.DirectConnection)
} | ConvertTo-Json | Set-Content $settingsFile -Encoding UTF8
if (-not (Test-Path (Join-Path $stateDir 'key.txt')) -and $EnrollToken) {
  Set-Content (Join-Path $stateDir 'enroll-token.txt') $EnrollToken -NoNewline
}

# ---- stop what is running, and make sure it really stopped -----------------------------------
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
}
$running = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -and $_.CommandLine -like '*FileControlAgent.ps1*' })
foreach ($process in $running) {
  Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
}
# A task whose child was killed stays Queued until the scheduler lets go of the old run.
for ($i = 0; $i -lt 15; $i++) {
  $state = (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue).State
  if (-not $state -or $state -eq 'Ready') { break }
  schtasks.exe /end /tn $taskName 2>$null | Out-Null
  Start-Sleep -Seconds 2
}

# ---- install and start ----------------------------------------------------------------------
$installStep = 'copy the agent program'
try {
  Copy-Item (Join-Path $scriptDirectory '..\..\agents\windows-monitor\FileControlAgent.ps1') (Join-Path $programDir 'FileControlAgent.ps1') -Force
  $installStep = 'build the scheduled task action'
  $arguments = '-NoProfile -ExecutionPolicy Bypass -NonInteractive -File "{0}" -Server "{1}" -Ring {2} -Role {3} -StateDir "{4}" -SettingsFile "{5}" -LogDir "{6}"' -f `
    (Join-Path $programDir 'FileControlAgent.ps1'), $ServerUrl, $Ring, $Role, $stateDir, $settingsFile, $logDir
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments
  $trigger = New-ScheduledTaskTrigger -AtStartup
  $principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
  $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([timespan]::Zero) -RestartCount 100 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -MultipleInstances IgnoreNew
  $installStep = 'register the scheduled task'
  Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
  $installStep = 'start the scheduled task'
  Start-ScheduledTask -TaskName $taskName
} catch {
  throw "FileGuard setup failed while trying to ${installStep}: $($_.Exception.Message)"
}

# ---- wait for proof, then say one plain line ------------------------------------------------
$logFile = Join-Path $logDir 'agent.log'
$started = $false
for ($i = 0; $i -lt 30; $i++) {
  Start-Sleep -Seconds 2
  if ((Test-Path $logFile) -and (Select-String -Path $logFile -Pattern 'started: role=' -Quiet)) { $started = $true; break }
}
Say ''
if ($started) {
  Say "FileGuard agent is installed and running on this machine."
} else {
  $taskInfo = Get-ScheduledTaskInfo -TaskName $taskName
  $result = '0x{0:X8}' -f [int]$taskInfo.LastTaskResult
  if (Test-Path $logFile) {
    $failureStep = if (Test-Path (Join-Path $stateDir 'key.txt')) { 'the first heartbeat or configuration sync' } else { 'agent enrollment' }
    throw "FileGuard setup failed at $failureStep. Scheduled task $taskName last returned $result; the first error should be in $logFile."
  }
  if ($taskInfo.LastTaskResult -eq 1) {
    throw "FileGuard setup failed at agent process startup, before logging. Scheduled task $taskName returned 1 before the agent could write $logFile; check the PowerShell script execution policy and run the task command in an elevated window for the first error."
  }
  throw "FileGuard setup failed at agent process startup, before logging. Scheduled task $taskName last returned $result; run the task command in an elevated window for the first error."
}
Say "  Console:  $ServerUrl"
Say "  Role:     $(if ($Role -eq 'fileserver') { 'file server' } else { 'workstation' })"
Say "  Settings: $settingsFile"
Say "  State:    $stateDir"
Say "  Log:      $logFile"
if ($started) {
  Say 'It reports to the console within a minute. If the console still shows the target as waiting, open the log above: every probe and every refusal is written there.'
}
