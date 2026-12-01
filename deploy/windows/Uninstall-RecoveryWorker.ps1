#Requires -RunAsAdministrator
<#
.SYNOPSIS
Stops and removes the FileGuard recovery worker.

.DESCRIPTION
Unregisters the startup task and removes the installed program and configuration. Stored copies and
state are kept by default: they are the only recovery history that exists for the protected folder.

-RemoveData also deletes the state folder and the repository. That destroys every stored copy, so a
file deleted afterwards cannot be restored. The script asks for confirmation and prints exactly what
it will delete before it does anything.

.EXAMPLE
.\Uninstall-RecoveryWorker.ps1

.EXAMPLE
.\Uninstall-RecoveryWorker.ps1 -RemoveData -Confirm:$false
#>
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
  [ValidatePattern('^[A-Za-z0-9-]{1,80}$')][string]$TaskName = 'NileHopeFileGuard-Recovery',
  [switch]$RemoveData,
  [switch]$PreflightOnly
)
$ErrorActionPreference = 'Stop'
$defaultTaskName = 'NileHopeFileGuard-Recovery'
$programLeaf = if ($TaskName -eq $defaultTaskName) { 'recovery' } else { Join-Path 'recovery-instances' $TaskName }
$programRoot = Join-Path $env:ProgramData (Join-Path 'NileHopeFileGuard' $programLeaf)
$stampPath = Join-Path $programRoot 'install.json'

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
$stamp = $null
if (Test-Path $stampPath) { $stamp = Get-Content $stampPath -Raw | ConvertFrom-Json }

Write-Host 'FileGuard recovery worker uninstall'
Write-Host "  task           : $(if ($task) { "$TaskName ($($task.State))" } else { 'not installed' })"
Write-Host "  program        : $programRoot $(if (Test-Path $programRoot) { '(present)' } else { '(absent)' })"
if ($stamp) {
  Write-Host "  protected      : $($stamp.protectedRoot) (left untouched)"
  Write-Host "  repository     : $($stamp.repositoryRoot)"
  Write-Host "  state          : $($stamp.stateRoot)"
} else {
  Write-Host '  install record : missing; stored copies will not be deleted automatically'
}

if ($RemoveData) {
  if (-not $stamp) { throw 'The install record is missing, so the state and repository paths are unknown. Delete them by hand after checking the task configuration.' }
  Write-Warning "RemoveData deletes every stored copy in $($stamp.repositoryRoot) and the state in $($stamp.stateRoot)."
  Write-Warning 'Files deleted after this cannot be restored by FileGuard. This cannot be undone.'
}

if ($PreflightOnly) {
  Write-Host ''
  Write-Host 'Preflight only: nothing was stopped, unregistered or deleted.'
  return
}

if ($task) {
  if ($PSCmdlet.ShouldProcess($TaskName, 'Stop and unregister the recovery task')) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Task $TaskName removed."
  }
}
if (Test-Path $programRoot) {
  if ($PSCmdlet.ShouldProcess($programRoot, 'Delete the installed program and configuration')) {
    Remove-Item $programRoot -Recurse -Force
    Write-Host "Removed $programRoot."
  }
}

if ($RemoveData -and $stamp) {
  foreach ($folder in @([string]$stamp.stateRoot, [string]$stamp.repositoryRoot)) {
    if ($folder -and (Test-Path $folder)) {
      if ($PSCmdlet.ShouldProcess($folder, 'Delete stored copies and state')) {
        Remove-Item $folder -Recurse -Force
        Write-Host "Deleted $folder."
      }
    }
  }
} elseif ($stamp) {
  Write-Host ''
  Write-Host 'Stored copies and state were kept. To delete them as well, run again with -RemoveData.'
}

Write-Host ''
Write-Host "The protected folder was not modified. The console still lists this device until it stops reporting."
