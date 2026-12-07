#Requires -RunAsAdministrator
<#
.SYNOPSIS
Enables FileGuard copy-and-restore protection for one folder already registered in the console.

.DESCRIPTION
Uses the monitoring agent already enrolled on this PC, asks the console for a separate recovery
identity for this monitored folder, then installs the recovery worker with safe defaults:
content copies under ProgramData, auto-restore on, and three versions kept per file.

Run this from the unzipped FileGuard recovery release folder. It never prints the agent keys.

.EXAMPLE
.\Enable-MonitoredFolderRecovery.ps1 -ProtectedRoot 'C:\Users\windows\Desktop\PrimeCareStg' -TestRoundTrip
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$ProtectedRoot,
  [string]$InstallSource = '',
  [string]$MonitorSettingsPath = (Join-Path $env:ProgramData 'FileGuard\settings\agent.json'),
  [string]$MonitorKeyPath = (Join-Path $env:ProgramData 'FileGuard\state\key.txt'),
  [string]$RepositoryRoot = '',
  [string]$StateRoot = '',
  [int]$MaxVersionsPerFile = 3,
  [switch]$AllowInsecureLoopback,
  [switch]$TestRoundTrip
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if (-not [IO.Path]::IsPathRooted($ProtectedRoot)) { throw 'ProtectedRoot must be an absolute local folder path.' }
$ProtectedRoot = [IO.Path]::GetFullPath($ProtectedRoot).TrimEnd('\')
if ($ProtectedRoot -match '^[A-Za-z]:$') { throw 'Never protect a whole volume. Choose the monitored folder itself.' }
if (-not (Test-Path -LiteralPath $ProtectedRoot -PathType Container)) { throw "The monitored folder does not exist on this PC: $ProtectedRoot" }
if (-not (Test-Path -LiteralPath $MonitorSettingsPath)) { throw "The monitoring agent settings were not found at $MonitorSettingsPath. Install the FileGuard monitor first." }
if (-not (Test-Path -LiteralPath $MonitorKeyPath)) { throw "The monitoring agent key was not found at $MonitorKeyPath. The monitor must enroll before recovery is enabled." }
if ($MaxVersionsPerFile -lt 2) { throw 'Keep at least two versions per file, so a change never removes the last good copy.' }

$monitorSettings = Get-Content -LiteralPath $MonitorSettingsPath -Raw | ConvertFrom-Json
$serverUrl = ([string]$monitorSettings.ServerUrl).TrimEnd('/')
if (-not $serverUrl) { throw "The monitoring settings do not name the console address: $MonitorSettingsPath" }
$monitorKey = (Get-Content -LiteralPath $MonitorKeyPath -Raw).Trim()
if (-not $monitorKey) { throw "The monitoring agent key is empty: $MonitorKeyPath" }
$headers = @{ 'X-Device' = $env:COMPUTERNAME; 'X-Api-Key' = $monitorKey }
$requestOptions = @{}
if ($monitorSettings.DirectConnection -eq $true) {
  if ($PSVersionTable.PSVersion.Major -ge 6) { $requestOptions.NoProxy = $true }
  else { [Net.WebRequest]::DefaultWebProxy = $null }  # process-local, matching the installed monitor
}

$config = Invoke-RestMethod -Method Get -Uri "$serverUrl/api/agent/config" -Headers $headers -TimeoutSec 20 @requestOptions
$registered = @($config.folders | Where-Object { [string]$_ -eq $ProtectedRoot })
if ($registered.Count -eq 0) {
  throw "This folder is not registered for $env:COMPUTERNAME in the console. Add it under Shared folders first, then rerun this script."
}

$sha = [System.Security.Cryptography.SHA256]::Create()
try {
  $hashBytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($ProtectedRoot.ToLowerInvariant()))
  $suffix = ([BitConverter]::ToString($hashBytes)).Replace('-', '').Substring(0, 8).ToLowerInvariant()
} finally {
  $sha.Dispose()
}
$taskName = "NileHopeFileGuard-Recovery-$suffix"
if (-not $RepositoryRoot) { $RepositoryRoot = Join-Path $env:ProgramData "NileHopeFileGuard\recovery-repository\$suffix" }
if (-not $StateRoot) { $StateRoot = Join-Path $env:ProgramData "NileHopeFileGuard\recovery-state\$suffix" }
if (-not $InstallSource) { $InstallSource = $PSScriptRoot }
$InstallSource = [IO.Path]::GetFullPath($InstallSource)
if (-not (Test-Path -LiteralPath (Join-Path $InstallSource 'FileGuard.Recovery.exe'))) {
  throw "FileGuard.Recovery.exe was not found in $InstallSource. Run this script from the unzipped recovery release folder."
}

New-Item -ItemType Directory -Force $StateRoot | Out-Null
& icacls.exe $StateRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Cannot secure $StateRoot" }
$credentialPath = Join-Path $StateRoot 'device-credential.json'
$registeredHostname = ''
if (Test-Path -LiteralPath $credentialPath) {
  $existingCredential = Get-Content -LiteralPath $credentialPath -Raw | ConvertFrom-Json
  $registeredHostname = [string]$existingCredential.hostname
} else {
  $enrollment = Invoke-RestMethod -Method Post -Uri "$serverUrl/api/agent/recovery-enroll" -Headers $headers -ContentType 'application/json; charset=utf-8' -Body (@{ protectedRoot = $ProtectedRoot } | ConvertTo-Json -Compress) -TimeoutSec 20 @requestOptions
  $registeredHostname = [string]$enrollment.hostname
  [IO.File]::WriteAllText($credentialPath, (@{ hostname = $registeredHostname; key = [string]$enrollment.key } | ConvertTo-Json -Compress), (New-Object Text.UTF8Encoding($false)))
  & icacls.exe $credentialPath /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Cannot secure $credentialPath" }
}
if (-not $registeredHostname) { throw "The recovery worker identity is missing from $credentialPath." }

$installer = Join-Path $PSScriptRoot 'Install-RecoveryWorker.ps1'
if (-not (Test-Path -LiteralPath $installer)) { throw "Install-RecoveryWorker.ps1 was not found beside this script: $installer" }
$install = @{
  InstallSource = $InstallSource
  ServerUrl = $serverUrl
  RegisteredHostname = $registeredHostname
  ProtectedRoot = $ProtectedRoot
  RepositoryRoot = $RepositoryRoot
  StateRoot = $StateRoot
  TaskName = $taskName
  MaxVersionsPerFile = $MaxVersionsPerFile
}
if ($AllowInsecureLoopback) { $install.AllowInsecureLoopback = $true }
try {
  & $installer @install
} catch {
  throw "The recovery worker installer failed: $($_.Exception.Message)"
}

if ($TestRoundTrip) {
  $testName = "fileguard-recovery-test-$suffix.txt"
  $testPath = Join-Path $ProtectedRoot $testName
  $expected = "FileGuard recovery round trip $suffix`r`n"
  $manifestPath = Join-Path $StateRoot 'manifest.json'
  [IO.File]::WriteAllText($testPath, $expected, (New-Object Text.UTF8Encoding($false)))
  $deadline = (Get-Date).AddSeconds(120)
  while ((Get-Date) -lt $deadline -and -not ((Test-Path -LiteralPath $manifestPath) -and ((Get-Content -LiteralPath $manifestPath -Raw) -match [regex]::Escape($testName)))) {
    Start-Sleep -Seconds 1
  }
  if (-not (Test-Path -LiteralPath $manifestPath) -or -not ((Get-Content -LiteralPath $manifestPath -Raw) -match [regex]::Escape($testName))) {
    throw "The worker did not capture the test file within 120 seconds. Check the console Recovery page and $StateRoot."
  }
  Remove-Item -LiteralPath $testPath -Force
  $deadline = (Get-Date).AddSeconds(120)
  while ((Get-Date) -lt $deadline -and -not ((Test-Path -LiteralPath $testPath) -and ([IO.File]::ReadAllText($testPath) -eq $expected))) {
    Start-Sleep -Seconds 1
  }
  if (-not (Test-Path -LiteralPath $testPath) -or [IO.File]::ReadAllText($testPath) -ne $expected) {
    throw "The test file was not restored within 120 seconds. Check the console Recovery page and $StateRoot."
  }
  Write-Host "Round trip passed: $testPath was captured, deleted and restored. The restored test file was left in place as evidence."
}

Write-Host "Recovery is enabled for $ProtectedRoot"
Write-Host "  task       : $taskName"
Write-Host "  copies     : $RepositoryRoot"
Write-Host "  state      : $StateRoot"
Write-Host 'Stored copies contain the protected files and are restricted to SYSTEM and local Administrators.'
