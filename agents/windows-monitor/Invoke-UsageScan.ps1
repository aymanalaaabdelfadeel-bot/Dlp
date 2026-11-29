# Walks the monitored shares and posts one summary of per-owner totals. Does not read file contents.
# Started by FileControlAgent.ps1 when a scan is due; safe to run by hand with -TaskFile.
param(
  [Parameter(Mandatory=$true)][string]$TaskFile,
  [switch]$AllowInsecureLocalhost,
  [switch]$DirectConnection
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
if ($DirectConnection -and $PSVersionTable.PSVersion.Major -lt 6) {
  [Net.WebRequest]::DefaultWebProxy = $null
}
$task = Get-Content $TaskFile -Raw | ConvertFrom-Json
$Server = ([string]$task.server).TrimEnd('/')
$uri = [uri]$Server
if ($uri.Scheme -ne 'https' -and -not ($AllowInsecureLocalhost -and $uri.IsLoopback)) {
  throw 'Use HTTPS with a certificate trusted by this computer.'
}
$Dir = [string]$task.stateDir
$KeyFile = Join-Path $Dir 'key.txt'
$StateFile = Join-Path $Dir 'usage-state.json'
$LogFile = Join-Path $Dir 'agent.log'
$Device = $env:COMPUTERNAME
$Exclude = @($task.exclude | ForEach-Object { [string]$_ })
$MaxMinutes = if ($task.maxMinutes) { [int]$task.maxMinutes } else { 360 }
$Roots = @($task.roots | ForEach-Object { [string]$_ })

function Write-ScanLog($Message) {
  if ((Test-Path $LogFile) -and (Get-Item $LogFile).Length -gt 5MB) { Move-Item $LogFile "$LogFile.1" -Force }
  Add-Content $LogFile "$(Get-Date -Format s) usage: $Message"
}
function Send-Scan($path, $body) {
  $headers = @{ 'X-Device'=$Device; 'X-Api-Key'=(Get-Content $KeyFile -Raw).Trim() }
  $params = @{ Method='Post'; Uri="$Server$path"; Headers=$headers; TimeoutSec=120
               ContentType='application/json; charset=utf-8'
               Body=[Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 6 -Compress)) }
  if ($DirectConnection -and $PSVersionTable.PSVersion.Major -ge 6) { $params.NoProxy=$true }
  Invoke-RestMethod @params
}
function Save-State($values) {
  $values | ConvertTo-Json -Depth 5 | Set-Content $StateFile -Encoding UTF8
}
function Owner-Of($path) {
  # The instance method is an order of magnitude faster than Get-Acl on a large share.
  try { return $path.GetAccessControl().GetOwner([System.Security.Principal.NTAccount]).Value } catch { }
  try { return (Get-Acl -LiteralPath $path.FullName).Owner } catch { return '' }
}

if (-not (Test-Path $KeyFile)) { Write-ScanLog 'no agent key; enrollment has not happened yet'; exit 0 }
if (-not $Roots.Count) { Write-ScanLog 'no share is registered for monitoring'; exit 0 }

$deadline = (Get-Date).AddMinutes($MaxMinutes)
$state = @{ startedAt=(Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
            finishedAt=''; lastRun=''; shares=@() }
Save-State $state

$excludedCount = 0
$unreadable = 0
foreach ($root in $Roots) {
  $started = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  $totals = @{}
  $files = 0; $bytes = 0L; $errors = @()
  $excludedCount = 0; $unreadable = 0
  $stack = New-Object System.Collections.Stack
  $stack.Push($root)
  $truncated = $false
  while ($stack.Count -gt 0) {
    if ((Get-Date) -gt $deadline) { $truncated = $true; break }
    $dir = [string]$stack.Pop()
    try {
      $items = @([System.IO.Directory]::EnumerateFileSystemEntries($dir))
    } catch {
      $unreadable++
      continue
    }
    foreach ($item in $items) {
      $name = [System.IO.Path]::GetFileName($item)
      $isExcluded = $false
      foreach ($skip in $Exclude) { if ($name -ieq $skip) { $isExcluded = $true; break } }
      if ($isExcluded) { $excludedCount++; continue }
      try {
        $attributes = [System.IO.File]::GetAttributes($item)
      } catch { $unreadable++; continue }
      if ($attributes -band [System.IO.FileAttributes]::ReparsePoint) { continue }
      if ($attributes -band [System.IO.FileAttributes]::Directory) { $stack.Push($item); continue }
      try {
        $info = New-Object System.IO.FileInfo $item
        $size = $info.Length
      } catch { $unreadable++; continue }
      $owner = Owner-Of $info
      if (-not $owner) { $owner = 'unknown' }
      if (-not $totals.ContainsKey($owner)) { $totals[$owner] = @{ files = 0; bytes = 0L } }
      $totals[$owner].files++
      $totals[$owner].bytes += $size
      $files++
      $bytes += $size
    }
  }
  if ($truncated) { $errors += "stopped at the $MaxMinutes minute limit; totals cover what was walked" }
  if ($unreadable -gt 0) { $errors += "$unreadable item(s) could not be read" }
  $owners = @($totals.Keys | ForEach-Object { @{ owner = $_; files = $totals[$_].files; bytes = $totals[$_].bytes } })
  $payload = @{ scan = @{ root = $root; startedAt = $started
                          finishedAt = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
                          errors = ($errors -join '; ') }
                owners = $owners }
  try {
    $result = Send-Scan '/api/agent/usage' $payload
    Write-ScanLog "$root stored $($result.stored) owner(s), $files file(s), $bytes byte(s)"
  } catch {
    Write-ScanLog "$root failed to report: $($_.Exception.Message)"
    $errors += 'report failed'
  }
  $state.shares += @{ root = $root; files = $files; bytes = $bytes; owners = $owners.Count
                      errors = ($errors -join '; ') }
}

$state.finishedAt = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$state.lastRun = $state.finishedAt
Save-State $state
Write-ScanLog "finished; excluded $excludedCount item(s) by name"
