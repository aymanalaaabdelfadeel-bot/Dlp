param()
$scriptDirectory=$PSScriptRoot
if (-not $scriptDirectory -and $MyInvocation.MyCommand.Path) { $scriptDirectory=Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $scriptDirectory) { throw 'Cannot determine the script folder. Run the .ps1 file directly.' }
$projectRoot=(Resolve-Path (Join-Path $scriptDirectory '..\..')).Path
$path=Join-Path $projectRoot '.local\login.txt'
if (-not (Test-Path $path)) { throw 'Run Start-Local.bat first.' }
Start-Process notepad.exe -ArgumentList "`"$path`""
